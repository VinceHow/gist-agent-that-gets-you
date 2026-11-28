"""The stage path on fakes: recorded scout and research replayed fast, then the act stage live on the recorded picks."""
import json, os, time
from pathlib import Path

import pytest

os.environ["GIST_FAKE"] = "1"
from app import sessions  # noqa: E402
from app.core import act  # noqa: E402
from tests.test_api import _value, client  # noqa: E402,F401
from tests.test_act import _wait, me  # noqa: E402,F401

REAL = Path(__file__).resolve().parents[1] / "docs" / "recorded"


def _write(path: Path, evs: list[tuple[float, str, dict]]):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps({"t": t, "run": "old", "type": typ, "data": d}) for t, typ, d in evs) + "\n")


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    rec = tmp_path / "recorded"
    top = [{"title": f"Pick {i}", "price": "£1", "area": "A", "url": f"https://example.invalid/{i}"} for i in (1, 2, 3)]
    _write(rec / "scout" / "s1.jsonl", [
        (0, "agent.started", {"source": "scout-areas"}),
        (5, "scout.done", {"facts": [{"fact": "recorded fact", "source": "x", "url": "https://x.invalid"}],
                           "candidates": ["Somewhere"], "ranges": {}})])
    _write(rec / "r1.jsonl", [
        (100, "run.started", {"plan": [{"source": "scout-areas", "stage": "area"}]}),
        (101, "agent.step", {"source": "scout-areas", "text": "recorded step"}),
        (160, "synthesis", {"top": top, "areas": [], "note": ""}),
        (161, "run.done", {"stats": {"agents": 1}}),
        (162, "act.proposed", {"actions": [{"id": "book-1", "kind": "book", "title": "old"}]}),
        (163, "agent.step", {"source": "book-1", "text": "an old booking step"}),
        (164, "act.sent", {"id": "book-1"})])
    monkeypatch.setattr(sessions, "RECORDED", rec)
    return rec


def _go_replay(client, goal="moving north", speed=1000):
    s = client.post("/api/session", json={"goal": goal, "pack": "house", "mode": "replay", "speed": speed}).json()
    for _ in range(100):
        sv = client.get(f"/api/session/{s['id']}/survey").json()
        if sv["status"] == "ready":
            break
        time.sleep(0.02)
    assert sv["status"] == "ready"
    answers = [{"invitation_id": q["id"], "dimension": q["dimension"], "value": _value(q)}
               for q in sv["survey"]["questions"]]
    client.post(f"/api/session/{s['id']}/answers", json={"answers": answers})
    r = client.post(f"/api/session/{s['id']}/go", json={"mode": "replay", "speed": speed}).json()
    assert r["mode"] == "replay"
    return s, sv, r["run"]


def test_replayed_research_then_live_actions(client, recorded, me):  # noqa: F811
    s, sv, run = _go_replay(client)
    scout = client.get(f"/api/run/{s['scout_run']}").json()["events"]
    assert any(e["type"] == "scout.done" and e["data"]["facts"][0]["fact"] == "recorded fact" for e in scout)
    proposed, evs = _wait(client, run, "act.proposed")
    types = [e["type"] for e in evs]
    started = evs[0]
    assert started["type"] == "run.started" and started["data"]["recorded"] is True and started["data"]["speed"] == 1000
    assert types.count("act.proposed") == 1 and "act.sent" not in types  # the recording's own act stage is dropped
    assert not any(e["data"].get("source") == "book-1" for e in evs if e["type"].startswith("agent."))
    ids = [a["id"] for a in proposed["data"]["actions"]]
    assert ids == ["calendar", "book-1", "book-2", "book-3"]
    # the act stage is live: approve the calendar, then one booking up to the Send button (not sent)
    client.post(f"/api/run/{run}/act/calendar/approve")
    _wait(client, run, "calendar.slots")
    client.post(f"/api/run/{run}/act/book-1/approve")
    _wait(client, run, "act.ready", "book-1")
    assert "https://example.invalid/1" == act.ACTS[run].actions["book-1"].pick["url"]
    client.post(f"/api/run/{run}/act/book-1/decline")


def test_replay_needs_a_recording_for_that_pack(client, recorded):  # noqa: F811
    s = client.post("/api/session", json={"pack": "car"}).json()
    assert client.post(f"/api/session/{s['id']}/go", json={"mode": "replay"}).status_code == 404
    assert client.post(f"/api/session/{s['id']}/go", json={"mode": "sideways"}).status_code == 422


def test_replay_scout_without_recording_still_finishes(client, recorded):  # noqa: F811
    s = client.post("/api/session", json={"goal": "first car", "pack": "car", "mode": "replay"}).json()
    _wait(client, s["scout_run"], "scout.done")


def test_live_mode_unchanged(client):  # noqa: F811
    s = client.post("/api/session", json={"pack": "car"}).json()
    r = client.post(f"/api/session/{s['id']}/go", json={}).json()
    assert r["mode"] == "live"
    _wait(client, r["run"], "run.done")


@pytest.mark.skipif(not list(REAL.glob("*.jsonl")), reason="no real recording")
def test_real_recording_replays_and_proposes(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessions, "REPLAY_MAX_GAP", 0.001)
    s = client.post("/api/session", json={"pack": "house"}).json()
    run = client.post(f"/api/session/{s['id']}/go", json={"mode": "replay", "speed": 100000}).json()["run"]
    proposed, evs = _wait(client, run, "act.proposed", n=1000)
    assert sum(a["kind"] == "book" for a in proposed["data"]["actions"]) == 3
    assert sum(e["type"] == "agent.step" for e in evs) > 50
