"""The act stage: after the proposal, Gist proposes actions from the pack (`act:`); nothing runs until the person
approves that one action. A `book`-kind action fills a real form with the person's details, pauses before the final
send, and sends only after a second explicit tap (/send). Every sent request is appended to runs/bookings.jsonl so it
can be cancelled later.

Personal details come from the environment (GIST_CONTACT_NAME / _EMAIL / _PHONE); events.scrub hides them in every
event. Screenshots of an act agent are served live through /api/run/{run}/act/{id}/shot and never saved to disk, so
recordings and replays of this stage show the placeholder.
"""
from __future__ import annotations
import asyncio, json, os, re, time
from dataclasses import dataclass, field
from types import SimpleNamespace

from app.core import events, holo
from app.core.events import log_event, read_events
SEND_WAIT = float(os.environ.get("GIST_SEND_WAIT", "600"))   # how long a filled form waits for the Send tap
MAX_PICKS = 3
# before the Send tap, any click on these stops the agent (on top of the core stop words)
PRE_SEND_STOPS = ["send", "submit", "send message", "send email", "confirm"]
SEND_NOW = ("Approved by the person. Press the final send/submit button now, once, then report the confirmation "
            "text you see.")
DONT_SEND = "Not approved. Do NOT press send or submit. Stop now and report that nothing was sent."
GATE_NOTE = ("\nWhen the form is completely filled, call request_send with a one-line summary instead of pressing "
             "the final send/submit button, and wait for its answer. Press send only if it says approved.")
RESULT_SCHEMA = {"type": "object", "properties": {"sent": {"type": "boolean"}, "confirmation": {"type": "string"}},
                 "required": ["sent"]}


@dataclass
class Action:
    id: str
    kind: str
    title: str
    detail: str = ""
    spec: dict = field(default_factory=dict)
    pick: dict = field(default_factory=dict)
    status: str = "proposed"   # proposed | running | ready | sending | sent | done | declined | error
    run: object = None
    decision: asyncio.Queue | None = None
    asking: bool = False       # the agent asked an ordinary question and waits for /reply


@dataclass
class ActState:
    pack: object
    intent: object
    actions: dict = field(default_factory=dict)
    slots: list = field(default_factory=list)
    tasks: set = field(default_factory=set)
    closed: bool = False


ACTS: dict[str, ActState] = {}


def has(run_id: str) -> bool:
    return run_id in ACTS


def prepare(run_id: str, pack, intent) -> bool:
    """Register the run before it starts, so its stream stays open past run.done for the act events."""
    if not (getattr(pack, "act", None) or {}).get("actions"):
        return False
    ACTS[run_id] = ActState(pack, intent)
    return True


class _Fmt(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def _fill(text: str, ctx: dict) -> str:
    return (text or "").format_map(_Fmt(ctx))


def contact() -> dict:
    return {"contact_name": os.environ.get("GIST_CONTACT_NAME", "").strip(),
            "contact_email": os.environ.get("GIST_CONTACT_EMAIL", "").strip(),
            "contact_phone": os.environ.get("GIST_CONTACT_PHONE", "").strip()}


def propose(run_id: str) -> list[dict]:
    st = ACTS.get(run_id)
    if not st:
        return []
    synth = next((e["data"] for e in reversed(read_events(run_id)) if e["type"] == "synthesis"), {}) or {}
    top = [t for t in synth.get("top") or [] if isinstance(t, dict)][:MAX_PICKS]
    out = []
    for spec in st.pack.act.get("actions") or []:
        if spec.get("per_pick"):
            for i, pick in enumerate(top, 1):
                if not str(pick.get("url", "")).startswith("http"):
                    continue
                a = Action(f"{spec['id']}-{i}", spec.get("kind", spec["id"]), _fill(spec.get("title", ""), pick),
                           " · ".join(str(pick[k]) for k in ("price", "area") if pick.get(k)), spec, pick)
                st.actions[a.id] = a
        else:
            a = Action(spec["id"], spec.get("kind", spec["id"]), spec.get("title", spec["id"]), "", spec)
            st.actions[a.id] = a
    out = [{"id": a.id, "kind": a.kind, "title": a.title, "detail": a.detail} for a in st.actions.values()]
    log_event(run_id, "act.proposed", {"actions": out})
    return out


def _get(run_id: str, act_id: str) -> tuple[ActState, Action]:
    st = ACTS.get(run_id)
    if not st or act_id not in st.actions:
        raise KeyError(act_id)
    return st, st.actions[act_id]


def _bg(st: ActState, coro) -> None:
    t = asyncio.create_task(coro)
    st.tasks.add(t)
    t.add_done_callback(st.tasks.discard)


def approve(run_id: str, act_id: str) -> dict:
    st, a = _get(run_id, act_id)
    if a.status != "proposed":
        return {"status": a.status}
    a.status = "running"
    log_event(run_id, "act.approved", {"id": a.id})
    _bg(st, _run_action(run_id, st, a))
    return {"status": a.status}


async def decline(run_id: str, act_id: str) -> dict:
    st, a = _get(run_id, act_id)
    if a.status in ("sent", "sending", "done", "declined"):
        return {"status": a.status}
    if a.status == "ready" and a.decision:
        await a.decision.put("decline")   # the waiting action tells the agent not to send and stops it
    elif a.run is not None:
        await a.run.cancel()
    a.status = "declined"
    log_event(run_id, "act.declined", {"id": a.id})
    _maybe_close(run_id, st)
    return {"status": a.status}


async def send(run_id: str, act_id: str) -> dict:
    """The person's final Send tap for one filled form."""
    st, a = _get(run_id, act_id)
    if a.status != "ready" or not a.decision:
        return {"status": a.status}
    a.status = "sending"
    await a.decision.put("send")
    return {"status": a.status}


async def reply(run_id: str, source: str, text: str) -> bool:
    """Answer an act agent's ordinary question. False when `source` isn't an act agent of this run."""
    st = ACTS.get(run_id)
    a = st.actions.get(source) if st else None
    if not a or a.run is None or not a.asking:
        return False
    a.asking = False
    log_event(run_id, "agent.step", {"source": a.id, "text": f"You answered: {text}"[:90]})
    await a.run.reply(text)
    return True


def latest_shot(run_id: str, act_id: str) -> str | None:
    try:
        _, a = _get(run_id, act_id)
    except KeyError:
        return None
    shots = getattr(a.run, "shots", None) or []
    return shots[-1] if shots else None


TERMINAL = {"done", "sent", "declined", "error"}


def _maybe_close(run_id: str, st: ActState) -> None:
    if st.actions and all(x.status in TERMINAL for x in st.actions.values()) and not st.closed:
        st.closed = True
        log_event(run_id, "act.closed", {})


async def _run_action(run_id: str, st: ActState, a: Action) -> None:
    try:
        if a.kind == "calendar":
            await _calendar(run_id, st, a)
        elif a.kind == "book":
            await _book(run_id, st, a)
        else:
            raise RuntimeError(f"unknown action kind {a.kind}")
    except Exception as exc:
        a.status = "error"
        log_event(run_id, "act.error", {"id": a.id, "error": events.scrub(str(exc))[:200]})
    _maybe_close(run_id, st)


async def _slots(st: ActState) -> list[dict]:
    if not st.slots:
        from app import calendar
        st.slots = await calendar.free_slots(st.pack.act.get("slot_rules") or {})
    return st.slots


async def _calendar(run_id: str, st: ActState, a: Action) -> None:
    from app import calendar
    st.slots = []

    def on_step(text: str, needs_you: bool) -> None:
        if text:
            log_event(run_id, "agent.step", {"source": a.id, "text": text})
        if needs_you:
            log_event(run_id, "calendar.needs_you", {"id": a.id, "message": calendar.NEEDS_YOU})
    st.slots = await calendar.free_slots(st.pack.act.get("slot_rules") or {}, on_step=on_step)
    slots = st.slots
    log_event(run_id, "calendar.slots", {"slots": slots, "source": calendar.LAST_SOURCE, "note": calendar.LAST_NOTE})
    a.status = "done"
    log_event(run_id, "act.done", {"id": a.id})


def _slot_words(slots: list[dict]) -> str:
    labels = [s["label"] for s in slots]
    if not labels:
        return "most weekday evenings and weekends"
    return ", ".join(labels[:-1]) + (" or " if len(labels) > 1 else "") + labels[-1]


def bookings_file():
    return events.RUNS / "bookings.jsonl"   # runs/ is git-ignored


def record(entry: dict) -> None:
    p = bookings_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def bookings() -> list[dict]:
    """Latest state per booking (the file is append-only: later lines update earlier ones)."""
    p = bookings_file()
    if not p.exists():
        return []
    latest: dict[str, dict] = {}
    for line in p.read_text().splitlines():
        try:
            b = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = f"{b.get('run')}/{b.get('id')}"
        latest[key] = {**latest.get(key, {}), **b}
    return list(latest.values())


async def _book(run_id: str, st: ActState, a: Action) -> None:
    who = contact()
    if not all(who.values()):
        raise RuntimeError("contact details are not set (GIST_CONTACT_NAME, _EMAIL, _PHONE in .env.local)")
    slots = await _slots(st)
    ctx = {**a.pick, **who, "slots": _slot_words(slots)}
    ctx["message"] = _fill(a.spec.get("message", ""), ctx)
    task = _fill(a.spec.get("task", ""), ctx) + GATE_NOTE
    guard = SimpleNamespace(guardrails=PRE_SEND_STOPS)
    run = await _start(a, task, guard)
    a.run = run
    a.decision = asyncio.Queue()
    if hasattr(run, "ask_wait"):
        run.ask_wait = SEND_WAIT + 30
        run.ask_timeout_reply = DONT_SEND
    log_event(run_id, "agent.started", {"source": a.id, "view_url": getattr(run, "view_url", None)})
    entry = {"run": run_id, "id": a.id, "pack": st.pack.name, "listing": a.pick.get("title", ""), "url": a.pick.get("url", ""),
             "agent_name": a.pick.get("agent", "") or a.pick.get("agent_name", ""),
             "session": getattr(run, "view_url", None), "cancelled": False}
    approved = False
    async for ev in run.events():
        if ev["kind"] == "step":
            log_event(run_id, "agent.step", {"source": a.id, "text": ev.get("text", "")})
        elif ev["kind"] == "ask" and not ev.get("send"):
            # an ordinary question: a normal check-in card, answered through /api/run/{run}/reply
            a.asking = True
            log_event(run_id, "agent.ask", {"source": a.id, "question": ev.get("question", ""),
                                            "options": ev.get("options", [])})
        elif ev["kind"] == "ask" and not approved:
            a.status = "ready"
            log_event(run_id, "act.ready", {"id": a.id, "shot": f"/api/run/{run_id}/act/{a.id}/shot",
                                            "summary": ev.get("question", ""), "button": ev.get("button", ""),
                                            "fields": ev.get("fields") or {}})
            try:
                choice = await asyncio.wait_for(a.decision.get(), SEND_WAIT)
            except asyncio.TimeoutError:
                choice = "timeout"
            if choice == "send":
                approved = True
                run.allow_irreversible = True        # only now may it press send
                record({**entry, "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "confirmed": False})
                await run.reply(SEND_NOW)
            else:
                await run.reply(DONT_SEND)
                await run.cancel()
                if a.status != "declined":
                    a.status = "declined"
                    log_event(run_id, "act.declined", {"id": a.id})
                return
        elif ev["kind"] == "ask":
            await run.reply("You already have approval for this one send; finish it and report.")
        elif ev["kind"] == "answer":
            data = ev.get("data") or {}
            if not approved:
                raise RuntimeError("the agent finished without pausing before send")
            conf = str(data.get("confirmation") or data.get("note") or "")[:300]
            record({**entry, "confirmed": bool(data.get("sent", True)), "confirmation": conf})
            a.status = "sent"
            log_event(run_id, "act.sent", {"id": a.id, "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                           "confirmation": conf})
            log_event(run_id, "act.done", {"id": a.id})
            return
        elif ev["kind"] == "error":
            raise RuntimeError(ev.get("error", "agent error"))
    if a.status not in ("sent", "declined"):
        raise RuntimeError("the agent stopped before finishing")


async def _start(a: Action, task: str, guard):
    if os.environ.get("GIST_FAKE") == "1":
        return FakeActRun(a.id, task)
    return await holo.start(a.id, a.spec.get("agent", "h/web-surfer-flash"), task, RESULT_SCHEMA,
                            max_seconds=int(a.spec.get("max_seconds", 360)) + int(SEND_WAIT),
                            start_url=a.pick.get("url"), pack=guard, send_gate=True)  # fresh browser profile


class FakeActRun:
    """Fills a pretend form, asks before sending, and 'sends' only if told to. No network."""
    def __init__(self, source_id: str, task: str):
        self.source_id, self.task = source_id, task
        self.view_url = None
        self.shots = ["https://agp.hcompany.ai/api/v1/trajectories/fake-act/shot.png"]
        self.allow_irreversible = False
        self.ask_wait, self.ask_timeout_reply = SEND_WAIT, DONT_SEND
        self.sent = False
        self._replies: asyncio.Queue = asyncio.Queue()
        self.cancelled = False
        self.answer = None

    async def events(self):
        for t in ("Opening the page", "Filling in the form"):
            await asyncio.sleep(0.01)
            yield {"kind": "step", "text": t}
        if "{ask_first}" in self.task:
            yield {"kind": "ask", "question": "Which time suits best?", "options": ["The first", "Any"]}
            self.answer = await self._replies.get()
        yield {"kind": "ask", "question": "The form is filled. Send it?", "options": ["Send", "Don't send"],
               "send": True, "button": "Send", "fields": {"name": "(filled)"}}
        reply = await self._replies.get()
        if self.cancelled or not reply.startswith("Approved"):
            return
        self.sent = self.allow_irreversible
        yield {"kind": "step", "text": "Pressing send"}
        yield {"kind": "answer", "data": {"sent": self.sent, "confirmation": "Thanks, your message has been sent."}}

    async def reply(self, text: str) -> None:
        await self._replies.put(text)

    async def cancel(self) -> None:
        self.cancelled = True
        await self._replies.put("cancelled")
