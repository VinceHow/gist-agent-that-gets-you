"""The new cards end to end: card answers -> brief -> Go (with brief edits) -> what the agents and memory get."""
import os, time

os.environ["GIST_FAKE"] = "1"
from app import memory, sessions
from app.core import executor, planner
from tests.test_api import client  # noqa: F401
from tests.test_new_cards import FLEX, TRADE, _plan


def _wait(client, path, ok, secs=60):  # noqa: F811
    deadline = time.monotonic() + secs
    while time.monotonic() < deadline:
        r = client.get(path).json()
        if ok(r):
            return r
        time.sleep(0.05)
    raise AssertionError(f"timed out on {path}")


def test_card_answers_reach_brief_go_and_agents(client, monkeypatch):  # noqa: F811
    pack, errs = _plan([TRADE, FLEX])
    assert errs == []
    async def plan(*a, **k):
        return pack
    monkeypatch.setattr(planner, "plan_journey", plan)
    s = client.post("/api/session", json={"goal": "running shoes for a half marathon"}).json()
    sv = _wait(client, f"/api/session/{s['id']}/survey", lambda r: r.get("status") == "ready")["survey"]
    qs = {q["dimension"]: q for q in sv["questions"]}
    assert qs["grip_vs_weight"]["widget"] == "tradeoff" and qs["give"]["widget"] == "flex"
    assert sv["questions"][-1]["dimension"] == "give"
    vals = {"budget": 130, "width": "Wide", "priorities": ["Cushioning", "Weight", "Price", "Durability"],
            "deal_breakers": ["No returns"],
            "grip_vs_weight": {"left": "Grip", "right": "Light weight", "lean": -2},
            "give": {"Budget": "flexible", "Hard nos": "fixed"}}
    answers = [{"invitation_id": q["id"], "dimension": q["dimension"], "value": vals.get(q["dimension"])}
               for q in sv["questions"]]
    r = client.post(f"/api/session/{s['id']}/answers", json={"answers": answers})
    assert r.status_code == 200, r.text
    brief = r.json()
    trade = "Grip or weight: Grip over light weight, clearly"
    bend = "Budget: about £130, can go a little over for the right one"
    assert trade in brief["trade_offs"] and bend in brief["trade_offs"]
    assert "No: No returns" in brief["deal_breakers"]
    assert not any("past your limits" in x.lower() and "budget" in x.lower() for x in brief["must_ask_first"])
    assert "Going more than about 10% past: Budget (£130)" in brief["must_ask_first"]
    # the brief screen sends every list it shows that changed; here they reword the trade-off line
    edited = [trade.replace("clearly", "by a long way"), bend]
    r = client.post(f"/api/session/{s['id']}/go", json={"edits": {"trade_offs": edited}})
    assert r.status_code == 200, r.text
    sess = sessions.get(s["id"]) if hasattr(sessions, "get") else None
    sess = sess or next(x for x in sessions.SESSIONS.values() if x.id == s["id"])
    words = executor.intent_words(sess.pack, sess.intent)
    assert edited[0] in words and bend in words
    assert "May stretch a little" in words and "Hold exactly, never stretch: Hard nos" in words
    facts = memory.facts_from(sess.brief, sess.intent, sess.goal)
    assert any(edited[0] in f for f in facts)


def test_remembered_answers_are_set_on_the_new_cards():
    """Last journey's brief lines come back as memory; the cards start from them, not blank."""
    from app.core import engine
    mem = ["A trade-off you make: Grip or weight: Grip over light weight, clearly.",
           "A trade-off you make: Budget: about £130, can go a little over for the right one.",
           "A hard no: Hard nos: no more than 3."]
    trade = engine._prefill({"widget": "tradeoff", "options": ["Grip", "Light weight"]}, mem)
    assert trade["default"] == -2 and trade["remembered"] == mem[0]
    other = engine._prefill({"widget": "tradeoff", "options": ["Grip", "Light weight"]},
                            ["A trade-off you make: Grip or weight: Light weight over grip, a little."])
    assert other["default"] == 1
    flex = engine._prefill({"widget": "flex", "options": ["Budget", "Hard nos"]}, mem)
    assert flex["default"] == {"Budget": "flexible", "Hard nos": "fixed"}
    assert engine._prefill({"widget": "flex", "options": ["Budget"]}, ["You were looking for: shoes."]).get("default") is None


def test_remembered_cards_round_trip_through_a_second_journey(client, monkeypatch):  # noqa: F811
    """Journey one answers the cards and goes; journey two starts its cards from what was kept."""
    memory.forget_fake()
    monkeypatch.setenv("GIST_MEMORY", "1")
    pack, _ = _plan([TRADE, FLEX])
    async def plan(*a, **k):
        return pack
    monkeypatch.setattr(planner, "plan_journey", plan)
    vals = {"budget": 130, "grip_vs_weight": {"left": "Grip", "right": "Light weight", "lean": -2},
            "give": {"Budget": "flexible"}}
    for round_ in (1, 2):
        s = client.post("/api/session", json={"goal": "running shoes for a half marathon"}).json()
        sv = _wait(client, f"/api/session/{s['id']}/survey", lambda r: r.get("status") == "ready")["survey"]
        qs = {q["dimension"]: q for q in sv["questions"]}
        if round_ == 2:
            if not memory.enabled():
                return
            assert qs["grip_vs_weight"].get("default") == -2
            assert qs["give"].get("default", {}).get("Budget") == "flexible"
            break
        answers = [{"invitation_id": q["id"], "dimension": q["dimension"], "value": vals.get(q["dimension"])}
                   for q in sv["questions"]]
        client.post(f"/api/session/{s['id']}/answers", json={"answers": answers})
        client.post(f"/api/session/{s['id']}/go", json={})
        _wait(client, "/api/health", lambda r: True)
        time.sleep(0.3)
