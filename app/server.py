"""HTTP API: packs, sessions (invitations, playback, go), runs (SSE stream, replies, replay)."""
from __future__ import annotations
import asyncio, json, os, shutil
from collections import OrderedDict
from urllib.parse import urlsplit
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import sessions
from app.core import events
from app.core.packs import list_packs, load_pack

ROOT = Path(__file__).resolve().parents[1]


def load_env_file(path: Path) -> list[str]:
    """Read KEY=VALUE lines into the environment (existing values win). Returns the names set, never values."""
    names = []
    if not path.is_file():
        return names
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.removeprefix("export ").split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v
            names.append(k)
    return names


load_env_file(ROOT / ".env.local")
WEB = ROOT / "web"
HEARTBEAT = 15.0
END_TYPES = {"run.done", "scout.done"}  # a stream closes after its run's last event

app = FastAPI(title="Gist")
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


class AnswersIn(BaseModel):
    answers: list[dict]


class AnswerIn(BaseModel):
    invitation_id: str
    dimension: str
    value: object = None


class GoIn(BaseModel):
    edits: dict[str, list[str]] | None = None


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
            "packs": list_packs()}


@app.get("/api/packs")
def packs():
    first = os.environ.get("GIST_DEFAULT_PACK", "")  # the default pack leads, so the UI shows its example
    names = sorted(list_packs(), key=lambda n: n != first)
    return [_pack_card(load_pack(n)) for n in names]


@app.post("/api/session")
async def new_session(body: NewSession):
    names = list_packs()
    if body.pack and body.pack not in names:
        raise HTTPException(404, "no such pack")
    if not body.pack and not body.goal.strip():
        raise HTTPException(422, "give a goal or a pack")
    pack = body.pack or await sessions.classify(body.goal, names)
    s = await sessions.create(pack, body.goal.strip(), scout=bool(body.goal.strip()))
    return {"id": s.id, "pack": _pack_card(s.pack), "scout_run": s.scout_run,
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
    return await sessions.playback(s.pack, s.intent)


@app.post("/api/session/{sid}/answer")
async def answer(sid: str, body: AnswerIn):
    s = _session(sid)
    inv = await sessions.answer(s, body.invitation_id, body.dimension, body.value)
    return {"invitation": inv, "ready": inv is None, "progress": sessions.progress(s.pack, s.intent)}


@app.get("/api/session/{sid}/playback")
async def playback(sid: str):
    s = _session(sid)
    return await sessions.playback(s.pack, s.intent)


@app.post("/api/session/{sid}/go")
async def go(sid: str, body: GoIn | None = None):
    s = _session(sid)
    if body and body.edits:
        s.intent = sessions.apply_edits(s.intent, body.edits)
    run = events.new_run()
    s.runs.append(run)
    sessions.background(sessions.run_plan(run, s.pack, s.intent))
    return {"run": run}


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
                if ev["type"] in END_TYPES:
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
                if ev["type"] in END_TYPES:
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


# ---------- agent screenshots, fetched server-side so the key never reaches the browser ----------
SHOT_HOSTS = {"agp.eu.hcompany.ai", "agp.hcompany.ai"}
SHOT_CACHE: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
SHOT_CACHE_MAX = 300
SHOT_MAX_BYTES = 10_000_000


def _shot_allowed(u: str) -> bool:
    try:
        p = urlsplit(u)
    except ValueError:
        return False
    return (p.scheme == "https" and p.hostname in SHOT_HOSTS and p.port is None and not p.username
            and not p.password and u.startswith(f"https://{p.hostname}/") and ".." not in p.path)


async def _fetch_shot(u: str) -> tuple[bytes, str]:
    import httpx
    headers = {}
    key = os.environ.get("HAI_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    # httpx drops Authorization if a redirect leaves the host
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
        r = await c.get(u, headers=headers)
    if r.status_code != 200 or len(r.content) > SHOT_MAX_BYTES:
        raise HTTPException(502, f"screenshot unavailable ({r.status_code})")
    ctype = r.headers.get("content-type", "image/png").split(";")[0]
    return r.content, ctype if ctype.startswith("image/") else "image/png"


@app.get("/api/shot")
async def shot(u: str = ""):
    if not _shot_allowed(u):
        raise HTTPException(400, "only agent screenshot URLs")
    hit = SHOT_CACHE.get(u)
    if hit:
        SHOT_CACHE.move_to_end(u)
    else:
        try:
            hit = await _fetch_shot(u)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(502, f"screenshot unavailable ({type(exc).__name__})")
        SHOT_CACHE[u] = hit
        while len(SHOT_CACHE) > SHOT_CACHE_MAX:
            SHOT_CACHE.popitem(last=False)
    body, ctype = hit
    return Response(body, media_type=ctype, headers={"Cache-Control": "private, max-age=86400, immutable"})
