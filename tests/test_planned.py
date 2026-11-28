"""Any goal: a generic scout, then the agent plans the journey (a generated pack) and the session uses it."""
import json, os, sys, time, types
from dataclasses import replace

import pytest

os.environ["GIST_FAKE"] = "1"
from app import sessions  # noqa: E402
from app.core import events  # noqa: E402
from app.core.packs import load_pack  # noqa: E402
from tests.test_api import _value, client  # noqa: E402,F401


@pytest.fixture
def planner(monkeypatch):
    """A fake planner module: returns a generated journey (the house pack, renamed) and records its inputs."""
    seen = {}

    async def plan_journey(goal, scout, budget):
        seen.update(goal=goal, scout=scout, budget=budget)
        if seen.get("fail"):
            raise RuntimeError("planner down")
        return replace(load_pack("house"), name="planned-journey", title="A plan for you")
    mod = types.ModuleType("app.core.planner")
    mod.plan_journey = plan_journey
    monkeypatch.setitem(sys.modules, "app.core.planner", mod)
    import app.core as core
    monkeypatch.setattr(core, "planner", mod, raising=False)
    return seen


def _survey(client, sid, n=1000):
    for _ in range(n):
        sv = client.get(f"/api/session/{sid}/survey").json()
        if sv["status"] == "ready":
            return sv
        time.sleep(0.02)
    pytest.fail("survey never ready")


def test_goal_is_scouted_then_planned(client, planner, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_MAX_AGENTS_PER_RUN", "5")
    monkeypatch.setenv("GIST_MAX_MINUTES", "3")
    s = client.post("/api/session", json={"goal": "I need running shoes for a marathon"}).json()
    assert s["planning"] is True and s["scout_run"]
    with client.stream("GET", f"/api/run/{s['scout_run']}/stream") as r:        # closes at plan.ready
        evs = [json.loads(l[6:]) for l in r.iter_lines() if l.startswith("data: ")]
    types_ = [e["type"] for e in evs]
    assert "scout.done" in types_ and types_[-1] == "plan.ready"
    plan = evs[-1]["data"]
    assert plan["planned"] is True and plan["title"] == "A plan for you" and plan["questions"] > 0
    assert plan["lenses"] and all({"lens", "name", "url"} <= set(l) for l in plan["lenses"]) and plan["actions"]
    assert planner["goal"] == "I need running shoes for a marathon" and "candidates" in planner["scout"]
    assert planner["budget"] == {"max_agents": 5, "max_minutes": 3.0}
    scouts = {e["data"]["source"] for e in events.read_events(s["scout_run"]) if e["type"] == "agent.started"}
    assert scouts == {"scout-options", "scout-costs"}                             # the generic scout
    sv = _survey(client, s["id"])
    assert sessions.SESSIONS[s["id"]].pack.name == "planned-journey" and sv["survey"]["questions"]
    answers = [{"invitation_id": q["id"], "dimension": q["dimension"], "value": _value(q)}
               for q in sv["survey"]["questions"]]
    assert "headline" in client.post(f"/api/session/{s['id']}/answers", json={"answers": answers}).json()
    run = client.post(f"/api/session/{s['id']}/go", json={}).json()["run"]
    for _ in range(1200):
        if any(e["type"] == "run.done" for e in events.read_events(run)):
            break
        time.sleep(0.02)
    assert any(e["type"] == "run.done" for e in events.read_events(run))


def test_survey_waits_for_the_plan(client, planner, monkeypatch):  # noqa: F811
    import asyncio
    gate = asyncio.Event()
    orig = sys.modules["app.core.planner"].plan_journey

    async def slow(goal, scout, budget):
        await gate.wait()
        return await orig(goal, scout, budget)
    monkeypatch.setattr(sys.modules["app.core.planner"], "plan_journey", slow)
    s = client.post("/api/session", json={"goal": "anything"}).json()
    time.sleep(0.3)
    assert client.get(f"/api/session/{s['id']}/survey").json()["status"] == "pending"


def test_planner_failure_falls_back_to_a_written_pack(client, planner, monkeypatch):  # noqa: F811
    planner["fail"] = True
    monkeypatch.setenv("GIST_DEFAULT_PACK", "car")
    s = client.post("/api/session", json={"goal": "a family car"}).json()
    _survey(client, s["id"])
    plan = next(e for e in events.read_events(s["scout_run"]) if e["type"] == "plan.ready")["data"]
    assert plan["planned"] is False and sessions.SESSIONS[s["id"]].pack.name == "car"


def test_explicit_pack_and_replay_keep_the_written_pack(client):  # noqa: F811
    s = client.post("/api/session", json={"goal": "x", "pack": "car"}).json()
    assert s["planning"] is False and s["pack"]["name"] == "car"


def test_examples(client):  # noqa: F811
    ex = client.get("/api/examples").json()
    assert len(ex) == 5 and all(isinstance(g, str) and g for g in ex)


def test_planner_fallback_is_marked_not_planned(client, planner, monkeypatch):  # noqa: F811
    import sys
    orig = sys.modules["app.core.planner"].plan_journey

    async def fallback(goal, scout, budget):
        p = await orig(goal, scout, budget)
        p.planned = False
        return p
    monkeypatch.setattr(sys.modules["app.core.planner"], "plan_journey", fallback)
    s = client.post("/api/session", json={"goal": "anything at all"}).json()
    _survey(client, s["id"])
    plan = next(e for e in events.read_events(s["scout_run"]) if e["type"] == "plan.ready")["data"]
    assert plan["planned"] is False and plan["title"] == "A plan for you"
