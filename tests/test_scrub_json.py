"""Secrets that look like ordinary numbers (a 3-digit security code) must never corrupt the event log."""
import json
from app.core import events


def test_short_card_code_never_breaks_json(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RUNS", tmp_path)
    monkeypatch.setenv("GIST_CARD_CVC", "229")
    monkeypatch.setattr(events.time, "time", lambda: 1795871461.229)
    ev = events.log_event("r1", "run.done", {"stats": {"seconds": 229}, "note": "code 229 and 12290 and cvc 229"})
    line = (tmp_path / "r1.jsonl").read_text().strip()
    back = json.loads(line)                       # still valid JSON
    assert back["t"] == 1795871461.229 and back["data"]["stats"]["seconds"] == 229
    assert "229" not in back["data"]["note"].replace("12290", "")
    assert "12290" in back["data"]["note"] and ev == back
