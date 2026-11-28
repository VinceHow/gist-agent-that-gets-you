"""The calendar on a kept workstation session, on fakes: follow-up reads, nonce-matched answers, 409, read-only stop."""
import asyncio, json, os
from datetime import datetime

import pytest

os.environ["GIST_FAKE"] = "1"
from app import calendar, workstation  # noqa: E402
from app.core import events  # noqa: E402
from app.core.packs import load_pack  # noqa: E402

RULES = load_pack("house").act["slot_rules"]
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=calendar.TZ)


class FakeHandle:
    def __init__(self, world, sid):
        self.world, self.id = world, sid

    async def send_message(self, message):
        if self.id in self.world.dead:
            raise RuntimeError("session finished")
        self.world.log[self.id].append(("user", message))

    async def stream(self, from_index=0, until="settled", timeout_seconds=None):
        msgs = list(self.world.log[self.id])
        for i, (who, m) in enumerate(msgs):
            yield {"type": "UserMessageEvent", "data": {"message": m}}
            for ev in self.world.reply(m):
                yield ev

    async def cancel(self):
        self.world.cancelled.append(self.id)


class FakeWorld:
    """Pretend H Company: sessions on one disk; answers each read with busy blocks."""
    def __init__(self):
        self.log, self.dead, self.cancelled, self.started = {}, set(), [], []
        self.busy_409 = False
        self.answer = {"signed_in": True, "busy": [{"start": "2026-12-01T17:00:00", "end": "2026-12-01T20:00:00"}]}
        self.click = None

    def reply(self, message):
        evs = [{"type": "AgentEvent", "data": {"kind": "policy_event", "content": "Reading the week",
                                               "tool_reqs": ([{"tool_name": "click_web", "args": {"element": self.click}}]
                                                             if self.click else [])}}]
        evs.append({"type": "AgentEvent", "data": {"kind": "answer_event", "answer": dict(self.answer)}})
        return evs

    async def start_session(self, agent=None, messages="", idle_timeout_s=None, timezone=None):
        if self.busy_409:
            raise RuntimeError("409 Volume vol-1 is attached to session s-old")
        sid = f"s{len(self.started) + 1}"
        self.started.append({"agent": agent, "idle": idle_timeout_s, "tz": timezone})
        self.log[sid] = [("user", messages)]
        return FakeHandle(self, sid)

    def session(self, sid):
        self.log.setdefault(sid, [])
        return FakeHandle(self, sid)


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = FakeWorld()
    monkeypatch.setattr(events, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(workstation, "client", lambda: w)
    monkeypatch.setenv("GIST_CALENDAR", "workstation")
    monkeypatch.setenv("GIST_FALLBACK_SLOTS", "Tue 1 Dec 18:00; Thu 3 Dec 18:30; Sat 5 Dec 11:00")
    return w


def test_first_read_starts_a_kept_session(world):
    slots = asyncio.run(calendar.free_slots(RULES, NOW))
    assert calendar.LAST_SOURCE == "workstation" and len(slots) == 3
    assert not any(s["start"].startswith("2026-12-01T17") for s in slots)
    a = world.started[0]
    assert a["idle"] == workstation.IDLE_S and a["agent"]["environments"][0]["kind"] == "workstation"
    assert a["agent"]["environments"][0]["storage"] == {"use_default_volume": True}
    assert json.loads(workstation.session_file().read_text())["id"] == "s1"


def test_next_read_is_a_follow_up_message(world):
    asyncio.run(calendar.free_slots(RULES, NOW))
    world.answer = {"signed_in": True, "busy": []}
    asyncio.run(calendar.free_slots(RULES, NOW))
    assert len(world.started) == 1 and len(world.log["s1"]) == 2       # one session, two messages
    assert "READ ONLY" in world.log["s1"][1][1]


def test_a_finished_session_is_replaced(world):
    asyncio.run(calendar.free_slots(RULES, NOW))
    world.dead.add("s1")
    asyncio.run(calendar.free_slots(RULES, NOW))
    assert [s for s in world.log] == ["s1", "s2"] and workstation.saved_session() == "s2"


def test_busy_disk_falls_back_to_saved_times(world):
    world.busy_409 = True
    slots = asyncio.run(calendar.free_slots(RULES, NOW))
    assert calendar.LAST_SOURCE == "fallback" and slots[0]["label"].startswith("Tue 1 Dec")
    assert calendar.LAST_NOTE == "The calendar computer is busy; using your saved free times"


def test_an_editing_click_stops_the_session(world):
    asyncio.run(calendar.free_slots(RULES, NOW))
    world.click = "Delete event"
    asyncio.run(calendar.free_slots(RULES, NOW))
    assert "s1" in world.cancelled and workstation.saved_session() is None
    assert calendar.LAST_SOURCE == "fallback"


def test_signed_out_says_so(world):
    world.answer = {"signed_in": False, "busy": []}
    asyncio.run(calendar.free_slots(RULES, NOW))
    assert calendar.LAST_SOURCE == "fallback" and "signed out" in calendar.LAST_NOTE


def test_ping_keeps_it_warm(world):
    world.answer = {"signed_in": True, "busy": []}
    assert asyncio.run(workstation.ping(calendar.AGENT_SCHEMA)) is True
    assert asyncio.run(workstation.ping(calendar.AGENT_SCHEMA)) is True
    assert len(world.started) == 1
