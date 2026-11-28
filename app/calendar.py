"""Free time slots from the user's own calendar, behind one interface: `await free_slots(rules)`.

Sources, picked by GIST_CALENDAR (signin | profile | holotab | fallback | ical | fake; default signin, fake under
GIST_FAKE):
- signin: a Holo agent in a fresh cloud browser signs in with the user's email (GIST_GOOGLE_EMAIL), never a password,
  choosing the "tap Yes on your phone" prompt; the person taps Yes (calendar.needs_you), then it reads. Read only.
- profile: a Holo agent in a cloud browser that loads the account's default browser profile, already signed in to
  the calendar (one-off login: scripts/holo_login.sh). Read only.
- holotab: the same agent task, run by Holo inside the user's own browser (HoloTab extension).
- workstation: the same task on an H Company workstation whose Chrome keeps the sign-in (app/workstation.py).
- fallback: fixed slots from GIST_FALLBACK_SLOTS ("Tue 1 Dec 18:00; Thu 3 Dec 18:30"; the date wins over the weekday). Used whenever an agent fails,
  times out or finds the calendar signed out. Then the iCal link (GIST_ICAL_URL) if set, then the rules alone.
- fake: no busy times (tests, offline).
Calendar links and the user's events are private: never logged or returned; only slot times leave this module.
"""
from __future__ import annotations
import asyncio, os, re
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/London")
AGENT_WAIT = float(os.environ.get("GIST_CALENDAR_WAIT", "120"))
SIGNIN_WAIT = float(os.environ.get("GIST_SIGNIN_WAIT", "150"))
SIGNIN_URL = ("https://accounts.google.com/ServiceLogin?service=cl&continue="
              "https%3A%2F%2Fcalendar.google.com%2Fcalendar%2Fr%2Fweek")
NEEDS_YOU = "Tap Yes on your phone to let Holo read your calendar"
PHONE_HINT = re.compile(r"phone|tap yes|2-step|verify it|check your", re.I)
LAST_SOURCE = ""      # which source answered last: profile | holotab | fallback | ical | fake | rules-only
LAST_NOTE = ""        # why an earlier source was skipped, in plain words (e.g. "calendar not signed in")
NO_CALENDAR = "No calendar connected, so these are suggested times"
READ_ONLY_STOPS = ["create event", "save", "delete", "new event", "edit event", "rsvp", "accept", "decline"]

AGENT_TASK = (
    "Open the calendar in week view. READ ONLY: never create, edit, move, delete or respond to any event, never "
    "press save. Look at the next {days} days starting {start}. List every busy block (timed events and all-day "
    "events) with its start and end in ISO 8601 local time (Europe/London). Ignore event titles; do not report them. "
    "If you see a sign-in page instead of the calendar, do not sign in: answer signed_in false with no busy blocks. "
    "Answer in the JSON shape you were given."
)
AGENT_SCHEMA = {"type": "object", "properties": {"busy": {"type": "array", "items": {
    "type": "object", "properties": {"start": {"type": "string"}, "end": {"type": "string"},
                                     "all_day": {"type": "boolean"}}, "required": ["start", "end"]}},
    "signed_in": {"type": "boolean"}}, "required": ["busy", "signed_in"]}


SIGNIN_TASK = (
    "You are on Google's sign-in page for the person's own calendar. Sign in WITHOUT a password: if an account "
    "chooser shows {email}, pick it; otherwise type the email {email} and press Next. Never type a password or a "
    "code, never create an account. If asked for a passkey or a password, choose \"Try another way\", then "
    "\"Tap Yes on your phone or tablet\". Then wait: check the page every 5 seconds until the calendar week view "
    "shows (the person taps Yes on their phone), for up to {wait} seconds. If it never shows, answer signed_in "
    "false. Once the calendar shows: "
)


class NotSignedIn(RuntimeError):
    pass


SOURCES = {"signin", "profile", "holotab", "workstation", "fallback", "ical", "fake"}
# sources that start a paid agent: these read only after the person taps "Check my calendar"
TAP_SOURCES = {"workstation"}
_warned: set[str] = set()


def _source() -> str:
    s = os.environ.get("GIST_CALENDAR", "").strip().lower()
    if s == "agent":  # same thing: an agent with the saved browser profile
        return "profile"
    if s in SOURCES:
        return s
    if s:   # a typo or an old name: never guess an agent; use the saved free times (then iCal, then the rules)
        if s not in _warned:
            _warned.add(s)
            import logging
            logging.getLogger("gist.calendar").warning(
                "GIST_CALENDAR=%r is not one of %s; using the saved free times", s[:40], sorted(SOURCES))
        return "fallback"
    return "fake" if os.environ.get("GIST_FAKE") == "1" else "signin"


def needs_tap() -> bool:
    """True when reading the calendar starts a paid agent that must wait for the person's own tap."""
    return _source() in TAP_SOURCES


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


async def busy_from_agent(start: datetime, days: int, mode: str = "profile", on_step=None) -> list[tuple[datetime, datetime]]:
    """Busy blocks read by an agent. `on_step(text, needs_you)` hears its progress; needs_you is True once, when it
    waits on the person's phone."""
    from app.core import holo
    W = "agent.environments[kind=web]"
    start_url, prefix, wait = "https://calendar.google.com/calendar/r/week", "", AGENT_WAIT
    if mode == "holotab":
        agent, overrides = os.environ.get("GIST_CALENDAR_AGENT", "h/holotab"), {}
    elif mode == "signin":   # a fresh browser: no saved profile
        email = os.environ.get("GIST_GOOGLE_EMAIL", "").strip()
        if not email:
            raise RuntimeError("no sign-in email set")
        agent, overrides, start_url, wait = "h/web-surfer-pro", {}, SIGNIN_URL, SIGNIN_WAIT
        prefix = SIGNIN_TASK.format(email=email, wait=int(wait))
    else:
        agent = os.environ.get("GIST_CALENDAR_AGENT", "h/web-surfer-pro")
        prof = os.environ.get("GIST_CALENDAR_PROFILE", "default")
        overrides = ({f"{W}.use_default_browser_profile": True} if prof == "default"
                     else {f"{W}.browser_profile_id": prof})
        overrides[f"{W}.persist_browser_profile"] = False   # read only: never write the profile back
    guard = SimpleNamespace(guardrails=READ_ONLY_STOPS)
    task = prefix + AGENT_TASK.format(days=days, start=start.strftime("%A %d %B %Y"))
    run = await holo.start("calendar", agent, task, AGENT_SCHEMA, max_seconds=int(wait),
                           start_url=start_url, pack=guard, overrides=overrides)
    told = False

    def tell(text: str, phone: bool = False):
        nonlocal told
        needs = (phone or bool(PHONE_HINT.search(text or ""))) and mode == "signin" and not told
        told = told or needs
        if on_step:
            try:
                on_step(text, needs)
            except Exception:
                pass

    async def answer():
        async for ev in run.events():
            if ev["kind"] == "answer":
                return ev["data"]
            if ev["kind"] == "error":
                raise RuntimeError(ev.get("error", "agent error"))
            if ev["kind"] == "step":
                tell(ev.get("text", ""))
            if ev["kind"] == "ask":  # nothing to answer: the person acts on their phone; keep it checking
                tell(ev.get("question", ""), phone=True)
                await run.reply("The person will tap Yes on their phone. Keep checking the page every 5 seconds "
                                "until the calendar shows; don't change anything.")
        raise RuntimeError("no answer")
    try:
        data = await asyncio.wait_for(answer(), wait + min(30.0, wait))
    finally:
        await run.cancel()
    if (data or {}).get("signed_in") is False:
        raise NotSignedIn("calendar not signed in")
    out = []
    for b in (data or {}).get("busy") or []:
        try:
            s, e = (datetime.fromisoformat(str(b[k]).replace("Z", "+00:00")) for k in ("start", "end"))  # 3.10 has no "Z"
        except (KeyError, TypeError, ValueError):
            continue
        out.append((_aware(s), _aware(e)))
    return out


async def busy_from_workstation(start: datetime, days: int, on_step=None) -> list[tuple[datetime, datetime]]:
    """Busy blocks read on the kept workstation session. Raises NotSignedIn, workstation.Busy or TimeoutError."""
    from app import workstation
    from app.core.guardrails import is_irreversible
    from app.core.holo import _action_text, _step_text
    guard = SimpleNamespace(guardrails=READ_ONLY_STOPS)
    task = (f"Open {workstation.CALENDAR_URL} in Chrome (you should already be signed in). "
            + AGENT_TASK.format(days=days, start=start.strftime("%A %d %B %Y")))

    def on_event(e: dict):
        d = e.get("data") or {}
        if e.get("type") == "AgentEvent" and d.get("kind") == "policy_event":
            act = _action_text(d)
            if act and is_irreversible(act, guard):
                return False     # read only: an editing click ends the read
            txt = _step_text("policy_event", d)
            if txt and on_step:
                try:
                    on_step(txt, False)
                except Exception:
                    pass
        return True
    raw = await workstation.read(task, AGENT_SCHEMA, on_event, SIGNIN_WAIT)
    if raw is None:
        raise RuntimeError("no answer")
    from app.core.holo import parse_answer
    data = raw if isinstance(raw, dict) else parse_answer(raw)
    if data.get("signed_in") is False:
        raise NotSignedIn("calendar not signed in")
    out = []
    for b in data.get("busy") or []:
        try:
            s_, e_ = (datetime.fromisoformat(str(b[k]).replace("Z", "+00:00")) for k in ("start", "end"))
        except (KeyError, TypeError, ValueError):
            continue
        out.append((_aware(s_), _aware(e_)))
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


_DAY = re.compile(r"(?:[A-Za-z]{3,9}\s+)?(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{1,2}):(\d{2})")
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                       "dec"], 1)}


def fallback_slots(text: str, rules: dict, now: datetime) -> list[dict]:
    """Parse "Tue 2 Dec 18:00; Thu 4 Dec 18:30" into slots of the rules' length, in the next year if already past."""
    length = timedelta(minutes=int(rules.get("length_minutes", 45)))
    out = []
    for part in re.split(r"[;\n]", text or ""):
        m = _DAY.search(part.strip())
        if not m or m.group(2)[:3].lower() not in _MONTHS:
            continue
        d, mon, h, mi = int(m.group(1)), _MONTHS[m.group(2)[:3].lower()], int(m.group(3)), int(m.group(4))
        try:
            t = datetime(now.year, mon, d, h, mi, tzinfo=TZ)
            if t < now - timedelta(days=1):
                t = t.replace(year=now.year + 1)
        except ValueError:
            continue
        end = t + length
        out.append({"start": t.isoformat(), "end": end.isoformat(),
                    "label": f"{t:%a} {t.day} {t:%b}, {t:%H:%M}–{end:%H:%M}"})
    return out[: int(rules.get("count", 3))]


async def free_slots(rules: dict, now: datetime | None = None, on_step=None) -> list[dict]:
    """Next free slots that fit the rules: the calendar agent, else the fallback slots, else iCal, else the rules."""
    global LAST_SOURCE, LAST_NOTE
    now = (now or datetime.now(TZ)).astimezone(TZ)
    days = int(rules.get("days_ahead", 10))
    LAST_NOTE = ""
    src = _source()
    if src == "fake":
        LAST_SOURCE = "fake"
        LAST_NOTE = NO_CALENDAR       # no calendar was read: say so rather than look like one was
        return slots_from(rules, [], now)
    if src == "workstation":
        from app import workstation
        try:
            busy = await busy_from_workstation(now, days, on_step)
            LAST_SOURCE = src
            return slots_from(rules, busy, now)
        except NotSignedIn:
            LAST_NOTE = "The calendar computer is signed out; using your saved free times"
        except workstation.Busy:
            LAST_NOTE = "The calendar computer is busy; using your saved free times"
        except asyncio.TimeoutError:
            LAST_NOTE = "Reading the calendar timed out; using your saved free times"
        except Exception:
            LAST_NOTE = "couldn't read the calendar; using your saved free times"
    if src in ("signin", "profile", "holotab"):
        try:
            busy = await busy_from_agent(now, days, src, on_step)
            LAST_SOURCE = src
            return slots_from(rules, busy, now)
        except NotSignedIn:
            LAST_NOTE = ("Calendar sign-in didn't finish; using your saved free times" if src == "signin"
                         else "calendar not signed in")
        except asyncio.TimeoutError:
            LAST_NOTE = ("Using your usual free times" if src == "signin"
                         else "couldn't read the calendar in time")
        except Exception:
            LAST_NOTE = "couldn't read the calendar; using your saved free times"  # never surface the error text
    fixed = fallback_slots(os.environ.get("GIST_FALLBACK_SLOTS", ""), rules, now)
    if fixed and src != "ical":
        LAST_SOURCE = "fallback"
        return fixed
    if os.environ.get("GIST_ICAL_URL"):
        try:
            busy = await busy_from_ical(now, now + timedelta(days=days + 1))
            LAST_SOURCE = "ical"
            return slots_from(rules, busy, now)
        except Exception:
            pass
    if fixed:
        LAST_SOURCE = "fallback"
        return fixed
    LAST_SOURCE = "rules-only"
    LAST_NOTE = LAST_NOTE or NO_CALENDAR
    return slots_from(rules, [], now)
