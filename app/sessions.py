"""In-memory sessions, plus the seams to the intent engine and the executor.

The engine and executor are imported lazily: when one is missing, a small built-in fallback keeps the
API walkable (scripted invitations, plain-words playback, fake agent runs). Same signatures as the real ones.
"""
from __future__ import annotations
import asyncio, logging, os, time, uuid
from dataclasses import dataclass, field

from app.core.intent import Answer, Intent
from app.core.packs import Pack, list_packs, load_pack
from app.core import events

_log = logging.getLogger("gist.sessions")


@dataclass
class Session:
    id: str
    pack: Pack
    intent: Intent
    invitation: dict | None = None
    asked: int = 0
    runs: list[str] = field(default_factory=list)
    goal: str = ""
    scout_run: str | None = None
    scout_started: float = 0.0
    survey: dict | None = None
    survey_task: asyncio.Task | None = None
    planning: bool = False      # the agent is planning this journey (scout, then a generated pack)
    planned: bool = False       # the plan is ready and s.pack is the generated one
    memory: list = field(default_factory=list)   # what we remembered about this person (app/memory.py)
    brief: dict | None = None                    # the last brief shown, remembered on Go


SESSIONS: dict[str, Session] = {}
TASKS: set[asyncio.Task] = set()
RECORDED = __import__("pathlib").Path(__file__).resolve().parents[1] / "docs" / "recorded"


def _engine():
    try:
        from app.core import engine
        return engine
    except ImportError:
        return None


def _executor():
    try:
        from app.core import executor
        return executor
    except ImportError:
        return None


# ---------- fallback engine ----------
def _fb_next(pack: Pack, intent: Intent) -> dict | None:
    return next((dict(inv) for inv in pack.scripted if inv["dimension"] not in intent.values), None)


def _words(v) -> str:
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{k}: {x}" for k, x in v.items())
    return str(v)


def _fb_playback(pack: Pack, intent: Intent) -> dict:
    labels = {d.id: d.label for d in pack.dimensions}
    lines = [f"{labels.get(k, k)}: {_words(v)}" for k, v in intent.values.items()]
    return {
        "headline": pack.goal,
        "summary": "; ".join(lines) or "Nothing set yet.",
        "priorities": intent.priorities or lines,
        "deal_breakers": intent.deal_breakers,
        "trade_offs": intent.trade_offs,
        "may_do_alone": intent.may_do_alone or ["Search and read public pages", "Compare options"],
        "must_ask_first": intent.must_ask_first or [f"Before anything that would {g}" for g in pack.guardrails],
    }


def _fb_edits(intent: Intent, edits: dict) -> Intent:
    for k, v in (edits or {}).items():
        if k in Intent.model_fields and isinstance(v, list):
            setattr(intent, k, [str(x) for x in v])
    return intent


def _fb_progress(pack: Pack, intent: Intent) -> dict:
    return {"asked": len(intent.answers), "total": max(len(pack.scripted), len(intent.answers))}


async def _fb_run_plan(run_id: str, pack: Pack, intent: Intent) -> None:
    from app.core.fakes import FakeAgentRun
    t0, steps = time.time(), 0
    plan = [{"source": s["id"], "lens": s.get("lens", ""), "name": s.get("name", ""), "url": s.get("url", ""),
             "stage": s.get("stage", "")} for s in pack.sources if s.get("stage") != "scout"]
    events.log_event(run_id, "run.started", {"plan": plan})
    for stage in dict.fromkeys(s["stage"] for s in plan):
        events.log_event(run_id, "stage.started", {"stage": stage})
        for s in [p for p in pack.sources if p.get("stage") == stage]:
            run = FakeAgentRun(s["id"], s.get("task", ""), pack.result_schema)
            events.log_event(run_id, "agent.started", {"source": s["id"]})
            async for ev in run.events():
                if ev["kind"] == "step":
                    steps += 1
                    events.log_event(run_id, "agent.step", {"source": s["id"], "text": ev["text"]})
                elif ev["kind"] == "answer":
                    events.log_event(run_id, "agent.answer", {"source": s["id"], "data": ev["data"]})
    events.log_event(run_id, "synthesis", {"top": [], "areas": [], "note": "Fake run: no real results."})
    events.log_event(run_id, "run.done", {"stats": {"agents": len(plan), "sites": len(plan), "steps": steps,
                                                    "seconds": round(time.time() - t0, 1)}})


SCOUT_FAST_CAP = float(os.environ.get("GIST_SCOUT_FAST_CAP", "5"))   # scout seconds on a close past journey
SCOUT_LIMIT = 100.0   # seconds before the survey stops waiting for the scout
CLASSIFY_TIMEOUT = 5.0


async def _fb_run_scout(run_id: str, pack: Pack, goal: str) -> None:
    await asyncio.sleep(0.05)
    seed = (pack.candidates or {}).get("seed", [])
    events.log_event(run_id, "scout.done", {"facts": [], "candidates": list(seed), "ranges": {}})


def _fb_survey(pack: Pack, goal: str, scout: dict | None) -> dict:
    out = {"title": pack.title, "intro": pack.goal, "questions": [dict(q) for q in pack.scripted],
           "grounded_in": list((scout or {}).get("facts", []))}
    said = [f"{pack.dimension(k).label}: {_words(v)}" for k, v in ((pack.persona or {}).get("given") or {}).items()
            if pack.dimension(k) is not None]
    if said:
        out["given"] = said
    return out


async def classify(goal: str, packs: list[str]) -> str:
    """Pick the pack that fits a free-text goal. Any error or slowness falls back to the default pack."""
    default = os.environ.get("GIST_DEFAULT_PACK", "")  # set by scripts/dev.sh; the core names no pack
    fallback = default if default in packs else packs[0]
    if not goal.strip() or len(packs) == 1:
        return fallback
    try:
        from app.core.model import call_model
        cards = "\n".join(f"- {n}: {load_pack(n).goal}" for n in packs)
        out = await asyncio.wait_for(call_model(
            "Pick the one pack that best fits the user's goal. Answer with its name only.",
            f"Goal: {goal}\nPacks:\n{cards}",
            {"type": "object", "properties": {"pack": {"type": "string", "enum": packs}}, "required": ["pack"]}),
            CLASSIFY_TIMEOUT)
        name = out.get("pack")
        return name if name in packs else fallback
    except Exception:
        return fallback


async def run_scout(run_id: str, pack: Pack, goal: str, cap: float | None = None) -> None:
    x = _executor()
    try:
        if x and hasattr(x, "run_scout"):
            await (x.run_scout(run_id, pack, goal, cap=cap) if cap else x.run_scout(run_id, pack, goal))
        else:
            await _fb_run_scout(run_id, pack, goal)
    except Exception as exc:
        _log.warning("scout %s stopped: %s", run_id, events.scrub(str(exc))[:300])
        events.log_event(run_id, "agent.error", {"source": "scout",
                                                 "error": "The quick look-around hit a snag; carrying on with what we have."})
    if not any(e["type"] == "scout.done" for e in events.read_events(run_id)):
        events.log_event(run_id, "scout.done", {"facts": [], "candidates": [], "ranges": {}})  # never leave it open


async def _with_memory(fn, *args, memory=None, **extra):
    """Call fn with memory= (and recipes=) when it takes them; without whichever it doesn't."""
    extra = {k: v for k, v in extra.items() if v}
    if memory:
        extra["memory"] = memory
    while extra:
        try:
            return await fn(*args, **extra)
        except TypeError as exc:
            bad = next((k for k in extra if f"'{k}'" in str(exc)), None)
            if bad is None:
                break
            extra.pop(bad)
    return await fn(*args)


async def make_survey(pack: Pack, goal: str, scout: dict | None, memory: list | None = None) -> dict:
    e = _engine()
    if e and hasattr(e, "make_survey"):
        try:
            sv = await _with_memory(e.make_survey, pack, goal, scout, memory=memory)
            if sv and sv.get("questions"):
                return sv
        except Exception:
            pass
    return _fb_survey(pack, goal, scout)


def scout_result(s: "Session") -> tuple[bool, dict | None]:
    """(finished, scout.done data). Finished also when the scout errored out or ran past the limit. A session being
    planned is finished only once its plan is ready."""
    if not s.scout_run:
        return True, None
    if s.planning and not s.planned:
        return False, None
    evs = events.read_events(s.scout_run)
    done = next((e["data"] for e in evs if e["type"] == "scout.done"), None)
    if done is not None:
        return True, done
    if time.time() - s.scout_started > SCOUT_LIMIT:
        return True, None
    return False, None


async def survey_status(s: "Session") -> dict:
    if s.survey:
        return {"status": "ready", "survey": s.survey}
    if s.survey_task is None:
        finished, scout = scout_result(s)
        if not finished:
            return {"status": "pending"}

        async def build():
            s.survey = await make_survey(s.pack, s.goal, scout, s.memory)
        s.survey_task = asyncio.create_task(build())
        TASKS.add(s.survey_task)
        s.survey_task.add_done_callback(TASKS.discard)
    try:  # most surveys come back quickly; don't make the UI poll again if so
        await asyncio.wait_for(asyncio.shield(s.survey_task), 2.5)
    except asyncio.TimeoutError:
        return {"status": "pending"}
    except Exception:
        s.survey = _fb_survey(s.pack, s.goal, None)
    return {"status": "ready", "survey": s.survey}


# ---------- seams ----------
async def next_invitation(pack: Pack, intent: Intent) -> dict | None:
    e = _engine()
    return await e.next_invitation(pack, intent) if e else _fb_next(pack, intent)


async def playback(pack: Pack, intent: Intent, scout: dict | None = None, memory: list | None = None) -> dict:
    e = _engine()
    if not e:
        return _fb_playback(pack, intent)
    try:
        return await _with_memory(e.playback, pack, intent, scout, memory=memory)
    except TypeError:  # an engine without the scout argument
        return await e.playback(pack, intent)


def session_scout(s: "Session") -> dict | None:
    """What the session's scout found (scout.done data), if it has finished."""
    return scout_result(s)[1] if s.scout_run else None


def apply_edits(intent: Intent, edits: dict, pack: Pack | None = None) -> Intent:
    e = _engine()
    if not e:
        return _fb_edits(intent, edits)
    intent = e.apply_edits(intent, edits)
    if pack is not None and hasattr(e, "apply_given_edits"):   # "You said" lines map back to their values
        intent = e.apply_given_edits(pack, intent, edits)
    return intent


def progress(pack: Pack, intent: Intent) -> dict:
    e = _engine()
    return e.progress(pack, intent) if e else _fb_progress(pack, intent)


async def run_plan(run_id: str, pack: Pack, intent: Intent) -> None:
    x = _executor()
    from app.core import act
    acting = act.prepare(run_id, pack, intent)   # before the run, so the stream stays open for the act events
    try:
        if x and hasattr(x, "run_plan"):
            await x.run_plan(run_id, pack, intent)
        else:
            await _fb_run_plan(run_id, pack, intent)
        if acting:
            act.propose(run_id)
        from app import shots
        if shots.recording():  # keep this run's screenshots for an offline replay
            await shots.save_all(events.read_events(run_id))
    except Exception as exc:  # never leave the stream hanging
        _log.warning("run %s stopped: %s", run_id, events.scrub(str(exc))[:300])
        events.log_event(run_id, "agent.error", {"source": "run",
                                                 "error": "Something went wrong running this; showing what we have."})
        if not any(e["type"] == "run.done" for e in events.read_events(run_id)):
            events.log_event(run_id, "run.done", {"stats": {"agents": 0, "sites": 0, "steps": 0, "seconds": 0}})
        st = act.ACTS.get(run_id)
        if acting and st is not None and not st.closed and not st.actions:
            st.closed = True               # no actions came of it: end the stream instead of holding it open
            events.log_event(run_id, "act.closed", {"reason": "stopped"})


# ---------- stage replays: recorded research, then the act stage live ----------
REPLAY_SPEED = 8.0
REPLAY_MAX_GAP = 3.0   # seconds of silence at most, whatever the recording did


def _sources_in(path) -> set:
    found = set()
    for e in _load_jsonl(path):
        d = e.get("data") or {}
        if d.get("source"):
            found.add(d["source"])
        found.update(p.get("source") for p in d.get("plan") or [] if isinstance(p, dict))
    return found


def newest_recording(folder, pack: "Pack | None" = None) -> "Path | None":
    """Newest recording in the folder; with a pack, the newest one made from that pack's sources."""
    from pathlib import Path
    files = sorted(Path(folder).glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if Path(folder).is_dir() else []
    if pack is not None:
        ids = {src.get("id") for src in pack.sources}
        files = [f for f in files if _sources_in(f) & ids]
    return files[-1] if files else None


def _load_jsonl(path) -> list[dict]:
    import json
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


async def replay_file(run_id: str, path, speed: float = REPLAY_SPEED) -> list[dict]:
    """Re-emit a recording under a new run id, timing divided by speed. A recording's own act stage is left out:
    actions are only ever proposed and approved live."""
    recorded = _load_jsonl(path)
    act_ids = {a.get("id") for e in recorded if e.get("type") == "act.proposed"
               for a in (e.get("data") or {}).get("actions", [])}
    prev, out = None, []
    for ev in recorded:
        typ, data = ev.get("type", ""), dict(ev.get("data") or {})
        if typ.startswith(("act.", "calendar.")) or (typ.startswith("agent.") and data.get("source") in act_ids):
            continue
        t = ev.get("t")
        if prev is not None and t is not None:
            await asyncio.sleep(min(max(0.0, (t - prev) / max(speed, 0.01)), REPLAY_MAX_GAP))
        prev = t if t is not None else prev
        if typ == "run.started":
            data.update(recorded=True, speed=speed)
        out.append(events.log_event(run_id, typ, data))
    return out


async def replay_plan(run_id: str, pack: Pack, intent: Intent, speed: float = REPLAY_SPEED) -> None:
    """The stage path: the newest recorded research run, sped up, then the act stage for real on its top picks."""
    from app.core import act
    acting = act.prepare(run_id, pack, intent)
    try:
        path = newest_recording(RECORDED, pack)
        if path is None:
            raise RuntimeError("no recorded run in docs/recorded/")
        evs = await replay_file(run_id, path, speed)
        if not any(e["type"] == "run.done" for e in evs):
            events.log_event(run_id, "run.done", {"stats": {"agents": 0, "sites": 0, "steps": 0, "seconds": 0}})
        if acting:
            act.propose(run_id)
    except Exception as exc:
        _log.warning("run %s stopped: %s", run_id, events.scrub(str(exc))[:300])
        events.log_event(run_id, "agent.error", {"source": "run",
                                                 "error": "Something went wrong running this; showing what we have."})
        events.log_event(run_id, "run.done", {"stats": {"agents": 0, "sites": 0, "steps": 0, "seconds": 0}})


async def replay_scout(run_id: str, pack: Pack, goal: str, speed: float = REPLAY_SPEED) -> None:
    path = newest_recording(RECORDED / "scout", pack)
    if path is None:  # nothing recorded: the quick built-in scout keeps the rehearsal going
        await _fb_run_scout(run_id, pack, goal)
        return
    evs = await replay_file(run_id, path, speed)
    if not any(e["type"] == "scout.done" for e in evs):
        events.log_event(run_id, "scout.done", {"facts": [], "candidates": [], "ranges": {}})


async def reply(run_id: str, source: str, text: str) -> None:
    from app.core import act
    if await act.reply(run_id, source, text):
        return
    x = _executor()
    if x and hasattr(x, "reply"):
        await x.reply(run_id, source, text)


async def replay(run_id: str, recorded_run_id: str, speed: float = 1.0) -> None:
    x = _executor()
    if x and hasattr(x, "replay"):
        await x.replay(run_id, recorded_run_id, speed)
        return
    try:
        from app.core import replay as rp  # may exist separately from the executor
    except ImportError:
        rp = None
    if rp:
        await rp.replay(run_id, recorded_run_id, speed)
        return
    import json
    from pathlib import Path
    path = RECORDED / f"{recorded_run_id}.jsonl"
    recorded = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    prev = recorded[0]["t"] if recorded else 0
    for ev in recorded:
        await asyncio.sleep(min(max(ev["t"] - prev, 0) / max(speed, 0.01), 2.0))
        prev = ev["t"]
        data = dict(ev.get("data") or {})
        if ev["type"] == "run.started":
            data["recorded"] = True
        events.log_event(run_id, ev["type"], data)


def background(coro) -> None:
    t = asyncio.create_task(coro)
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)


# ---------- session store ----------
# ---------- planned journeys: the agent scouts, then writes the journey (a generated pack) ----------
PLANNING_RUNS: set[str] = set()   # scout runs whose stream ends at plan.ready, not scout.done (kept for replays)
PLAN_TIMEOUT = float(os.environ.get("GIST_PLAN_TIMEOUT", "90"))


def budget() -> dict:
    return {"max_agents": int(os.environ.get("GIST_MAX_AGENTS_PER_RUN", "6")),
            "max_minutes": float(os.environ.get("GIST_MAX_MINUTES", "6"))}


def scout_pack(goal: str) -> Pack:
    """A small, domain-free scout for any goal: two quick agents look at the world before anything is planned."""
    findings = {"type": "object", "properties": {"findings": {"type": "array", "items": {
        "type": "object", "properties": {"subject": {"type": "string"}, "summary": {"type": "string"},
                                         "url": {"type": "string"}}, "required": ["subject", "summary"]}},
        "note": {"type": "string"}}, "required": ["findings"]}
    return Pack(
        name="plan", title=(goal.strip()[:80] or "Your goal"), goal=goal, persona={"city": ""}, dimensions=[],
        scripted=[], task_template="{task}", synthesis="", guardrails=[], result_schema=findings,
        candidates={"label": "option", "seed": []}, agent="h/web-scraper-flash",
        sources=[
            {"id": "scout-options", "stage": "scout", "lens": "What people choose between", "name": "Web search",
             "url": "https://www.bing.com/", "agent": "h/web-scraper-flash", "max_seconds": 90,
             "task": "Someone in the UK wants this: {goal}. Find what people usually choose between for it: the "
                     "main options, kinds or places, and what makes them pick one over another. Name real ones."},
            {"id": "scout-costs", "stage": "scout", "lens": "Cost and where to get it", "name": "Web search",
             "url": "https://www.bing.com/", "agent": "h/web-scraper-flash", "max_seconds": 90,
             "task": "Someone in the UK wants this: {goal}. Find what it typically costs (low, typical, high, in "
                     "pounds) and the main websites or places in the UK where people find or buy it."},
        ])


async def plan_for(goal: str, scout: dict | None, memory: list | None = None,
                   recipes: list | None = None) -> tuple[Pack, bool]:
    """(pack, planned): the planner's journey for this goal, else the closest written pack."""
    try:
        from app.core import planner
        async def call(*a, **k):
            r = planner.plan_journey(*a, **k)
            return await r if asyncio.iscoroutine(r) else r
        out = await asyncio.wait_for(_with_memory(call, goal, scout or {}, budget(), memory=memory,
                                                recipes=recipes), PLAN_TIMEOUT)
        if isinstance(out, Pack) and out.sources:
            return out, bool(getattr(out, "planned", True))   # the planner marks its own fallbacks
    except Exception:
        pass
    names = list_packs()
    default = os.environ.get("GIST_DEFAULT_PACK", "")
    name = default if os.environ.get("GIST_FAKE") == "1" and default in names else await classify(goal, names)
    return load_pack(name), False


def plan_card(pack: Pack, planned: bool) -> dict:
    lenses = [{"lens": src.get("lens", ""), "name": src.get("name", ""), "url": src.get("url", "")}
              for src in pack.sources if src.get("stage") != "scout"]
    acts = [a.get("title", a.get("id", "")) for a in (pack.act or {}).get("actions") or []]
    return {"title": pack.title, "goal": pack.goal, "lenses": lenses, "questions": len(pack.scripted),
            "actions": acts, "planned": planned}


async def _scout_and_plan(s: "Session", goal: str) -> None:
    run = s.scout_run
    try:
        from app import memory
        recalled, recipes = await asyncio.gather(memory.recall(goal), memory.recall_recipes(goal))
        fast = os.environ.get("GIST_RECIPE_FASTPATH", "1") != "0" and memory.close_match(goal, (recipes or [None])[0])
        await run_scout(run, s.pack, goal, cap=SCOUT_FAST_CAP if fast else None)   # a close past journey: short look
        s.memory = list(recalled or [])
        recipes = list(recipes or [])
        if s.memory:
            events.log_event(run, "memory.recalled", {"facts": s.memory})
        if recipes:
            events.log_event(run, "recipe.recalled", {"titles": [r.get("title", "") for r in recipes]})
        _, scout = next(((True, e["data"]) for e in events.read_events(run) if e["type"] == "scout.done"),
                        (True, None))
        pack, planned = await plan_for(goal, scout, s.memory, recipes)
        s.pack = pack
        s.intent = Intent(pack=pack.name, notes=goal)
        card = plan_card(pack, planned)
        if recipes:
            card["built_on"] = [r.get("title", "") for r in recipes]
        events.log_event(run, "plan.ready", card)
    except Exception as exc:
        _log.warning("planning %s stopped: %s", run, events.scrub(str(exc))[:300])
        events.log_event(run, "agent.error", {"source": "plan",
                                              "error": "Something went wrong planning this; using a simpler plan."})
        events.log_event(run, "plan.ready", plan_card(s.pack, False))
    finally:
        s.planned = True


async def create_planned(goal: str) -> Session:
    """A session for any goal: scout first, then the agent plans the journey; the survey waits for the plan."""
    pack = scout_pack(goal)
    s = Session(id=uuid.uuid4().hex[:10], pack=pack, intent=Intent(pack=pack.name, notes=goal), goal=goal,
                planning=True)
    s.scout_run, s.scout_started = events.new_run(), time.time()
    PLANNING_RUNS.add(s.scout_run)
    SESSIONS[s.id] = s
    background(_scout_and_plan(s, goal))
    return s


async def create(pack_name: str, goal: str = "", scout: bool = False, replay: bool = False,
                 speed: float = REPLAY_SPEED) -> Session:
    pack = load_pack(pack_name)
    s = Session(id=uuid.uuid4().hex[:10], pack=pack, intent=Intent(pack=pack.name), goal=goal)
    if goal:
        s.intent.notes = goal
    if scout:
        s.scout_run, s.scout_started = events.new_run(), time.time()
        background(replay_scout(s.scout_run, pack, goal, speed) if replay else run_scout(s.scout_run, pack, goal))
    s.invitation = await next_invitation(pack, s.intent)
    if s.invitation:
        s.asked = 1
    SESSIONS[s.id] = s
    return s


async def answer(s: Session, invitation_id: str, dimension: str, value) -> dict | None:
    s.intent.apply(Answer(invitation_id=invitation_id, dimension=dimension, value=value))
    s.invitation = await next_invitation(s.pack, s.intent)
    if s.invitation:
        s.asked += 1
    return s.invitation


def apply_answers(s: Session, answers: list[dict]) -> None:
    for a in answers:
        s.intent.apply(Answer(invitation_id=a["invitation_id"], dimension=a["dimension"], value=a.get("value")))
