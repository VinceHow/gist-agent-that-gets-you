"""Journey recipes: only the plan's shape is kept, failed sites are flagged, recall never blocks."""
import asyncio, json, time
import pytest

from app import memory
from app.core.packs import load_pack
from tests.test_api import client, journey  # noqa: F401
from tests.test_memory import FakeClient, real, CONTACT  # noqa: F401


def _events():
    return [
        {"type": "agent.answer", "data": {"source": "safety", "data": {"findings": [
            {"subject": "Zed Sentinelson's pick", "summary": "email zed.sentinel@example.invalid, card 4111 1111 1111 1111"}]}}},
        {"type": "agent.error", "data": {"source": "listings", "error": "Couldn't finish reading Auto Trader"}},
        {"type": "synthesis", "data": {"top": [{"glance": [{"key": "price", "value": "£9,995"},
                                                           {"key": "mileage", "value": None}]}]}},
    ]


def test_recipe_is_plan_shape_only(real):   # noqa: F811
    pack = load_pack("car")
    r = memory.recipe_from(pack, _events())
    blob = json.dumps(r)
    for v in list(CONTACT.values()) + ["Sentinelson", "4111", "@", "9,995"]:
        assert v not in blob
    assert r["title"] and r["fields"] and r["glance_filled"] == ["price"]
    by = {l["site"]: l["answered"] for l in r["lenses"]}
    assert by["Euro NCAP"] is True and by["Auto Trader"] is False      # the failed site is flagged
    assert len(blob) <= memory.RECIPE_MAX


def test_personal_title_is_dropped(real, monkeypatch):   # noqa: F811
    from dataclasses import replace
    pack = replace(load_pack("car"), title="A car for Zed Sentinelson, call +44 7700 900123")
    assert memory.recipe_from(pack, [])["title"] == "A past journey"


def test_remember_and_recall_round_trip_over_http(real):   # noqa: F811
    assert asyncio.run(memory.remember_recipe(load_pack("car"), _events()))
    add, cog = FakeClient.sent[:2]
    sent = add["files"][0]["text"]
    assert add["files"][0]["field"] == "data" and add["data"] == {"datasetName": "gist_recipes"}
    assert sent.startswith(memory.RECIPE_MARK)
    assert cog["path"] == "/api/v1/cognify" and cog["json"]["datasets"] == ["gist_recipes"]
    FakeClient.search_body = [{"search_result": [sent + "\nnoise"]}]
    got = asyncio.run(memory.recall_recipes("a family car"))
    assert got and got[0]["title"] == load_pack("car").title


def test_recall_timeout_is_empty(real, monkeypatch):   # noqa: F811
    monkeypatch.setattr(memory, "RECALL_TIMEOUT", 0.1)
    FakeClient.delay = 1.0
    assert asyncio.run(memory.recall_recipes("goal")) == []


def test_second_journey_gets_the_recipe_and_the_planner_receives_it(client, monkeypatch):   # noqa: F811
    from app.core import planner
    monkeypatch.setenv("GIST_FAKE", "1")
    memory.forget_fake_recipes()
    seen = {}
    real_plan = planner.plan_journey

    async def plan(goal, scout=None, budget=None, memory=None, recipes=None):
        seen["recipes"] = recipes
        out = real_plan(goal, scout, budget)
        return await out if asyncio.iscoroutine(out) else out
    monkeypatch.setattr(planner, "plan_journey", plan)
    journey(client, "We need a family car")
    for _ in range(200):
        if memory._fake_recipes:
            break
        time.sleep(0.05)
    assert memory._fake_recipes
    s = client.post("/api/session", json={"goal": "Another family car"}).json()
    for _ in range(400):
        evs = client.get(f"/api/run/{s['scout_run']}").json()["events"]
        if any(e["type"] == "plan.ready" for e in evs):
            break
        time.sleep(0.05)
    rec = [e["data"] for e in evs if e["type"] == "recipe.recalled"]
    assert rec and rec[0]["titles"]
    assert seen.get("recipes") and seen["recipes"][0]["title"] == rec[0]["titles"][0]
    card = next(e["data"] for e in evs if e["type"] == "plan.ready")
    assert card.get("built_on") == rec[0]["titles"]
    memory.forget_fake_recipes()
