"""The act stage: after the proposal, Gist proposes actions from the pack (`act:`); nothing runs until the person
approves that one action. A `book`-kind action fills a real form with the person's details, pauses before the final
send, and sends only after a second explicit tap (/send). Every sent request is appended to runs/bookings.jsonl so it
can be cancelled later.

Personal details come from the environment (GIST_CONTACT_NAME / _EMAIL / _PHONE); events.scrub hides them in every
event. Screenshots of an act agent are served live through /api/run/{run}/act/{id}/shot and never saved to disk, so
recordings and replays of this stage show the placeholder.
"""
from __future__ import annotations
import asyncio, json, logging, os, re, time
from dataclasses import dataclass, field
from types import SimpleNamespace

from app.core import events, holo
from app.core.events import log_event, read_events

_log = logging.getLogger("gist.act")
SEND_WAIT = float(os.environ.get("GIST_SEND_WAIT", "600"))   # how long a filled form waits for the Send tap
MAX_PICKS = 3
# before the Send tap, any click on these stops the agent (on top of the core stop words)
PRE_SEND_STOPS = ["send", "submit", "send message", "send email", "confirm"]
SEND_NOW = ("Approved by the person. Press the final send/submit button now, once, then report the confirmation "
            "text you see.")
DONT_SEND = "Not approved. Do NOT press send or submit. Stop now and report that nothing was sent."
GATE_NOTE = ("\nWhen the form is completely filled, call request_send with a one-line summary instead of pressing "
             "the final send/submit button, and wait for its answer. Press send only if it says approved. If you "
             "can't get that far, answer sent false with stopped_because: one plain sentence on what you saw.")
RESULT_SCHEMA = {"type": "object", "properties": {"sent": {"type": "boolean"}, "confirmation": {"type": "string"},
                                                "stopped_because": {"type": "string"}}, "required": ["sent"]}


TERMINAL = {"done", "sent", "declined", "error"}


class AgentStopped(RuntimeError):
    """The act agent stopped on its own and said why (an option not offered, an item out of stock...)."""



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
    calendar_done: asyncio.Event = field(default_factory=asyncio.Event)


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


def _tidy(text: str) -> str:
    """Words a person or a business will read: a placeholder nothing could fill is dropped, never shown as {x}."""
    text = re.sub(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}", "", text or "")
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([,.;:!?])", r"\1", text)
    return re.sub(r"[\s:–-]+$", "", text).strip()


def _answers(st: "ActState") -> dict:
    """The person's answers (with units) and the plan's defaults, so a planned message or task can use them."""
    try:
        from app.core.executor import _context
        ctx = _context(st.pack, st.intent)
    except Exception:
        return {}
    return {k: v for k, v in ctx.items() if k not in ("intent", "guardrails", "candidates") and v not in (None, "")}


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
    specs = st.pack.act.get("actions") or []
    answers = _answers(st)
    for spec in specs:
        if spec.get("per_pick"):
            for i, pick in enumerate(top, 1):
                if not str(pick.get("url", "")).startswith("http"):
                    continue
                words = {**{k: v for k, v in answers.items() if k not in pick},       # the pick's own fields
                         **{k: v for k, v in pick.items() if v not in (None, "")}}    # never take their answers
                words.setdefault("title", f"pick {i}")
                a = Action(f"{spec['id']}-{i}", spec.get("kind", spec["id"]),
                           _tidy(_fill(spec.get("title", ""), words)) or f"Next step for pick {i}",
                           " · ".join(str(pick[k]) for k in ("price", "area") if pick.get(k)), spec, pick)
                st.actions[a.id] = a
        else:
            a = Action(spec["id"], spec.get("kind", spec["id"]), spec.get("title", spec["id"]), "", spec)
            st.actions[a.id] = a
    if not st.actions:          # nothing to do: close the act stage so the run's stream ends
        st.closed = True
        log_event(run_id, "act.closed", {"reason": "no picks to act on"})
        return []
    from app import calendar
    tap = calendar.needs_tap()
    out = [{"id": a.id, "kind": a.kind, "title": a.title, "detail": a.detail,
            **({"tap": True} if tap and a.kind == "calendar" else {})} for a in st.actions.values()]
    log_event(run_id, "act.proposed", {"actions": out})
    _auto_calendar(run_id, st)
    return out


def _auto_calendar(run_id: str, st: "ActState") -> None:
    """Reading the calendar changes nothing, so a free read (iCal, saved times) starts on its own; one that starts a
    paid agent (calendar.needs_tap) waits for the person's tap. Anything that sends or pays still waits for its own
    approve and Send."""
    from app import calendar
    cal = next((x for x in st.actions.values() if x.kind == "calendar" and x.status == "proposed"), None)
    if cal is None or calendar.needs_tap():
        return
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return   # called outside the server's loop (some tests): it starts when approved or when a request needs it
    approve(run_id, cal.id, auto=True)


def _get(run_id: str, act_id: str) -> tuple[ActState, Action]:
    st = ACTS.get(run_id)
    if not st or act_id not in st.actions:
        raise KeyError(act_id)
    return st, st.actions[act_id]


def _bg(st: ActState, coro) -> None:
    t = asyncio.create_task(coro)
    st.tasks.add(t)
    t.add_done_callback(st.tasks.discard)


_CONTACT = re.compile(r"name|e-?mail|phone|tel|mobile", re.I)
_MESSAGE = re.compile(r"message|comment|enquir|question|note|details", re.I)
_TICK = {"true", "false", "yes", "no", "checked", "unchecked", "ticked", "unticked", "on", "off", "selected"}


def _sentence(text: str, limit: int = 160) -> str:
    t = " ".join(str(text or "").split())
    m = re.match(r"(.+?[.!?])(\s|$)", t)
    t = m.group(1) if m else t
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def ready_card(ev: dict, our_message: str = "") -> dict:
    """What the Send card shows: who it goes to, the message, the contact details, one sentence of summary."""
    fields = ev.get("fields") if isinstance(ev.get("fields"), dict) else {}
    details, message = [], ""
    for k, v in fields.items():
        if isinstance(v, bool) or v is None or str(v).strip().lower() in _TICK:
            continue   # tick boxes and switches are not worth a line
        label, value = str(k).strip(), str(v).strip()
        if not value:
            continue
        if _MESSAGE.search(label) and len(value) > len(message):
            message = value
        elif _CONTACT.search(label):
            details.append({"label": label[:40], "value": value[:120]})
    return {"to": str(ev.get("recipient") or "").strip()[:80], "message": (message or our_message)[:1200],
            "details": details[:6], "summary": _sentence(ev.get("question", "")),
            "button": ev.get("button", ""), "fields": fields}


def approve(run_id: str, act_id: str, auto: bool = False) -> dict:
    st, a = _get(run_id, act_id)
    if a.status != "proposed":
        return {"status": a.status}
    if auto and a.kind != "calendar":
        raise ValueError("only the read-only calendar check may start without the person's approval")
    if auto:
        from app import calendar
        if calendar.needs_tap():
            raise ValueError("this calendar read starts a paid agent: it waits for the person's tap")
    a.status = "running"
    events.PRIVATE_SOURCES.add(a.id)   # its steps may carry the person's details
    log_event(run_id, "act.approved", {"id": a.id, **({"auto": True} if auto else {})})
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


def shots_of(run_id: str, act_id: str) -> list[str]:
    try:
        _, a = _get(run_id, act_id)
    except KeyError:
        return []
    return list(getattr(a.run, "shots", None) or [])


def private_shot(u: str) -> bool:
    """True when `u` is a screenshot from any act-stage agent (its forms hold the person's details)."""
    from app import shots
    traj = shots.trajectory(u)
    if not traj:
        return False
    for st in ACTS.values():
        for a in st.actions.values():
            if any(shots.trajectory(x) == traj for x in (getattr(a.run, "shots", None) or [])):
                return True
    return False


def latest_shot(run_id: str, act_id: str) -> str | None:
    try:
        _, a = _get(run_id, act_id)
    except KeyError:
        return None
    shots = getattr(a.run, "shots", None) or []
    return shots[-1] if shots else None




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
        elif a.kind == "checkout":
            await _checkout(run_id, st, a)
        else:
            raise RuntimeError(f"unknown action kind {a.kind}")
    except Exception as exc:
        a.status = "error"
        raw = events.scrub(str(exc), name_parts=True)[:300]
        _log.warning("action %s in run %s stopped: %s", a.id, run_id, raw)   # the detail for us, not the page
        line = plain_act_error(raw, a)
        if isinstance(exc, AgentStopped) and "needs an account" not in raw.lower():
            line = stopped_line(raw, a) or line
        log_event(run_id, "act.error", {"id": a.id, "error": line})
    _maybe_close(run_id, st)


def _site(a: "Action") -> str:
    from urllib.parse import urlsplit
    host = urlsplit(str(a.pick.get("url") or "")).hostname or ""
    return host.removeprefix("www.") or "the site"


TECHNICAL = re.compile(r"traceback|exception|\berror\b|https?://|[{}<>]|\b[45]\d\d\b|\bnull\b|\bundefined\b", re.I)


def stopped_line(reason: str, a: "Action") -> str | None:
    """The agent's own reason for stopping, in plain words: "Stopped: size 9 isn't available here (only 5.5 and 6).
    Nothing was bought." None when the reason is empty or reads like a technical error (then the generic line)."""
    r = " ".join(str(events.scrub(reason or "", name_parts=True)).split()).strip().rstrip(".!;:,")
    if not r or len(r) < 4 or TECHNICAL.search(r):
        return None
    if len(r) > 160:
        r = r[:160].rsplit(" ", 1)[0] + "…"
    if r[:1].isupper() and not r[1:2].isupper():
        r = r[:1].lower() + r[1:]
    r = re.sub(r"^(i |the agent )?(stopped|stopping)( because| as)?:?\s*", "", r, flags=re.I) or r
    end = "Nothing was bought." if a.kind == "checkout" else "Nothing was sent."
    return f"Stopped: {r}. {end}"


def plain_act_error(raw: str, a: "Action") -> str:
    """One plain line for a failed action: what happened and that nothing went out. The raw cause stays in the log."""
    low = (raw or "").lower()
    if "stopped before paying" in low:   # the spend cap: kept recognisable ("stopped before paying … limit")
        why = raw.split(":", 1)[1].strip() if ":" in raw else "the total was over your limit"
        return f"Nothing was bought: stopped before paying, because {why}."
    if "contact details" in low:
        return "Your contact details aren't set up yet (in .env.local), so nothing was sent."
    if "delivery details" in low:
        return "Your delivery details aren't set up yet (in .env.local), so nothing was bought."
    if "needs an account" in low:
        return f"{_site(a)} wants an account, so Holo stopped there; nothing was bought."
    if a.kind == "checkout":
        return f"Couldn't finish checking out on {_site(a)}; nothing was bought."
    if a.kind == "calendar":
        return "Couldn't read the calendar; using your saved free times."
    return f"Couldn't finish this step on {_site(a)}; nothing was sent."


async def _slots(st: ActState) -> list[dict]:
    if not st.slots:
        from app import calendar
        rules = st.pack.act.get("slot_rules") or {}
        cal = next((x for x in st.actions.values() if x.kind == "calendar"), None)
        if (cal is not None and cal.status != "done") or (cal is None and calendar.needs_tap()):
            # the person declined, didn't tap, or the read failed: never read their calendar; use their saved times
            from datetime import datetime
            now = datetime.now(calendar.TZ)
            st.slots = (calendar.fallback_slots(os.environ.get("GIST_FALLBACK_SLOTS", ""), rules, now)
                        or calendar.slots_from(rules, [], now))
        else:
            st.slots = await calendar.free_slots(rules)
    return st.slots


async def _calendar(run_id: str, st: ActState, a: Action) -> None:
    from app import calendar
    st.slots = []

    def on_step(text: str, needs_you: bool) -> None:
        if text:
            log_event(run_id, "agent.step", {"source": a.id, "text": text})
        if needs_you:
            log_event(run_id, "calendar.needs_you", {"id": a.id, "message": calendar.NEEDS_YOU})
    try:
        st.slots = await calendar.free_slots(st.pack.act.get("slot_rules") or {}, on_step=on_step)
        slots = st.slots
        log_event(run_id, "calendar.slots", {"slots": slots, "source": calendar.LAST_SOURCE,
                                             "note": calendar.LAST_NOTE})
        a.status = "done"
        log_event(run_id, "act.done", {"id": a.id})
    finally:
        st.calendar_done.set()


async def _calendar_first(run_id: str, st: ActState) -> None:
    """Requests quote real free times: the calendar action runs (and finishes) before any form is filled."""
    cal = next((x for x in st.actions.values() if x.kind == "calendar"), None)
    if cal is None:
        return
    if cal.status == "proposed":
        from app import calendar
        if calendar.needs_tap():
            return   # not tapped: no paid read; requests quote the saved free times (_slots)
        approve(run_id, cal.id)
    if cal.status not in TERMINAL:
        await st.calendar_done.wait()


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


def book_words(st: ActState, a: Action, who: dict, slots: str) -> dict:
    """What a request's task and message are filled with: their answers, the pick, their contact, the free times.
    The message is what a business reads, so nothing unfilled survives in it."""
    ctx = {**_answers(st), **a.pick, **who, "slots": slots}
    ctx["message"] = _tidy(_fill(a.spec.get("message", ""), ctx))
    return ctx


async def _book(run_id: str, st: ActState, a: Action) -> None:
    who = contact()
    if not all(who.values()):
        raise RuntimeError("contact details are not set (GIST_CONTACT_NAME, _EMAIL, _PHONE in .env.local)")
    await _calendar_first(run_id, st)
    slots = await _slots(st)
    ctx = book_words(st, a, who, _slot_words(slots))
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
                                            **ready_card(ev, ctx.get("message", ""))})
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
                if str(data.get("stopped_because") or "").strip():
                    raise AgentStopped(str(data["stopped_because"]))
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


# ---------- checkout: fill the basket and delivery, stop at payment; pay only on the person's Pay tap ----------
CHECKOUT_STOPS = ["pay now", "place order", "buy now", "complete purchase", "confirm order", "confirm and pay",
                  "pay", "submit order", "create account", "save card", "remember card"]
CHECKOUT_RESULT = {"type": "object", "properties": {
    "paid": {"type": "boolean"}, "order": {"type": "string"}, "confirmation": {"type": "string"},
    "stopped_because": {"type": "string"}}, "required": ["paid"]}
CHECKOUT_TASK = """Open this product page: {url}
Choose exactly this option: {variant}. Add one to the basket and go to checkout.
If that option isn't offered or anything else stops you, answer paid false with stopped_because: one plain
sentence on what you saw (e.g. "size 9 isn't offered, only 5.5 and 6").
Check out as a GUEST. If the shop forces you to create an account or sign in, stop and answer paid false with
stopped_because "the shop needs an account".
Delivery: name {delivery_name}, address {delivery_address}, postcode {delivery_postcode}, email {contact_email},
phone {contact_phone}. Choose the cheapest standard delivery. Untick marketing and "save my details" boxes.
{payment}
At the payment step, before the final pay / place-order button, call request_checkout with the item, the option, the
order total shown, the delivery date, the returns policy in a few words, the shop name and the exact button label,
then wait for its answer. Press that button once only if it says approved.
If after paying the bank asks for approval (3-D Secure, "approve in your banking app"), call ask_user with
"Approve the payment in your banking app" and keep checking the page every 5 seconds for up to 2 minutes.
Then report the order number and the confirmation text you see. Type card details only if the approval message
gives them, only into the card fields, and never save a card or create an account."""
WITH_VAULT = ("Payment: fill the card fields ONLY with fill_secret_at from the saved payment item: card number = "
              "password, expiry = email, security code = api_key, name on card = username. Never type card digits. "
              "Fill them, then call request_checkout.")
PAY_NOW_VAULT = "Approved by the person. Press \"{button}\" once, then report the order number and confirmation text."
PAYMENT_NOTE = ("Payment: do NOT click into or fill any card field. Call request_checkout as soon as the payment "
                "step shows; you will get the card details only if the person approves.")
PAY_NOW = ("Approved by the person. Enter the card now: name on card {name}, card number {number}, expiry {expiry}, "
           "security code {cvc}. Then press \"{button}\" once, and report the order number and confirmation text.")
DONT_PAY = "Not approved. Do NOT pay or place the order. Stop now and report that nothing was bought."
BANK_WAIT = ("The person is approving it in their banking app. Keep checking the page every 5 seconds for up to "
             "2 minutes, then report what you see.")


def delivery() -> dict:
    return {"delivery_name": os.environ.get("GIST_DELIVERY_NAME", "").strip(),
            "delivery_address": os.environ.get("GIST_DELIVERY_ADDRESS", "").strip(),
            "delivery_postcode": os.environ.get("GIST_DELIVERY_POSTCODE", "").strip(),
            "contact_email": os.environ.get("GIST_CONTACT_EMAIL", "").strip(),
            "contact_phone": os.environ.get("GIST_CONTACT_PHONE", "").strip()}


def card() -> dict | None:
    """The person's card from .env.local (a single-use virtual card), or None. Only ever sent after the Pay tap."""
    c = {k: os.environ.get(f"GIST_CARD_{k.upper()}", "").strip() for k in ("name", "number", "expiry", "cvc")}
    return c if all(c.values()) else None


def max_spend() -> float:
    try:
        return float(os.environ.get("GIST_MAX_SPEND", "150"))
    except ValueError:
        return 0.0


def money(text: str) -> float | None:
    m = re.search(r"(\d[\d,]*(?:\.\d{1,2})?)", str(text or ""))
    return float(m.group(1).replace(",", "")) if m else None


def purchases_file():
    return events.RUNS / "purchases.jsonl"   # runs/ is git-ignored


def _variant(a: Action, st: ActState) -> str:
    v = a.pick.get("variant") or a.spec.get("variant") or ""
    vals = {k: (", ".join(map(str, x)) if isinstance(x, list) else str(x))
            for k, x in (getattr(st.intent, "values", {}) or {}).items()}
    if isinstance(v, dict):
        return ", ".join(f"{k}: {_fill(str(x), vals)}" for k, x in v.items())
    return _fill(str(v), vals) or "the option that best matches the brief"


async def _checkout(run_id: str, st: ActState, a: Action) -> None:
    who = delivery()
    if not all(who.values()):
        raise RuntimeError("delivery details are not set (GIST_DELIVERY_NAME, _ADDRESS, _POSTCODE and contact "
                           "email/phone in .env.local)")
    vault = os.environ.get("GIST_PAYMENT_VAULT", "").strip()      # an H Company card vault, if set, wins
    own = None if vault else card()                                  # else the card in .env.local, sent after Pay
    can_pay = bool(vault or own)
    cap = max_spend()
    ctx = {**_answers(st), **a.pick, **who, "variant": _variant(a, st),
           "payment": WITH_VAULT if vault else PAYMENT_NOTE}
    task = _fill(a.spec.get("task") or CHECKOUT_TASK, ctx)
    guard = SimpleNamespace(guardrails=CHECKOUT_STOPS)
    if os.environ.get("GIST_FAKE") == "1":
        run = FakeActRun(a.id, task, checkout=True)
    else:
        overrides = {"agent.environments[kind=web].vault_id": vault} if vault else {}
        run = await holo.start(a.id, a.spec.get("agent", "h/web-surfer-pro"), task, CHECKOUT_RESULT,
                               max_seconds=int(a.spec.get("max_seconds", 480)) + int(SEND_WAIT),
                               start_url=a.pick.get("url"), pack=guard, overrides=overrides, send_gate="checkout")
    a.run, a.decision = run, asyncio.Queue()
    if hasattr(run, "ask_wait"):
        run.ask_wait = SEND_WAIT + 30
        run.ask_timeout_reply = DONT_PAY
    log_event(run_id, "agent.started", {"source": a.id, "view_url": getattr(run, "view_url", None)})
    entry = {"run": run_id, "id": a.id, "item": a.pick.get("title", ""), "url": a.pick.get("url", "")}
    approved = False
    async for ev in run.events():
        if ev["kind"] == "step":
            log_event(run_id, "agent.step", {"source": a.id, "text": ev.get("text", "")})
        elif ev["kind"] == "ask" and ev.get("send") and not approved:
            co = ev.get("checkout") or {}
            total = money(co.get("total"))
            info = {"id": a.id, "kind": "checkout", "shot": f"/api/run/{run_id}/act/{a.id}/shot",
                    **{k: str(co.get(k) or "")[:200] for k in ("item", "variant", "total", "delivery_date",
                                                               "returns", "shop")},
                    "button": ev.get("button", ""), "pay": can_pay, "handoff_url": a.pick.get("url", ""),
                    "max_spend": cap}
            if total is None or total > cap:
                await run.reply(DONT_PAY)
                await run.cancel()
                why = (f"the total {co.get('total')} is over your £{cap:g} limit" if total is not None
                       else "the shop did not show a total")
                raise RuntimeError(f"stopped before paying: {why}")
            a.status = "ready"
            log_event(run_id, "act.ready", info)
            if not can_pay:   # no card here: the person pays on the shop's own site
                await run.reply(DONT_PAY)
                await run.cancel()
                a.status = "done"
                log_event(run_id, "act.done", {"id": a.id, "handoff_url": info["handoff_url"]})
                return
            try:
                choice = await asyncio.wait_for(a.decision.get(), SEND_WAIT)
            except asyncio.TimeoutError:
                choice = "timeout"
            if choice != "send":
                await run.reply(DONT_PAY)
                await run.cancel()
                if a.status != "declined":
                    a.status = "declined"
                    log_event(run_id, "act.declined", {"id": a.id})
                return
            approved = True
            run.allow_irreversible = True     # exactly one click on the approved button (the one-shot gate)
            _record_purchase({**entry, "total": co.get("total"), "shop": co.get("shop"),
                              "approved_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "paid": False})
            button = ev.get("button") or "the pay button"
            if own:   # now, and only now: this one card number may be typed, into this one payment
                run.card_digits_ok = re.sub(r"\D", "", own["number"])
                await run.reply(PAY_NOW.format(button=button, **own))
            else:
                await run.reply(PAY_NOW_VAULT.format(button=button))
        elif ev["kind"] == "ask" and approved:
            # after paying, the bank may want its own approval: only the person can give it, on their phone
            log_event(run_id, "act.needs_you", {"id": a.id, "message": "Approve the payment in your banking app"})
            await run.reply(BANK_WAIT)
        elif ev["kind"] == "ask":
            a.asking = True
            log_event(run_id, "agent.ask", {"source": a.id, "question": ev.get("question", ""),
                                            "options": ev.get("options", [])})
        elif ev["kind"] == "answer":
            d = ev.get("data") or {}
            if not approved:
                if str(d.get("stopped_because") or "").strip():
                    raise AgentStopped(str(d["stopped_because"]))
                raise RuntimeError("the agent stopped before the payment step")
            conf, order = str(d.get("confirmation") or "")[:300], str(d.get("order") or "")[:60]
            _record_purchase({**entry, "paid": bool(d.get("paid")), "order": order, "confirmation": conf})
            a.status = "sent"
            log_event(run_id, "act.sent", {"id": a.id, "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                           "order": order, "confirmation": conf, "paid": bool(d.get("paid"))})
            log_event(run_id, "act.done", {"id": a.id})
            return
        elif ev["kind"] == "error":
            raise RuntimeError(ev.get("error", "agent error"))
    if a.status not in ("sent", "declined", "done"):
        raise RuntimeError("the agent stopped before finishing")


def _record_purchase(entry: dict) -> None:
    p = purchases_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(events.scrub_obj(entry, name_parts=True), default=str) + "\n")


class FakeActRun:
    """Fills a pretend form, asks before sending, and 'sends' only if told to. No network."""
    def __init__(self, source_id: str, task: str, checkout: bool = False):
        self.source_id, self.task = source_id, task
        self.view_url = None
        self.shots = ["https://agp.hcompany.ai/api/v1/trajectories/fake-act/shot.png"]
        self.allow_irreversible = False
        self.ask_wait, self.ask_timeout_reply = SEND_WAIT, DONT_SEND
        self.sent = False
        self._replies: asyncio.Queue = asyncio.Queue()
        self.cancelled = False
        self.answer = None
        self.checkout = checkout
        self.total = "£89.99"
        self.bank_check = "{bank}" in task
        self.pay_message = ""

    async def events(self):
        if self.checkout:
            async for ev in self._checkout_events():
                yield ev
            return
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

    async def _checkout_events(self):
        for t in ("Choosing the size", "Adding to basket", "Filling in delivery", "Typed 4111 1111 1111 1111"):
            await asyncio.sleep(0.01)
            yield {"kind": "step", "text": t}
        yield {"kind": "ask", "question": f"Ready to pay {self.total}", "options": ["Pay", "Don't pay"], "send": True,
               "button": "Pay now", "checkout": {"item": "Trainer", "variant": "UK 9", "total": self.total,
                                                 "delivery_date": "Tue 1 Dec", "returns": "30 days free",
                                                 "shop": "Example Sports"}}
        reply = await self._replies.get()
        self.pay_message = reply
        if self.cancelled or not reply.startswith("Approved"):
            return
        self.sent = self.allow_irreversible
        yield {"kind": "step", "text": f"Got the answer: {reply}"}   # like the real agent's echo
        if self.bank_check:
            yield {"kind": "ask", "question": "Approve the payment in your banking app", "options": []}
            await self._replies.get()
        yield {"kind": "step", "text": "Pressing Pay now"}
        yield {"kind": "answer", "data": {"paid": self.sent, "order": "EX-12345", "confirmation": "Thanks for your order"}}

    async def reply(self, text: str) -> None:
        await self._replies.put(text)

    async def cancel(self) -> None:
        self.cancelled = True
        await self._replies.put("cancelled")
