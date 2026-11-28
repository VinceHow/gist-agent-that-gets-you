"""A recording only stands in for its own example goal: any other goal is planned by the agent and runs live."""
from fastapi.testclient import TestClient
from app.core import events


def test_replay_only_for_example_goals(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RUNS", tmp_path / "runs")
    from app.server import app, examples
    with TestClient(app) as c:
        mine = c.post("/api/session", json={"goal": "I'm moving to London and want to rent a flat", "mode": "replay"})
        assert mine.status_code == 200 and mine.json()["planning"] is True
        ex = c.post("/api/session", json={"goal": examples()[0], "mode": "replay"})
        assert ex.status_code == 200 and ex.json()["planning"] is False


def test_go_on_a_new_goal_never_plays_someone_elses_recording(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RUNS", tmp_path / "runs")
    from app import sessions
    from app.server import app
    calls = []
    async def fake_replay(*a, **k):
        calls.append("replay")
    monkeypatch.setattr(sessions, "replay_plan", fake_replay)
    with TestClient(app) as c:
        s = c.post("/api/session", json={"goal": "I want to rent a flat in London", "mode": "replay"}).json()
        sess = sessions.SESSIONS[s["id"]]
        for _ in range(800):
            if sess.planned:
                break
            import time; time.sleep(0.05)
        r = c.post(f"/api/session/{s['id']}/go", json={"mode": "replay"})
        assert r.status_code == 200 and not calls


def test_only_the_example_with_a_recording_replays(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RUNS", tmp_path / "runs")
    from app.server import app, examples
    with TestClient(app) as c:
        first, *others = examples()
        assert c.post("/api/session", json={"goal": first, "mode": "replay"}).json()["planning"] is False
        for g in others:   # no recording of their own: never handed a written pack, always planned
            assert c.post("/api/session", json={"goal": g, "mode": "replay"}).json()["planning"] is True
