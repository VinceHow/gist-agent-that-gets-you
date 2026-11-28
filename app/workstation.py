"""The calendar on an H Company workstation: a cloud computer whose Chrome keeps the person's sign-in between sessions.

One workstation session is kept open (idle) and reused: each read is a follow-up message to it, because a new session
on the same disk within 30 minutes of the last one fails (409), and a finished session takes no more messages. Its id
lives in runs/ws_session.json. scripts/workstation_login.py signs in once (the person taps Yes on their phone) and
leaves that session open; scripts/ws_warm.sh keeps it alive before a demo.
Read only: the agent is told never to change anything, and any click on an editing control ends the read.
"""
from __future__ import annotations
import asyncio, json, os, uuid
from pathlib import Path

from app.core import events

IDLE_S = int(os.environ.get("GIST_WS_IDLE", "1800"))      # keep the session open this long after each answer
READ_WAIT = float(os.environ.get("GIST_WS_WAIT", "150"))
CALENDAR_URL = "https://calendar.google.com/calendar/r/week"


class Busy(RuntimeError):
    """The workstation's disk is attached to another session (409): try again later or use saved times."""


def session_file() -> Path:
    return Path(events.RUNS) / "ws_session.json"


def saved_session() -> str | None:
    try:
        return json.loads(session_file().read_text()).get("id") or None
    except (OSError, ValueError):
        return None


def save_session(sid: str | None) -> None:
    p = session_file()
    if sid:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"id": sid}))
    elif p.exists():
        p.unlink()


def agent(schema: dict) -> dict:
    return {"name": "gist-calendar-reader",
            "description": "Reads the person's own calendar in Chrome on a cloud computer. Read only.",
            "environments": [{"id": "ws", "kind": "workstation", "storage": {"use_default_volume": True}}],
            "answer_format": schema}


def client():
    import hai_agents
    return hai_agents.AsyncClient()


async def start(task: str, schema: dict, idle_s: int = IDLE_S):
    """A new session on the default disk, kept open for follow-ups. Raises Busy on 409."""
    try:
        h = await client().start_session(agent=agent(schema), messages=task, idle_timeout_s=idle_s,
                                         timezone="Europe/London")
    except Exception as exc:
        if "409" in str(exc) or "attached to session" in str(exc):
            raise Busy("the workstation is busy with another session") from exc
        raise
    save_session(h.id)
    return h


def _dump(ev) -> dict:
    e = ev.model_dump() if hasattr(ev, "model_dump") else dict(ev)
    d = e.get("data") or {}
    e["data"] = d.model_dump() if hasattr(d, "model_dump") else d
    return e


async def ask(h, nonce: str, on_event=None, wait: float = READ_WAIT):
    """The first answer that follows the message carrying `nonce`, from the session's stream."""
    seen_ours = False
    async for ev in h.stream(from_index=0, until="settled", timeout_seconds=wait):
        e = _dump(ev)
        text = json.dumps(e, default=str)
        if not seen_ours:
            seen_ours = nonce in text
            continue
        d = e["data"]
        if on_event:
            res = on_event(e)
            if asyncio.iscoroutine(res):
                res = await res
            if res is False:   # a step crossed a line (e.g. an editing click): stop this session outright
                try:
                    await h.cancel()
                finally:
                    save_session(None)
                return None
        if e.get("type") == "AgentEvent" and d.get("kind") == "answer_event":
            return d.get("answer")
    return None


async def read(task: str, schema: dict, on_event=None, wait: float = READ_WAIT):
    """Run one read on the kept session (a follow-up message), else on a new one. Returns the raw answer."""
    nonce = f"[read {uuid.uuid4().hex[:8]}]"
    message = f"{nonce} {task}"
    sid = saved_session()
    if sid:
        h = client().session(sid)
        try:
            await h.send_message(message)
            return await asyncio.wait_for(ask(h, nonce, on_event, wait), wait + 15)
        except asyncio.TimeoutError:
            raise
        except Exception:
            save_session(None)   # finished or gone: start a fresh one below
    h = await start(message, schema)
    return await asyncio.wait_for(ask(h, nonce, on_event, wait), wait + 15)


PING_TASK = ("Check Chrome still shows the calendar's week view. Change nothing. Answer signed_in (true or false) "
             "with an empty busy list.")


async def ping(schema: dict) -> bool | None:
    """Keep the kept session alive with a tiny read. True/False = signed in or not; None = no session answered."""
    raw = await read(PING_TASK, schema, wait=120)
    if isinstance(raw, dict):
        return raw.get("signed_in")
    return None
