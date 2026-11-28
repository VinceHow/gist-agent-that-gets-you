import asyncio, os

os.environ.setdefault("GIST_FAKE", "1")

from app.core import checkin
from app.core.intent import Intent
from app.core.packs import load_pack


def _intent():
    return Intent(pack="house", values={"budget": 400000, "commute_max": 35})


def test_fake_gives_no_checkin():
    assert asyncio.run(checkin.find_conflict(load_pack("house"), _intent(), [{"x": 1}])) is None


def test_conflict_shape(monkeypatch):
    async def m(system, user, schema, **k):
        assert "400,000" in user and "found" in user
        return {"conflict": True, "question": "Nothing under the limit is within 35 minutes. Which gives?",
                "options": ["Stretch the money", "Accept 50 minutes", "Stretch the money", "Keep looking"]}
    monkeypatch.setattr(checkin, "call_model", m)
    out = asyncio.run(checkin.find_conflict(load_pack("house"), _intent(), {"a": [1]}))
    assert out == {"question": "Nothing under the limit is within 35 minutes. Which gives?",
                   "options": ["Stretch the money", "Accept 50 minutes", "Keep looking"]}


def test_no_conflict_or_error(monkeypatch):
    async def none(*a, **k):
        return {"conflict": False, "question": "", "options": []}

    async def boom(*a, **k):
        raise RuntimeError("down")
    for f in (none, boom):
        monkeypatch.setattr(checkin, "call_model", f)
        assert asyncio.run(checkin.find_conflict(load_pack("car"), Intent(pack="car"), [])) is None
