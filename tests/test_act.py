"""The act stage on fakes: nothing runs before approval, a form is sent only after Send, secrets never leak."""
import asyncio, json, os, subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

os.environ["GIST_FAKE"] = "1"
from app.core import act, events  # noqa: E402
from app.core.intent import Intent  # noqa: E402
from app.core.packs import load_pack  # noqa: E402
from tests.test_api import client, journey  # noqa: E402,F401

NAME, EMAIL, PHONE = "Zed Sentinelson", "zed.sentinel@example.invalid", "+44 7700 900123"
ICAL = "https://calendar.example.invalid/private-SENTINELICAL123/basic.ics"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def me(monkeypatch):
    monkeypatch.setenv("GIST_CONTACT_NAME", NAME)
    monkeypatch.setenv("GIST_CONTACT_EMAIL", EMAIL)
    monkeypatch.setenv("GIST_CONTACT_PHONE", PHONE)
    monkeypatch.setenv("GIST_ICAL_URL", ICAL)


def _run_with_picks(n=2) -> str:
    run = events.new_run()
    assert act.prepare(run, load_pack("house"), Intent(pack="house"))
    top = [{"title": f"Pick {i}", "price": "£300,000", "area": "Somewhere", "url": f"https://example.invalid/l/{i}"}
           for i in range(1, n + 1)]
    events.log_event(run, "synthesis", {"top": top, "areas": [], "note": ""})
    events.log_event(run, "run.done", {"stats": {}})
    act.propose(run)
    return run


def _wait(client, run, typ, id_=None, n=1000, timeout=60.0):
    """Polls until the event shows up, by the clock (a loaded machine stretches every pass); n is kept for callers."""
    deadline = time.monotonic() + timeout
    while True:
        evs = client.get(f"/api/run/{run}").json()["events"]
        hit = [e for e in evs if e["type"] == typ and (id_ is None or e["data"].get("id") == id_)]
        if hit:
            return hit[-1], evs
        if time.monotonic() > deadline:
            break
        time.sleep(0.02)
    pytest.fail(f"no {typ} for {id_}: {[e['type'] for e in evs]}")


def test_book_sends_only_after_send(client, me):  # noqa: F811
    run = _run_with_picks()
    proposed = _wait(client, run, "act.proposed")[0]["data"]["actions"]
    assert [a["id"] for a in proposed] == ["calendar", "book-1", "book-2"]
    assert not act.bookings()  # nothing runs before approval
    assert client.post(f"/api/run/{run}/act/calendar/approve").status_code == 200
    slots = _wait(client, run, "calendar.slots")[0]["data"]["slots"]
    assert len(slots) == 3 and all(s["label"] for s in slots)
    client.post(f"/api/run/{run}/act/book-1/approve")
    ready, _ = _wait(client, run, "act.ready", "book-1")
    a = act.ACTS[run].actions["book-1"]
    assert a.status == "ready" and a.run.allow_irreversible is False and not act.bookings()
    assert NAME in a.run.task and slots[0]["label"] in a.run.task  # the form gets the real details and slots
    shot = client.get(ready["data"]["shot"])
    assert shot.status_code == 200 and shot.headers["content-type"] == "image/png"
    assert client.post(f"/api/run/{run}/act/book-1/send").json()["status"] == "sending"
    sent, evs = _wait(client, run, "act.sent", "book-1")
    assert a.run.sent is True and a.status == "sent"
    b = [x for x in act.bookings() if x["id"] == "book-1"]
    assert b and b[0]["sent_at"] and b[0]["confirmed"] and not b[0]["cancelled"]
    assert act.ACTS[run].actions["book-2"].status == "proposed"  # each one needs its own approval


def test_decline_at_ready_never_sends(client, me):  # noqa: F811
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/book-1/approve")
    _wait(client, run, "act.ready", "book-1")
    r = act.ACTS[run].actions["book-1"].run
    assert client.post(f"/api/run/{run}/act/book-1/decline").json()["status"] == "declined"
    _wait(client, run, "act.declined", "book-1")
    time.sleep(0.1)
    assert r.sent is False and not act.bookings()
    assert client.post(f"/api/run/{run}/act/book-1/send").json()["status"] == "declined"


def test_send_before_ready_does_nothing_and_unknown_is_404(client, me):  # noqa: F811
    run = _run_with_picks(1)
    assert client.post(f"/api/run/{run}/act/book-1/send").json()["status"] == "proposed"
    assert client.post(f"/api/run/{run}/act/nope/approve").status_code == 404
    assert client.post("/api/run/nope/act/book-1/approve").status_code == 404


def test_book_needs_contact_details(client, monkeypatch):  # noqa: F811
    for k in ("GIST_CONTACT_NAME", "GIST_CONTACT_EMAIL", "GIST_CONTACT_PHONE"):
        monkeypatch.delenv(k, raising=False)
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/book-1/approve")
    err = _wait(client, run, "act.error", "book-1")[0]
    assert "contact details" in err["data"]["error"]


def test_journey_proposes_and_stream_stays_open_past_run_done(client):  # noqa: F811
    s, evs = journey(client, "we are moving", "house")
    run = client.get(f"/api/session/{s['id']}/survey")  # session still there
    runs = [r for r in act.ACTS if any(e["type"] == "act.proposed" for e in events.read_events(r))]
    assert runs
    assert act.has(runs[-1])


def test_secrets_never_leak(client, me):  # noqa: F811
    run = _run_with_picks(1)
    bodies = [client.post(f"/api/run/{run}/act/calendar/approve").text]
    _wait(client, run, "calendar.slots")
    bodies.append(client.post(f"/api/run/{run}/act/book-1/approve").text)
    _wait(client, run, "act.ready", "book-1")
    bodies.append(client.post(f"/api/run/{run}/act/book-1/send").text)
    _wait(client, run, "act.sent", "book-1")
    events.log_event(run, "agent.step", {"source": "x", "text": f"typed {NAME} {EMAIL} {PHONE} from {ICAL}"})
    bodies.append(client.get(f"/api/run/{run}").text)
    bodies.append(client.get("/api/health").text)
    log = (events.RUNS / f"{run}.jsonl").read_text()
    for secret in (NAME, EMAIL, PHONE, ICAL):
        assert secret not in log and not any(secret in b for b in bodies), secret
    shots_dir = ROOT / "docs" / "recorded" / "shots"
    assert not any("fake-act" in p.name for p in shots_dir.glob("*")) if shots_dir.is_dir() else True


def test_pre_send_guard_stops_a_send_click():
    from types import SimpleNamespace
    from app.core.guardrails import is_irreversible
    g = SimpleNamespace(guardrails=act.PRE_SEND_STOPS)
    assert is_irreversible("Send message", g) and is_irreversible("Submit", g)
    assert not is_irreversible("Your name", g) and not is_irreversible("Request a viewing", g) is None


def test_calendar_honours_busy_allday_and_weekly():
    from app import calendar
    tz = calendar.TZ
    now = datetime(2026, 11, 30, 9, 0, tzinfo=tz)  # a Monday
    ics = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:1
DTSTART;TZID=Europe/London:20261130T173000
DTEND;TZID=Europe/London:20261130T190000
RRULE:FREQ=WEEKLY;COUNT=4
SUMMARY:x
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART;VALUE=DATE:20261201
DTEND;VALUE=DATE:20261202
TRANSP:TRANSPARENT
SUMMARY:y
END:VEVENT
BEGIN:VEVENT
UID:3
DTSTART;TZID=Europe/London:20261202T173000
DTEND;TZID=Europe/London:20261202T180000
TRANSP:TRANSPARENT
SUMMARY:free
END:VEVENT
END:VCALENDAR
"""
    busy = calendar.parse_ical(ics, now, now + timedelta(days=12))
    rules = load_pack("house").act["slot_rules"]
    slots = calendar.slots_from(rules, busy, now)
    starts = [s["start"] for s in slots]
    # Mon 30 Nov busy 17:30-19:00 weekly: only 19:00-19:30 is too short for 45 min -> skipped; Tue all-day busy;
    # Wed: the transparent event doesn't block -> 17:30
    assert starts[0].startswith("2026-12-02T17:30") and len(slots) == 3
    assert not any(s.startswith("2026-11-30") or s.startswith("2026-12-01") for s in starts)


def test_calendar_falls_back_quietly(monkeypatch):
    from app import calendar
    monkeypatch.setenv("GIST_CALENDAR", "profile")
    monkeypatch.delenv("GIST_ICAL_URL", raising=False)
    rules = load_pack("house").act["slot_rules"]
    now = datetime(2026, 11, 28, 12, 0, tzinfo=calendar.TZ)

    async def signed_out(*a, **k):
        raise calendar.NotSignedIn("calendar not signed in")
    monkeypatch.setattr(calendar, "busy_from_agent", signed_out)
    monkeypatch.setenv("GIST_FALLBACK_SLOTS", "Tue 1 Dec 18:00; Thu 3 Dec 18:30; Sat 5 Dec 11:00; Sun 6 Dec 10:00")
    slots = asyncio.run(calendar.free_slots(rules, now))
    assert [s["label"] for s in slots] == ["Tue 1 Dec, 18:00–18:45", "Thu 3 Dec, 18:30–19:15", "Sat 5 Dec, 11:00–11:45"]
    assert calendar.LAST_SOURCE == "fallback" and calendar.LAST_NOTE == "calendar not signed in"

    async def boom(*a, **k):
        raise RuntimeError(ICAL)
    monkeypatch.setattr(calendar, "busy_from_agent", boom)
    monkeypatch.delenv("GIST_FALLBACK_SLOTS")
    slots = asyncio.run(calendar.free_slots(rules, now))
    assert len(slots) == 3 and calendar.LAST_SOURCE == "rules-only" and ICAL not in calendar.LAST_NOTE


def test_calendar_agent_reads_with_saved_profile_and_never_writes_it(monkeypatch):
    from app import calendar
    from app.core import holo
    seen = {}

    class Run:
        async def events(self):
            yield {"kind": "answer", "data": {"signed_in": True, "busy": [
                {"start": "2026-12-01T17:00:00", "end": "2026-12-01T20:00:00"}]}}

        async def cancel(self):
            pass

    async def fake_start(source_id, agent, task, schema, **kw):
        seen.update(agent=agent, task=task, **kw)
        return Run()
    monkeypatch.setattr(holo, "start", fake_start)
    monkeypatch.delenv("GIST_CALENDAR_AGENT", raising=False)
    busy = asyncio.run(calendar.busy_from_agent(datetime(2026, 11, 30, tzinfo=calendar.TZ), 10, "profile"))
    assert busy and busy[0][0].hour == 17
    ov = seen["overrides"]
    assert seen["agent"] == "h/web-surfer-pro" and ov["agent.environments[kind=web].use_default_browser_profile"]
    assert ov["agent.environments[kind=web].persist_browser_profile"] is False
    assert "READ ONLY" in seen["task"] and "calendar.google.com" in seen["start_url"]
    assert "create event" in seen["pack"].guardrails and "delete" in seen["pack"].guardrails


def test_held_calls_denied_until_send_then_approved():
    from app.core.holo import HoloRun

    class H:
        def __init__(self):
            self.log = []

        async def approve(self, cid):
            self.log.append(("approve", cid))

        async def deny(self, cid, msg=None):
            self.log.append(("deny", cid))
    r = HoloRun("x", "a", "t", {}, 10, None, None)
    r._handle = H()
    asyncio.run(r._settle_approvals([{"tool_req": {"id": "c1"}}]))
    r.allow_irreversible = True
    asyncio.run(r._settle_approvals([{"tool_req": {"id": "c1"}}, {"tool_req": {"id": "c2"}}]))
    assert r._handle.log == [("deny", "c1"), ("approve", "c2")]


def test_book_task_carries_the_gate(client, me):  # noqa: F811
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/book-1/approve")
    _wait(client, run, "act.ready", "book-1")
    assert "request_send" in act.ACTS[run].actions["book-1"].run.task
    client.post(f"/api/run/{run}/act/book-1/decline")


def test_cancel_script_dry_run_then_go(client, me, tmp_path):  # noqa: F811
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/book-1/approve")
    _wait(client, run, "act.ready", "book-1")
    client.post(f"/api/run/{run}/act/book-1/send")
    _wait(client, run, "act.sent", "book-1")
    env = {**os.environ, "GIST_RUNS_DIR": str(events.RUNS), "GIST_FAKE": "1"}
    dry = subprocess.run([sys.executable, "scripts/cancel_bookings.py"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert "1 request(s) not cancelled" in dry.stdout and "Dry run" in dry.stdout
    go = subprocess.run([sys.executable, "scripts/cancel_bookings.py", "--go"], cwd=ROOT, env=env,
                        capture_output=True, text=True)
    assert go.returncode == 0 and "cancelled:" in go.stdout, go.stdout + go.stderr
    assert all(b["cancelled"] for b in act.bookings())
    again = subprocess.run([sys.executable, "scripts/cancel_bookings.py"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert "Nothing to cancel" in again.stdout


def test_stream_closes_once_every_action_is_finished(client, me):  # noqa: F811
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/calendar/approve")
    _wait(client, run, "act.done", "calendar")
    client.post(f"/api/run/{run}/act/book-1/decline")
    _wait(client, run, "act.closed")
    with client.stream("GET", f"/api/run/{run}/stream") as r:
        text = "".join(r.iter_text())
    types = [json.loads(l[6:])["type"] for l in text.splitlines() if l.startswith("data: ")]
    assert "run.done" in types and types[-1] == "act.closed"


def test_calendar_agent_name_means_profile(monkeypatch):
    from app import calendar
    monkeypatch.setenv("GIST_CALENDAR", "agent")
    assert calendar._source() == "profile"


def test_ordinary_question_is_a_check_in_not_the_send_card(client, me, monkeypatch):  # noqa: F811
    run = _run_with_picks(1)
    spec = act.ACTS[run].actions["book-1"].spec
    monkeypatch.setitem(spec, "task", spec["task"] + " {ask_first}")
    client.post(f"/api/run/{run}/act/book-1/approve")
    q = _wait(client, run, "agent.ask")[0]
    assert q["data"]["source"] == "book-1" and q["data"]["question"] == "Which time suits best?"
    a = act.ACTS[run].actions["book-1"]
    assert a.status == "running"
    assert not any(e["type"] == "act.ready" for e in events.read_events(run))
    client.post(f"/api/run/{run}/reply", json={"source": "book-1", "text": "The first"})
    ready = _wait(client, run, "act.ready", "book-1")[0]
    assert a.run.answer == "The first" and ready["data"]["button"] == "Send" and "fields" in ready["data"]
    client.post(f"/api/run/{run}/act/book-1/decline")


class _SigninRun:
    """A scripted calendar agent: types the email, waits on the phone, then reads the week."""
    def __init__(self, hang=False):
        self.hang, self.replies = hang, []

    async def events(self):
        yield {"kind": "step", "text": "Typing into Email or phone"}
        yield {"kind": "step", "text": "Clicking Try another way"}
        yield {"kind": "step", "text": "Waiting for you to tap Yes on your phone"}
        yield {"kind": "ask", "question": "Please tap Yes on your phone", "options": []}
        if self.hang:
            await asyncio.sleep(60)
        yield {"kind": "answer", "data": {"signed_in": True, "busy": [
            {"start": "2026-12-01T17:00:00Z", "end": "2026-12-01T20:00:00Z"}]}}

    async def reply(self, text):
        self.replies.append(text)

    async def cancel(self):
        pass


def test_calendar_signin_asks_for_the_phone_tap_once(monkeypatch):
    from app import calendar
    from app.core import holo
    seen, run = {}, _SigninRun()

    async def fake_start(source_id, agent, task, schema, **kw):
        seen.update(agent=agent, task=task, **kw)
        return run
    monkeypatch.setattr(holo, "start", fake_start)
    monkeypatch.setenv("GIST_CALENDAR", "signin")
    monkeypatch.setenv("GIST_GOOGLE_EMAIL", "zed.sentinel@example.invalid")
    steps = []
    slots = asyncio.run(calendar.free_slots(load_pack("house").act["slot_rules"],
                                            datetime(2026, 11, 30, 9, 0, tzinfo=calendar.TZ),
                                            on_step=lambda t, n: steps.append((t, n))))
    assert calendar.LAST_SOURCE == "signin" and len(slots) == 3
    assert not any(s["start"].startswith("2026-12-01T17") for s in slots)   # the busy evening is skipped
    assert [n for _, n in steps].count(True) == 1                             # one "tap Yes" prompt
    assert seen["agent"] == "h/web-surfer-pro" and seen["overrides"] == {}     # fresh browser, no saved profile
    assert seen["start_url"].startswith("https://accounts.google.com/") and "calendar.google.com" in seen["start_url"]
    t = seen["task"]
    assert "zed.sentinel@example.invalid" in t and "Never type a password" in t and "Try another way" in t
    assert "READ ONLY" in t and "delete" in seen["pack"].guardrails
    assert run.replies and "tap Yes" in run.replies[0]


def test_calendar_signin_times_out_to_saved_times(monkeypatch):
    from app import calendar
    from app.core import holo

    async def fake_start(*a, **kw):
        return _SigninRun(hang=True)
    monkeypatch.setattr(holo, "start", fake_start)
    monkeypatch.setattr(calendar, "SIGNIN_WAIT", 0.05)
    monkeypatch.setenv("GIST_CALENDAR", "signin")
    monkeypatch.setenv("GIST_GOOGLE_EMAIL", "zed.sentinel@example.invalid")
    monkeypatch.setenv("GIST_FALLBACK_SLOTS", "Tue 1 Dec 18:00; Thu 3 Dec 18:30; Sat 5 Dec 11:00")
    slots = asyncio.run(calendar.free_slots(load_pack("house").act["slot_rules"],
                                            datetime(2026, 11, 28, 12, 0, tzinfo=calendar.TZ)))
    assert calendar.LAST_SOURCE == "fallback" and len(slots) == 3
    assert calendar.LAST_NOTE == "Using your usual free times"


def test_calendar_signin_without_email_falls_back(monkeypatch):
    from app import calendar
    monkeypatch.setenv("GIST_CALENDAR", "signin")
    monkeypatch.delenv("GIST_GOOGLE_EMAIL", raising=False)
    monkeypatch.setenv("GIST_FALLBACK_SLOTS", "Tue 1 Dec 18:00")
    asyncio.run(calendar.free_slots(load_pack("house").act["slot_rules"],
                                    datetime(2026, 11, 28, 12, 0, tzinfo=calendar.TZ)))
    assert calendar.LAST_SOURCE == "fallback" and "saved free times" in calendar.LAST_NOTE


def test_calendar_needs_you_event_and_email_scrubbed(client, me, monkeypatch):  # noqa: F811
    from app.core import holo

    async def fake_start(*a, **kw):
        return _SigninRun()
    monkeypatch.setattr(holo, "start", fake_start)
    monkeypatch.setenv("GIST_CALENDAR", "signin")
    monkeypatch.setenv("GIST_GOOGLE_EMAIL", "zed.sentinel@example.invalid")
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/calendar/approve")
    nu = _wait(client, run, "calendar.needs_you")[0]
    assert nu["data"] == {"id": "calendar", "message": "Tap Yes on your phone to let Holo read your calendar"}
    _wait(client, run, "calendar.slots")
    evs = client.get(f"/api/run/{run}").json()["events"]
    assert sum(e["type"] == "calendar.needs_you" for e in evs) == 1
    assert any(e["type"] == "agent.step" and e["data"]["source"] == "calendar" for e in evs)
    events.log_event(run, "agent.step", {"source": "calendar", "text": "typed zed.sentinel@example.invalid"})
    assert "zed.sentinel@example.invalid" not in (events.RUNS / f"{run}.jsonl").read_text()


# ---------- fixes from the first real request ----------
def test_scrub_hides_name_parts_and_phone_spacings(monkeypatch):
    monkeypatch.setenv("GIST_CONTACT_NAME", "Zed Sentinelson")
    monkeypatch.setenv("GIST_CONTACT_PHONE", "+44 7700 900123")
    for text in ['"First name": "Zed"', "Last name: sentinelson", "SENTINELSON, Zed", "call 07700 900123",
                 "call 07700900123", "tel +447700900123", "(0)7700-900-123"]:
        out = events.scrub(text, name_parts=True)
        assert "Zed" not in out and "entinelson" not in out.lower() and "900123" not in out and "900-123" not in out, out
    assert events.scrub("Zedbra crossing") == "Zedbra crossing"   # whole words only


def test_name_parts_masked_only_in_act_events(monkeypatch):
    monkeypatch.setenv("GIST_CONTACT_NAME", "Zed Sentinelson")
    monkeypatch.setenv("GIST_CONTACT_EMAIL", "zed@example.invalid")
    monkeypatch.setenv("GIST_CONTACT_PHONE", "07700 900123")
    run = events.new_run()
    research = events.log_event(run, "agent.step", {"source": "schools-1", "text": "St Zed's Primary is Outstanding"})
    assert research["data"]["text"] == "St Zed's Primary is Outstanding"           # research keeps place names
    full = events.log_event(run, "agent.step", {"source": "schools-1",
                                                "text": "Zed Sentinelson, zed@example.invalid, 07700900123"})
    assert full["data"]["text"] == "[you], [you], [you]"                            # full details: everywhere
    events.PRIVATE_SOURCES.add("book-9")
    for typ, data in [("agent.step", {"source": "book-9", "text": "Typing Zed into First name"}),
                      ("act.ready", {"id": "book-9", "summary": "From Zed"}),
                      ("agent.answer", {"source": "x", "fields": {"First name": "Zed"}}),
                      ("calendar.slots", {"note": "Zed's calendar"})]:
        assert "Zed" not in json.dumps(events.log_event(run, typ, data)), typ


def test_ready_card_is_tidy_and_masked(client, me, monkeypatch):  # noqa: F811
    ev = {"question": "The form is filled with your details. It will go to the branch.", "button": "Send email",
          "recipient": "Bridgfords Didsbury",
          "fields": {"First name": "Zed", "Last name": "Sentinelson", "Email": EMAIL, "Phone": PHONE,
                     "Your message": "Hello, could we view on Tue 1 Dec?", "Send me similar homes": False,
                     "Mortgage advice": "unticked", "Viewing preference": ""}}
    card = act.ready_card(ev, "fallback message")
    assert card["to"] == "Bridgfords Didsbury" and card["message"].startswith("Hello, could we view")
    assert card["summary"] == "The form is filled with your details."
    assert [d["label"] for d in card["details"]] == ["First name", "Last name", "Email", "Phone"]
    run = events.new_run()
    logged = events.log_event(run, "act.ready", {"id": "book-1", **card})
    text = json.dumps(logged)
    for secret in ("Zed", "Sentinelson", EMAIL, PHONE):
        assert secret not in text
    assert all(d["value"] == "[you]" for d in logged["data"]["details"])
    assert act.ready_card({"fields": {}}, "our words")["message"] == "our words"


def test_book_waits_for_the_calendar_first(client, me):  # noqa: F811
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/book-1/approve")            # the calendar was never approved
    _wait(client, run, "act.ready", "book-1")
    types = [(e["type"], e["data"].get("id")) for e in events.read_events(run)]
    assert types.index(("act.approved", "calendar")) < types.index(("act.ready", "book-1"))
    slots = next(e for e in events.read_events(run) if e["type"] == "calendar.slots")["data"]["slots"]
    assert types.index(("calendar.slots", None)) < types.index(("act.ready", "book-1"))
    assert slots[0]["label"] in act.ACTS[run].actions["book-1"].run.task      # the message quotes real slots
    client.post(f"/api/run/{run}/act/book-1/decline")


def test_declined_calendar_is_never_read(client, me, monkeypatch):  # noqa: F811
    from app import calendar

    async def must_not_run(*a, **k):
        raise AssertionError("the calendar was read after the person declined it")
    monkeypatch.setattr(calendar, "free_slots", must_not_run)
    monkeypatch.setenv("GIST_FALLBACK_SLOTS", "Tue 1 Dec 18:00; Thu 3 Dec 18:30")
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/calendar/decline")
    client.post(f"/api/run/{run}/act/book-1/approve")
    _wait(client, run, "act.ready", "book-1")
    assert "Tue 1 Dec, 18:00" in act.ACTS[run].actions["book-1"].run.task
    client.post(f"/api/run/{run}/act/book-1/decline")


def test_approve_all_is_refused(client, me):  # noqa: F811
    run = _run_with_picks(2)
    assert client.post(f"/api/run/{run}/act/approve_all").status_code == 410
    assert all(x.status == "proposed" for x in act.ACTS[run].actions.values() if x.kind == "book")
    assert not act.bookings()


def test_calendar_starts_by_itself_but_requests_wait(client, me):  # noqa: F811
    def setup():   # inside the server's loop, as after a real run
        run = events.new_run()
        assert act.prepare(run, load_pack("house"), Intent(pack="house"))
        events.log_event(run, "synthesis", {"top": [{"title": "Pick 1", "url": "https://example.invalid/1"}],
                                            "areas": [], "note": ""})
        events.log_event(run, "run.done", {"stats": {}})
        act.propose(run)
        return run
    run = client.portal.call(setup)
    slots = _wait(client, run, "calendar.slots")[0]["data"]["slots"]
    assert slots
    approved = [e["data"] for e in events.read_events(run) if e["type"] == "act.approved"]
    assert approved == [{"id": "calendar", "auto": True}]
    time.sleep(0.2)
    b = act.ACTS[run].actions["book-1"]
    assert b.status == "proposed" and b.run is None and not act.bookings()   # never without its own approve
    import pytest as _p
    with _p.raises(ValueError):
        act.approve(run, "book-1", auto=True)

def test_act_shot_only_passes_real_images(client, me, monkeypatch):  # noqa: F811
    from app import shots
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/book-1/approve")
    _wait(client, run, "act.ready", "book-1")
    a = act.ACTS[run].actions["book-1"]
    old, new = "https://agp.hcompany.ai/api/v1/trajectories/t/old.png", "https://agp.hcompany.ai/api/v1/trajectories/t/new.png"
    a.run.shots = [old, new]
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1200, 800), (250, 250, 250)).save(buf, "PNG")
    png = buf.getvalue()
    bodies = {new: (b'{"url": "https://s3.example/x"}', "application/json"), old: (png, "image/png")}

    async def fetch(u):
        return bodies.get(u)
    monkeypatch.setattr(shots, "_fetch", fetch)
    monkeypatch.setenv("GIST_FAKE", "0")
    r = client.get(f"/api/run/{run}/act/book-1/shot")      # privacy on by default: blurred and small
    assert r.headers["content-type"] == "image/jpeg" and r.headers["x-gist-shot"] == "blurred"
    assert Image.open(io.BytesIO(r.content)).width == 480
    monkeypatch.setenv("GIST_PRIVACY", "0")
    r = client.get(f"/api/run/{run}/act/book-1/shot", params={"blur": 0})
    assert r.content == png and r.headers["content-type"] == "image/png" and r.headers["x-gist-shot"] == "real"
    monkeypatch.setenv("GIST_PRIVACY", "1")
    r = client.get(f"/api/run/{run}/act/book-1/shot", params={"blur": 0})   # can't be turned off per request
    assert r.headers["x-gist-shot"] == "blurred"
    # the general screenshot route refuses this act agent's screens
    r = client.get("/api/shot", params={"u": new})
    assert r.headers["x-gist-shot"] == "private" and r.content == shots.PLACEHOLDER
    bodies[old] = (b"<html>error</html>", "image/png")             # mislabelled: still not an image
    r = client.get(f"/api/run/{run}/act/book-1/shot")
    assert r.content == shots.PLACEHOLDER and r.headers["x-gist-shot"] == "screenshot was not an image"
    monkeypatch.setenv("GIST_FAKE", "1")
    client.post(f"/api/run/{run}/act/book-1/decline")


def test_real_journey_reads_the_calendar_without_asking(client):  # noqa: F811
    s, evs = journey(client, "we are moving", "house")
    run = evs[0]["run"]
    slots = _wait(client, run, "calendar.slots")[0]["data"]
    assert slots["slots"]
    assert {"id": "calendar", "auto": True} in [e["data"] for e in events.read_events(run) if e["type"] == "act.approved"]


def _propose_in_loop(client, n=1):
    def setup():   # inside the server's loop, as after a real run
        run = events.new_run()
        assert act.prepare(run, load_pack("house"), Intent(pack="house"))
        top = [{"title": f"Pick {i}", "url": f"https://example.invalid/{i}"} for i in range(1, n + 1)]
        events.log_event(run, "synthesis", {"top": top, "areas": [], "note": ""})
        events.log_event(run, "run.done", {"stats": {}})
        act.propose(run)
        return run
    return client.portal.call(setup)


def _count_workstation_reads(monkeypatch):
    from app import calendar
    calls = []

    async def fake_read(start, days, on_step=None):   # stands in for the paid agent: no H Company call
        calls.append(days)
        return []
    monkeypatch.setattr(calendar, "busy_from_workstation", fake_read)
    return calls


def test_workstation_calendar_waits_for_the_tap(client, me, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_CALENDAR", "workstation")
    calls = _count_workstation_reads(monkeypatch)
    run = _propose_in_loop(client)
    proposed = _wait(client, run, "act.proposed")[0]["data"]["actions"]
    assert next(a for a in proposed if a["kind"] == "calendar").get("tap") is True   # the page shows a button
    time.sleep(0.3)
    assert calls == [] and act.ACTS[run].actions["calendar"].status == "proposed"
    assert not [e for e in events.read_events(run) if e["type"] == "act.approved"]
    with pytest.raises(ValueError):
        act.approve(run, "calendar", auto=True)
    assert client.post(f"/api/run/{run}/act/calendar/approve").status_code == 200   # the person's tap
    _wait(client, run, "calendar.slots")
    assert calls == [10] and calendar_source() == "workstation"


def calendar_source():
    from app import calendar
    return calendar.LAST_SOURCE


def test_workstation_request_without_the_tap_uses_saved_times(client, me, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_CALENDAR", "workstation")
    monkeypatch.setenv("GIST_FALLBACK_SLOTS", "Tue 1 Dec 18:00; Thu 3 Dec 18:30")
    calls = _count_workstation_reads(monkeypatch)
    run = _run_with_picks(1)
    client.post(f"/api/run/{run}/act/book-1/approve")          # approving a request is not a calendar tap
    _wait(client, run, "act.ready", "book-1")
    assert calls == [] and act.ACTS[run].actions["calendar"].status == "proposed"
    assert "Tue 1 Dec, 18:00" in act.ACTS[run].actions["book-1"].run.task
    client.post(f"/api/run/{run}/act/book-1/decline")


def test_ical_calendar_still_starts_by_itself(client, me, monkeypatch):  # noqa: F811
    from app import calendar
    monkeypatch.setenv("GIST_CALENDAR", "ical")

    async def fake_ical(start, end):
        return []
    monkeypatch.setattr(calendar, "busy_from_ical", fake_ical)
    run = _propose_in_loop(client)
    assert "tap" not in next(a for a in _wait(client, run, "act.proposed")[0]["data"]["actions"]
                             if a["kind"] == "calendar")
    _wait(client, run, "calendar.slots")
    assert {"id": "calendar", "auto": True} in [e["data"] for e in events.read_events(run)
                                                if e["type"] == "act.approved"]
    assert calendar.LAST_SOURCE == "ical"


def test_unknown_calendar_source_falls_back_safely(monkeypatch):
    from app import calendar

    async def no_agent(*a, **k):
        raise AssertionError("an unknown source must never start an agent")
    monkeypatch.setattr(calendar, "busy_from_agent", no_agent)
    monkeypatch.setattr(calendar, "busy_from_workstation", no_agent)
    monkeypatch.setenv("GIST_CALENDAR", "workstaton")      # a typo
    monkeypatch.setenv("GIST_FALLBACK_SLOTS", "Tue 1 Dec 18:00; Thu 3 Dec 18:30")
    monkeypatch.delenv("GIST_ICAL_URL", raising=False)
    assert calendar._source() == "fallback" and not calendar.needs_tap()
    now = datetime(2026, 11, 28, 9, 0, tzinfo=calendar.TZ)
    slots = asyncio.run(calendar.free_slots({"length_minutes": 45, "count": 3}, now))
    assert calendar.LAST_SOURCE == "fallback" and slots[0]["label"].startswith("Tue 1 Dec")
    monkeypatch.delenv("GIST_FALLBACK_SLOTS")
    asyncio.run(calendar.free_slots({"length_minutes": 45, "count": 3, "weekday": {"from": "18:00", "to": "20:00"}},
                                    now))
    assert calendar.LAST_SOURCE == "rules-only"
