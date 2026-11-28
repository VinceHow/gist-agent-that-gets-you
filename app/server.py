"""HTTP API: packs, sessions (invitations, playback, go), runs (SSE stream, replies, replay)."""
from __future__ import annotations
import asyncio, json, os, re, shutil
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import sessions, shots
from app.core import act, events
from app.core.packs import list_packs, load_pack

ROOT = Path(__file__).resolve().parents[1]


def load_env_file(path: Path) -> list[str]:
    """Read KEY=VALUE lines into the environment (non-empty existing values win). Returns the names set, never values."""
    names = []
    if not path.is_file():
        return names
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.removeprefix("export ").split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and not os.environ.get(k):  # an empty shell value does not hide the file's
            os.environ[k] = v
            names.append(k)
    return names


load_env_file(ROOT / ".env.local")
WEB = ROOT / "web"
HEARTBEAT = 15.0
END_TYPES = {"run.done", "scout.done", "act.closed", "plan.ready"}  # a stream closes after its run's last event


def _ends(ev: dict, run: str) -> bool:
    """A run with actions stays open past run.done until act.closed; a planned scout past scout.done until
    plan.ready."""
    t = ev["type"]
    if t in ("act.closed", "plan.ready"):
        return True
    if t == "scout.done":
        return run not in sessions.PLANNING_RUNS
    return t in END_TYPES and not act.has(run)

app = FastAPI(title="Gist")
from app import voice  # noqa: E402  (after the .env.local load, so the key is seen)
app.include_router(voice.router)
from app import incidents  # noqa: E402
incidents.install()   # alerts to incident.io when something needs a person (off unless configured)
if WEB.is_dir():
    app.mount("/web", StaticFiles(directory=WEB), name="web")


def _pack_card(p) -> dict:
    persona = p.persona or {}
    return {"name": p.name, "title": p.title, "goal": p.goal,
            "persona": {k: persona.get(k, "") for k in ("name", "situation", "opening")}}


def _session(sid: str) -> sessions.Session:
    s = sessions.SESSIONS.get(sid)
    if not s:
        raise HTTPException(404, "no such session")
    return s


class NewSession(BaseModel):
    goal: str = ""
    pack: str | None = None
    mode: str = "live"          # live | replay (replays the newest recorded scout)
    speed: float | None = None


class AnswersIn(BaseModel):
    answers: list[dict]


class AnswerIn(BaseModel):
    invitation_id: str
    dimension: str
    value: object = None


class GoIn(BaseModel):
    edits: dict[str, object] | None = None   # brief fields -> [str]; also focus -> [candidate names]
    mode: str = "live"          # live | replay (the newest recorded run, sped up; the act stage stays live)
    speed: float | None = None


class ReplyIn(BaseModel):
    source: str
    text: str


@app.get("/", response_class=HTMLResponse)
def index():
    if (WEB / "index.html").exists():
        return FileResponse(WEB / "index.html")
    return HTMLResponse("<!doctype html><title>Gist</title><p>UI not built yet.</p>")


@app.get("/api/health")
def health():
    return {"claude_cli": shutil.which("claude") is not None,
            "holo_key_present": bool(os.environ.get("HAI_API_KEY")),
            "privacy": "on" if shots.privacy() else "off",
            "incidents": "on" if incidents.enabled() else "off",
            "voice": "on" if voice.enabled() else "off",
            "contact_present": all(os.environ.get(f"GIST_CONTACT_{k}", "").strip() for k in ("NAME", "EMAIL", "PHONE")),
            "packs": list_packs(),
            "recordings": len(list(sessions.RECORDED.glob("*.jsonl"))),
            "recorded_shots": len(list(shots.DISK.glob("*.png"))) if shots.DISK.is_dir() else 0}


@app.get("/api/examples")
def examples():
    """The example goals on the start screen."""
    import yaml
    p = ROOT / "packs" / "examples.yaml"
    try:
        data = yaml.safe_load(p.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return []
    return [str(g.get("goal") if isinstance(g, dict) else g) for g in _example_items(data)][:5]


def _example_items(data: dict | None = None) -> list:
    if data is None:
        import yaml
        try:
            data = yaml.safe_load((ROOT / "packs" / "examples.yaml").read_text()) or {}
        except (OSError, yaml.YAMLError):
            return []
    return [g for g in (data.get("examples") or [])
            if str(g.get("goal") if isinstance(g, dict) else g).strip()]


def _replay_pack(goal: str) -> str | None:
    """The written pack whose recorded real run stands in for this goal on stage: only for an example marked
    `replay: <pack>` in packs/examples.yaml, and only if that recording exists. Every other goal is planned live."""
    g = _norm(goal)
    for item in _example_items():
        if isinstance(item, dict) and item.get("replay") and g and _norm(str(item.get("goal"))) == g:
            name = str(item["replay"])
            if name in list_packs() and sessions.newest_recording(sessions.RECORDED, load_pack(name)) is not None:
                return name
    return None


@app.get("/api/packs")
def packs():
    first = os.environ.get("GIST_DEFAULT_PACK", "")  # the default pack leads, so the UI shows its example
    names = sorted(list_packs(), key=lambda n: n != first)
    return [_pack_card(load_pack(n)) for n in names]


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9£]+", (text or "").lower()))


def _is_example(goal: str) -> bool:
    """True when the goal is one of the start screen's examples (the ones the recordings were made from)."""
    g = _norm(goal)
    return bool(g) and any(g == _norm(e) for e in examples())


@app.post("/api/session")
async def new_session(body: NewSession):
    names = list_packs()
    if body.pack and body.pack not in names:
        raise HTTPException(404, "no such pack")
    if not body.pack and not body.goal.strip():
        raise HTTPException(422, "give a goal or a pack")
    if body.mode not in ("live", "replay"):
        raise HTTPException(422, "mode is live or replay")
    if body.mode == "replay" and not body.pack:
        # a recording only stands in for the example goal it was made from; any other goal is planned live
        body.pack = _replay_pack(body.goal)
        if not body.pack:
            body.mode = "live"
    if not body.pack and body.mode == "live":
        # the agent plans this journey: scout first, then a generated pack (plan.ready on the scout stream)
        s = await sessions.create_planned(body.goal.strip())
        return {"id": s.id, "pack": _pack_card(s.pack), "scout_run": s.scout_run, "planning": True,
                "invitation": None, "progress": {"asked": 0, "total": 0}}
    pack = body.pack or await sessions.classify(body.goal, names)   # a written pack: tests and the replay fallback
    s = await sessions.create(pack, body.goal.strip(), scout=bool(body.goal.strip()), replay=body.mode == "replay",
                              speed=body.speed or sessions.REPLAY_SPEED)
    return {"id": s.id, "pack": _pack_card(s.pack), "scout_run": s.scout_run, "planning": False,
            # kept for the one-at-a-time flow
            "invitation": s.invitation, "progress": sessions.progress(s.pack, s.intent)}


@app.get("/api/session/{sid}/survey")
async def survey(sid: str):
    return await sessions.survey_status(_session(sid))


@app.post("/api/session/{sid}/answers")
async def answers(sid: str, body: AnswersIn):
    s = _session(sid)
    for a in body.answers:
        if not isinstance(a, dict) or "invitation_id" not in a or "dimension" not in a:
            raise HTTPException(422, "each answer needs invitation_id and dimension")
    sessions.apply_answers(s, body.answers)
    try:
        s.brief = await sessions.playback(s.pack, s.intent, sessions.session_scout(s), s.memory)
    except Exception as e:     # never fail "Play it back": a bare brief they can still correct and go from
        # Only the error's type and where it came from: answers can carry personal details.
        tb = e.__traceback__
        while tb and tb.tb_next:
            tb = tb.tb_next
        where = f"{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}" if tb else "?"
        print(f"[gist] warning: playback failed ({type(e).__name__} at {where}); showing a bare brief", flush=True)
        try:
            s.brief = sessions._fb_playback(s.pack, s.intent)
        except Exception:
            s.brief = {"headline": s.pack.title, "summary": s.pack.goal, "priorities": [], "deal_breakers": [],
                       "trade_offs": [], "may_do_alone": [], "must_ask_first": []}
    return s.brief


@app.post("/api/session/{sid}/answer")
async def answer(sid: str, body: AnswerIn):
    s = _session(sid)
    inv = await sessions.answer(s, body.invitation_id, body.dimension, body.value)
    return {"invitation": inv, "ready": inv is None, "progress": sessions.progress(s.pack, s.intent)}


@app.get("/api/session/{sid}/playback")
async def playback(sid: str):
    s = _session(sid)
    s.brief = await sessions.playback(s.pack, s.intent, sessions.session_scout(s), s.memory)
    return s.brief


@app.post("/api/session/{sid}/go")
async def go(sid: str, body: GoIn | None = None):
    s = _session(sid)
    if body and body.edits:
        s.intent = sessions.apply_edits(s.intent, body.edits, s.pack)
    mode = body.mode if body else "live"
    if mode not in ("live", "replay"):
        raise HTTPException(422, "mode is live or replay")
    if mode == "replay" and getattr(s, "planning", False):
        mode = "live"   # a journey the agent planned has no recording of its own: run it for real
    if mode == "replay" and sessions.newest_recording(sessions.RECORDED, s.pack) is None:
        if getattr(s, "planning", False):
            mode = "live"
        else:
            raise HTTPException(404, "no recorded run")
    run = events.new_run()
    s.runs.append(run)
    if mode == "replay":
        sessions.background(sessions.replay_plan(run, s.pack, s.intent, (body.speed if body else None)
                                                 or sessions.REPLAY_SPEED))
    else:
        sessions.background(sessions.run_plan(run, s.pack, s.intent))
    from app import memory   # remember preferences once the person has confirmed the brief
    sessions.background(memory.remember(s.brief, s.intent, s.goal))
    return {"run": run, "mode": mode}


@app.get("/api/run/{run}")
def run_events(run: str):
    return {"events": events.read_events(run)}


@app.get("/api/run/{run}/stream")
async def stream(run: str, request: Request):
    async def gen():
        q = events.subscribe(run)  # subscribe first so nothing slips between backlog and live
        try:
            seen = set()
            for ev in events.read_events(run):
                seen.add((ev["t"], ev["type"], json.dumps(ev["data"], sort_keys=True)))
                yield f"data: {json.dumps(ev)}\n\n"
                if _ends(ev, run):
                    # a run with actions stays open past run.done until act.closed
                    return
            while True:
                if await request.is_disconnected():
                    return
                try:
                    ev = await asyncio.wait_for(q.get(), HEARTBEAT)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                key = (ev["t"], ev["type"], json.dumps(ev["data"], sort_keys=True))
                if key in seen:
                    continue
                yield f"data: {json.dumps(ev)}\n\n"
                if _ends(ev, run):
                    # a run with actions stays open past run.done until act.closed
                    return
        finally:
            events.unsubscribe(run, q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/run/{run}/reply")
async def reply(run: str, body: ReplyIn):
    await sessions.reply(run, body.source, body.text)
    return {"ok": True}


@app.get("/api/replay")
async def replay():
    files = sorted(sessions.RECORDED.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise HTTPException(404, "no recorded run")
    run = events.new_run()
    sessions.background(sessions.replay(run, files[-1].stem))
    return {"run": run}



@app.get("/api/shot")
async def shot(u: str = ""):
    if not shots.allowed(u):
        raise HTTPException(400, "only agent screenshot URLs")
    if act.private_shot(u):   # act-stage screens show the person's details: only the blurred act route serves them
        return Response(shots.PLACEHOLDER, media_type="image/png",
                        headers={"Cache-Control": "no-store", "X-Gist-Shot": "private"})
    body, ctype, real = await shots.get(u)
    cache = "private, max-age=86400, immutable" if real else "no-store"
    return Response(body, media_type=ctype, headers={"Cache-Control": cache, "X-Gist-Shot": "real" if real else "placeholder"})


# ---------- act stage: each action runs only after the person approves it; a form is sent only after Send ----------
def _act_call(fn, run: str, act_id: str):
    try:
        act._get(run, act_id)
    except KeyError:
        raise HTTPException(404, "no such action")
    return fn(run, act_id)


@app.post("/api/run/{run}/act/approve_all")
async def act_approve_all(run: str):
    """Refused: every request that sends or pays is approved on its own (the calendar check starts by itself)."""
    raise HTTPException(410, "approve each action on its own")


@app.post("/api/run/{run}/act/{act_id}/approve")
async def act_approve(run: str, act_id: str):
    return _act_call(act.approve, run, act_id)


@app.post("/api/run/{run}/act/{act_id}/decline")
async def act_decline(run: str, act_id: str):
    return await _act_call(act.decline, run, act_id)


@app.post("/api/run/{run}/act/{act_id}/send")
async def act_send(run: str, act_id: str):
    return await _act_call(act.send, run, act_id)


@app.get("/api/run/{run}/act/{act_id}/shot")
async def act_shot(run: str, act_id: str, blur: int = 1):
    """The latest screenshot of an act agent, live only: never cached on disk, never in a recording. Only real image
    bytes are passed on; anything else (an error page, JSON) falls back to an older shot, then the placeholder.
    With privacy on (the default) it is always downscaled and blurred here, so the bytes can't be read."""
    body, ctype, why = shots.PLACEHOLDER, "image/png", "no screenshot yet"
    if os.environ.get("GIST_FAKE") != "1":
        for u in reversed(act.shots_of(run, act_id)):
            if not shots.allowed(u):
                why = "screenshot address not allowed"
                continue
            got = await shots._fetch(u)
            if got and shots.is_image(got[0]):
                body, ctype, why = got[0], shots.image_type(got[0]), ""
                break
            why = "screenshot fetch failed" if not got else "screenshot was not an image"
    if why and os.environ.get("GIST_FAKE") != "1":
        print(f"act shot {run}/{act_id}: {why}; serving the placeholder", flush=True)
    state = why or "real"
    if not why and (shots.privacy() or blur):
        try:
            body, ctype, state = shots.blur(body), "image/jpeg", "blurred"
        except Exception:
            body, ctype, state = shots.PLACEHOLDER, "image/png", "could not blur"
    return Response(body, media_type=ctype, headers={"Cache-Control": "no-store", "X-Gist-Shot": state})


@app.get("/api/photo")
async def photo(u: str = ""):
    """A photo an agent reported (u = that image URL, only if reported in a run or recording). 404 → use the shot."""
    from app import photos
    hit = await photos.get(u)
    if hit is None:
        raise HTTPException(404, "no photo")
    body, ctype = hit
    return Response(body, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})
