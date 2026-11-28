"""Free time slots from the user's own calendar, behind one interface: `await free_slots(rules)`.

Sources, picked by GIST_CALENDAR (agent | ical | fake), else by what is configured:
- agent: a Holo agent opens the user's calendar (GIST_CALENDAR_AGENT, e.g. one running in their own browser, or a
  cloud browser with a saved profile via GIST_CALENDAR_PROFILE) and reads busy blocks. Read only.
- ical: the calendar's private iCal URL (GIST_ICAL_URL), read server-side. Quiet fallback when the agent fails.
- fake: no busy times (tests, offline).
The iCal URL is a secret like a key: it is never logged or returned.
"""
from __future__ import annotations
import asyncio, os
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/London")
AGENT_WAIT = float(os.environ.get("GIST_CALENDAR_WAIT", "120"))
LAST_SOURCE = ""      # which source answered last: agent | ical | fake | rules-only
READ_ONLY_STOPS = ["create event", "save", "delete", "new event", "edit event", "rsvp", "accept", "decline"]

AGENT_TASK = (
    "Open the calendar in week view. READ ONLY: never create, edit, move, delete or respond to any event, never "
    "press save. Look at the next {days} days starting {start}. List every busy block (timed events and all-day "
    "events) with its start and end in ISO 8601 local time (Europe/London). Ignore event titles; do not report them. "
    "Answer in the JSON shape you were given."
)
AGENT_SCHEMA = {"type": "object", "properties": {"busy": {"type": "array", "items": {
    "type": "object", "properties": {"start": {"type": "string"}, "end": {"type": "string"},
                                     "all_day": {"type": "boolean"}}, "required": ["start", "end"]}}},
    "required": ["busy"]}


def _source() -> str:
    s = os.environ.get("GIST_CALENDAR", "").strip().lower()
    if s:
        return s
    if os.environ.get("GIST_FAKE") == "1":
        return "fake"
    if os.environ.get("GIST_CALENDAR_AGENT"):
        return "agent"
    return "ical" if os.environ.get("GIST_ICAL_URL") else "none"


def _aware(v) -> datetime:
    if isinstance(v, datetime):
        return v.astimezone(TZ) if v.tzinfo else v.replace(tzinfo=TZ)
    return datetime.combine(v, time(0), TZ)  # a date: start of that day


# ---------- busy times ----------
async def busy_from_ical(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    url = os.environ.get("GIST_ICAL_URL", "")
    if not url.startswith("https://"):
        raise RuntimeError("no calendar link configured")
    import httpx, icalendar, recurring_ical_events
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
        r = await c.get(url)
    if r.status_code != 200:
        raise RuntimeError(f"calendar link answered {r.status_code}")
    return parse_ical(r.content, start, end)


def parse_ical(raw: bytes, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    import icalendar, recurring_ical_events
    cal = icalendar.Calendar.from_ical(raw)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        s, e = ev.get("DTSTART").dt, ev.get("DTEND").dt if ev.get("DTEND") else None
        all_day = not isinstance(s, datetime)
        if not all_day and str(ev.get("TRANSP", "")).upper() == "TRANSPARENT":
            continue  # timed events marked "free" don't block; all-day ones always do
        if e is None:
            e = s + (timedelta(days=1) if all_day else timedelta(hours=1))
        out.append((_aware(s), _aware(e)))
    return out


async def busy_from_agent(start: datetime, days: int) -> list[tuple[datetime, datetime]]:
    from app.core import holo
    agent = os.environ.get("GIST_CALENDAR_AGENT", "h/holotab")
    overrides = {}
    prof = os.environ.get("GIST_CALENDAR_PROFILE", "")
    if prof == "default":
        overrides["agent.environments[kind=web].use_default_browser_profile"] = True
    elif prof:
        overrides["agent.environments[kind=web].browser_profile_id"] = prof
    guard = SimpleNamespace(guardrails=READ_ONLY_STOPS)
    task = AGENT_TASK.format(days=days, start=start.strftime("%A %d %B %Y"))
    run = await holo.start("calendar", agent, task, AGENT_SCHEMA, max_seconds=int(AGENT_WAIT),
                           start_url="https://calendar.google.com/calendar/r/week", pack=guard, overrides=overrides)

    async def answer():
        async for ev in run.events():
            if ev["kind"] == "answer":
                return ev["data"]
            if ev["kind"] == "error":
                raise RuntimeError(ev.get("error", "agent error"))
            if ev["kind"] == "ask":  # it shouldn't need anything from the person; keep it moving
                await run.reply("Just read the calendar; don't change anything.")
        raise RuntimeError("no answer")
    try:
        data = await asyncio.wait_for(answer(), AGENT_WAIT + 30)
    finally:
        await run.cancel()
    out = []
    for b in (data or {}).get("busy") or []:
        try:
            s, e = datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append((_aware(s), _aware(e)))
    return out


# ---------- slots ----------
def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def slots_from(rules: dict, busy: list[tuple[datetime, datetime]], now: datetime) -> list[dict]:
    """First free slot of `length_minutes` in each day's window, earliest days first, up to `count`."""
    length = timedelta(minutes=int(rules.get("length_minutes", 45)))
    count, days = int(rules.get("count", 3)), int(rules.get("days_ahead", 10))
    step = timedelta(minutes=15)
    out = []
    for i in range(0, days + 1):
        day: date = (now + timedelta(days=i)).date()
        win = rules.get("weekend" if day.weekday() >= 5 else "weekday")
        if not win:
            continue
        t, stop = datetime.combine(day, _hm(win["from"]), TZ), datetime.combine(day, _hm(win["to"]), TZ)
        while t + length <= stop:
            if t >= now + timedelta(hours=2) and not any(s < t + length and t < e for s, e in busy):
                end = t + length
                out.append({"start": t.isoformat(), "end": end.isoformat(),
                            "label": f"{t:%a} {t.day} {t:%b}, {t:%H:%M}–{end:%H:%M}"})
                break
            t += step
        if len(out) >= count:
            break
    return out


async def free_slots(rules: dict, now: datetime | None = None) -> list[dict]:
    """Next free slots that fit the rules. Tries the configured source, then the iCal link, then the rules alone."""
    global LAST_SOURCE
    now = (now or datetime.now(TZ)).astimezone(TZ)
    days = int(rules.get("days_ahead", 10))
    start, end = now, now + timedelta(days=days + 1)
    order = {"agent": ["agent", "ical"], "ical": ["ical"], "fake": ["fake"]}.get(_source(), [])
    for src in order:
        try:
            if src == "fake":
                busy = []
            elif src == "agent":
                busy = await busy_from_agent(start, days)
            else:
                busy = await busy_from_ical(start, end)
            LAST_SOURCE = src
            return slots_from(rules, busy, now)
        except Exception:
            continue  # quiet fallback; never surface the link or the error text
    LAST_SOURCE = "rules-only"
    return slots_from(rules, [], now)
