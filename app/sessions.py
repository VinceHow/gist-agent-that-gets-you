"""In-memory sessions, plus the seams to the intent engine and the executor.

The engine and executor are imported lazily: when one is missing, a small built-in fallback keeps the
API walkable (scripted invitations, plain-words playback, fake agent runs). Same signatures as the real ones.
"""
from __future__ import annotations
import asyncio, time, uuid
from dataclasses import dataclass, field

from app.core.intent import Answer, Intent
from app.core.packs import Pack, load_pack
from app.core import events


@dataclass
class Session:
    id: str
    pack: Pack
    intent: Intent
    invitation: dict | None = None
    asked: int = 0
    runs: list[str] = field(default_factory=list)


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
             "stage": s.get("stage", "")} for s in pack.sources]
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


# ---------- seams ----------
async def next_invitation(pack: Pack, intent: Intent) -> dict | None:
    e = _engine()
    return await e.next_invitation(pack, intent) if e else _fb_next(pack, intent)


async def playback(pack: Pack, intent: Intent) -> dict:
    e = _engine()
    return await e.playback(pack, intent) if e else _fb_playback(pack, intent)


def apply_edits(intent: Intent, edits: dict) -> Intent:
    e = _engine()
    return e.apply_edits(intent, edits) if e else _fb_edits(intent, edits)


def progress(pack: Pack, intent: Intent) -> dict:
    e = _engine()
    return e.progress(pack, intent) if e else _fb_progress(pack, intent)


async def run_plan(run_id: str, pack: Pack, intent: Intent) -> None:
    x = _executor()
    try:
        if x and hasattr(x, "run_plan"):
            await x.run_plan(run_id, pack, intent)
        else:
            await _fb_run_plan(run_id, pack, intent)
    except Exception as exc:  # never leave the stream hanging
        events.log_event(run_id, "agent.error", {"source": "run", "error": events.scrub(str(exc))[:300]})
        events.log_event(run_id, "run.done", {"stats": {"agents": 0, "sites": 0, "steps": 0, "seconds": 0}})


async def reply(run_id: str, source: str, text: str) -> None:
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
async def create(pack_name: str) -> Session:
    pack = load_pack(pack_name)
    s = Session(id=uuid.uuid4().hex[:10], pack=pack, intent=Intent(pack=pack.name))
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
