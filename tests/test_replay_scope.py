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
