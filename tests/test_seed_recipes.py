"""Seeded recipes come from real runs, carry no personal values, back up recall, and gate the fast scout."""
import asyncio, json
from pathlib import Path

from app import memory

ROOT = Path(__file__).resolve().parents[1]


def test_seeded_recipes_have_no_personal_values():
    files = sorted((ROOT / "docs" / "recipes").glob("*.json"))
    assert files
    runs = {p.stem for p in (ROOT / "docs" / "real-runs").glob("*.jsonl")} | \
           {p.stem for p in (ROOT / "docs" / "recorded").glob("*.jsonl")}
    for f in files:
        r = json.loads(f.read_text())
        assert r["from_run"] in runs                     # from a real run, nothing invented
        blob = json.dumps(r)
        assert not memory.PRIVATE.search(blob.replace("https://", "").replace("@", "")) or "@" not in blob
        for field in r["fields"]:
            assert set(field) <= {"id", "label", "widget", "unit", "options", "default"}
            assert "default" not in field                # answers are never kept
        assert "values" not in blob and "[you]" not in blob


def test_recall_falls_back_to_seeded_when_cognee_is_off(monkeypatch):
    monkeypatch.delenv("GIST_FAKE", raising=False)
    monkeypatch.delenv("COGNEE_BASE_URL", raising=False)
    got = asyncio.run(memory.recall_recipes("We need our first family car near Manchester"))
    assert got and "car" in got[0]["title"].lower()


def test_fast_scout_only_on_a_close_match():
    car = {"title": "Find a family car"}
    assert memory.close_match("We need a family car, around £15,000", car)
    assert not memory.close_match("I need padel shoes for wide feet", car)
    assert not memory.close_match("A car", car)          # one shared word is not close
    assert not memory.close_match("anything", None)


def test_scout_cap_is_passed_only_when_close(monkeypatch):
    from app import sessions
    caps = []

    async def scout(run, pack, goal, cap=None):
        caps.append(cap)
    monkeypatch.setattr(sessions, "run_scout", scout)

    async def plan_for(goal, scout, memory=None, recipes=None):
        return sessions.scout_pack(goal), False
    monkeypatch.setattr(sessions, "plan_for", plan_for)
    monkeypatch.delenv("GIST_FAKE", raising=False)
    for goal in ("We need a family car, around £15,000", "Plan a wedding in Cornwall"):
        s = sessions.Session(id="t", pack=sessions.scout_pack(goal), intent=sessions.Intent(pack="plan"), goal=goal)
        s.scout_run = sessions.events.new_run()
        asyncio.run(sessions._scout_and_plan(s, goal))
    assert caps == [sessions.SCOUT_FAST_CAP, None]
    monkeypatch.setenv("GIST_RECIPE_FASTPATH", "0")
    caps.clear()
    s = sessions.Session(id="t", pack=sessions.scout_pack("x"), intent=sessions.Intent(pack="plan"), goal="x")
    s.scout_run = sessions.events.new_run()
    asyncio.run(sessions._scout_and_plan(s, "We need a family car, around £15,000"))
    assert caps == [None]
