"""Questions are asked only where the answer changes the result: whatever the goal already said is carried as an
answer (played back, used by the agents), never asked again; a gap that matters gets a question; and when nothing
is worth asking, the flow goes straight to the brief. No test fixes how many questions a goal should get."""
import asyncio, copy, json, os, sys, time, types

os.environ.setdefault("GIST_FAKE", "1")

from app import sessions
from app.core import engine, executor, planner
from app.core.intent import Answer, Intent
from tests.test_api import client  # noqa: E402,F401

BUDGET = {"max_agents": 6, "max_minutes": 4}
CLEAR_GOAL = "Padel shoes for wide feet, size 10, under £100, I play twice a week on clay"
VAGUE_GOAL = "I need new shoes"

_SOURCES = [
    {"id": "scout", "stage": "scout", "lens": "First look", "name": "Search", "url": "https://www.bing.com/",
     "task": "Popular picks for {goal}"},
    {"id": "reviews", "stage": "area", "lens": "Reviews", "name": "Reviews", "url": "https://www.example.co.uk/",
     "per_candidate": True, "task": "Review verdict for {candidate}, played on {surface}, in {fit} fit"},
    {"id": "shop", "stage": "listing", "lens": "Buy", "name": "Shop", "url": "https://www.example-shop.co.uk/",
     "task": "Find {candidate} in size {size} under {budget}"}]
_REST = {
    "role": "a player", "candidates": {"label": "model", "seed": ["Model A", "Model B", "Model C", "Model D"]},
    "synthesis": "Deal-breakers first.", "guardrails": ["place an order"],
    "glance": [{"key": "price", "label": "Price", "from": "listing", "kind": "money"}],
    "act": {"kind": "checkout", "ships_to_address": True, "calendar": False, "action_title": "Buy {title}",
            "action_task": "", "message": "", "variant": [{"label": "Size", "dimension": "size"}]}}


def clear_draft():
    """What the planner writes for a detailed goal: four things given, two short questions."""
    return copy.deepcopy({
        "title": "Padel shoes", "goal": "Padel shoes for wide feet", **_REST,
        "persona": {"situation": "You play twice a week.", "opening": CLEAR_GOAL, "city": ""},
        "dimensions": [
            {"id": "fit", "label": "Fit", "kind": "choice", "hint": "this_or_that", "given": True, "default": "Wide",
             "prompt": "Wide?", "why": "Fit first."},
            {"id": "size", "label": "Size", "kind": "number", "hint": "stepper", "given": True, "default": "10",
             "unit": "UK", "prompt": "Size?", "why": "To buy the right pair."},
            {"id": "budget", "label": "Budget", "kind": "number", "hint": "slider", "given": True, "default": 100,
             "unit": "£", "min": 40, "max": 200, "prompt": "Top budget?", "why": "We search under it."},
            {"id": "surface", "label": "Court surface", "kind": "choice", "hint": "choice", "given": True,
             "default": "Clay, twice a week", "prompt": "Which surface?", "why": "Soles differ."},
            {"id": "priority", "label": "What matters most", "kind": "choice", "hint": "this_or_that",
             "options": ["Grip", "Cushioning"], "default": "Grip", "prompt": "Grip or cushioning?",
             "why": "It breaks ties between shoes that fit."},
            {"id": "deal_breakers", "label": "Hard nos", "kind": "text", "hint": "toggle_set",
             "options": ["No free returns", "Under 4 stars"], "prompt": "Any hard nos?", "why": "Filtered first."}],
        "sources": _SOURCES})


def vague_draft():
    """What the planner writes for a vague goal: nothing given, the full set asked."""
    return copy.deepcopy({
        "title": "New shoes", "goal": "New shoes", **_REST,
        "persona": {"situation": "You need shoes.", "opening": VAGUE_GOAL, "city": ""},
        "dimensions": [
            {"id": "budget", "label": "Budget", "kind": "number", "hint": "slider", "unit": "£", "min": 20,
             "max": 300, "default": 90, "prompt": "Top budget?", "why": "We search under it."},
            {"id": "size", "label": "Size", "kind": "number", "hint": "stepper", "unit": "UK", "min": 3, "max": 14,
             "default": 9, "prompt": "Your size?", "why": "To buy the right pair."},
            {"id": "fit", "label": "Fit", "kind": "choice", "hint": "this_or_that", "options": ["Wide", "Standard"],
             "default": "Standard", "prompt": "Wide or standard?", "why": "Fit first."},
            {"id": "surface", "label": "What for", "kind": "choice", "hint": "choice",
             "options": ["Everyday", "Running", "Court sport", "Hiking"], "default": "Everyday",
             "prompt": "What are they for?", "why": "It decides the sole."},
            {"id": "priority", "label": "What matters most", "kind": "rank", "hint": "rank",
             "options": ["Comfort", "Price", "Looks", "Durability"], "prompt": "Put these in order", "why": "Ties."},
            {"id": "deal_breakers", "label": "Hard nos", "kind": "text", "hint": "toggle_set",
             "options": ["No free returns", "Under 4 stars"], "prompt": "Any hard nos?", "why": "Filtered first."}],
        "sources": _SOURCES})


GAP_GOAL = "Padel shoes for wide feet, under £100, I play twice a week on clay"   # no size: a gap that matters


def gap_draft():
    """The goal leaves the size open, and the size decides which pair is bought: it is asked, first."""
    d = clear_draft()
    size = next(x for x in d["dimensions"] if x["id"] == "size")
    size.update(given=False, default=9, min=3, max=14, prompt="What size do you take?",
                why="This decides which size we put in the basket.")
    d["dimensions"] = [size] + [x for x in d["dimensions"] if x["id"] != "size"]
    return d


def zero_draft():
    """A goal that settles everything that would change the result: nothing is worth asking."""
    d = clear_draft()
    d["dimensions"] = [x for x in d["dimensions"] if x.get("given")]
    return d


def _asked(pack):
    return [q["dimension"] for q in pack.scripted]


def test_what_the_goal_settles_is_never_asked():
    pack, errs = planner.build(clear_draft(), CLEAR_GOAL, None, BUDGET)
    assert errs == [] and pack is not None
    given = set(pack.persona["given"])
    assert given == {"fit", "size", "budget", "surface"} and not given & set(_asked(pack))
    assert pack.persona["given"]["size"] == 10 and pack.persona["defaults"]["size"] == 10
    assert given <= {d.id for d in pack.dimensions}                          # still steer the agents
    assert pack.act["actions"][0]["variant"] == {"Size": "{size}"}            # the given size picks the variant
    survey = engine.fallback_survey(pack, {})
    assert not given & {q["dimension"] for q in survey["questions"]}
    assert survey["given"] == ["Fit: Wide", "Size: 10 UK", "Budget: £100", "Court surface: Clay, twice a week"]
    sv = asyncio.run(engine.make_survey(pack, CLEAR_GOAL, {}))                 # the fake model's wording pass
    assert not given & {q["dimension"] for q in sv["questions"]}


def test_a_gap_that_matters_gets_a_question(monkeypatch):
    async def model(system, user, schema, **k):
        return gap_draft()
    monkeypatch.setattr(planner, "call_model", model)
    pack = asyncio.run(planner.plan_journey(GAP_GOAL))
    assert pack.planned and _asked(pack)[0] == "size"                        # the gap, asked first
    assert "size" not in pack.persona["given"] and "budget" in pack.persona["given"]
    q = pack.scripted[0]
    assert q["default"] == 9 and "decides" in q["why"]                       # a real default; why states the gain


def test_a_vague_goal_asks_what_it_leaves_open():
    pack, errs = planner.build(vague_draft(), VAGUE_GOAL, None, BUDGET)
    assert errs == [] and "given" not in pack.persona
    assert {"budget", "size", "fit"} <= set(_asked(pack))


def test_zero_questions_is_a_valid_plan():
    pack, errs = planner.build(zero_draft(), CLEAR_GOAL, None, BUDGET)
    assert errs == [] and pack is not None and pack.scripted == []
    assert set(pack.persona["given"]) == {"fit", "size", "budget", "surface"}
    assert engine.fallback_survey(pack, {})["questions"] == []


def test_zero_questions_skips_the_wording_pass(monkeypatch):
    pack, _ = planner.build(zero_draft(), CLEAR_GOAL, None, BUDGET)

    async def never(*a, **k):
        raise AssertionError("no model call for an empty survey")
    monkeypatch.setattr(engine, "call_model", never)
    sv = asyncio.run(engine.make_survey(pack, CLEAR_GOAL, {}))
    assert sv["questions"] == [] and sv["given"]


def test_zero_questions_goes_straight_to_the_brief(client, monkeypatch):  # noqa: F811
    """Through the API: plan with nothing to ask, an empty survey, no answers, and a brief that plays the goal back."""
    async def plan_journey(goal, scout, budget):
        pack, errs = planner.build(zero_draft(), goal, scout, budget)
        assert not errs
        pack.planned = True
        return pack
    mod = types.ModuleType("app.core.planner")
    mod.plan_journey = plan_journey
    monkeypatch.setitem(sys.modules, "app.core.planner", mod)
    import app.core as core
    monkeypatch.setattr(core, "planner", mod, raising=False)
    s = client.post("/api/session", json={"goal": CLEAR_GOAL}).json()
    with client.stream("GET", f"/api/run/{s['scout_run']}/stream") as r:
        evs = [json.loads(l[6:]) for l in r.iter_lines() if l.startswith("data: ")]
    assert evs[-1]["type"] == "plan.ready" and evs[-1]["data"]["questions"] == 0
    for _ in range(500):
        sv = client.get(f"/api/session/{s['id']}/survey").json()
        if sv["status"] == "ready":
            break
        time.sleep(0.02)
    assert sv["survey"]["questions"] == [] and sv["survey"]["given"]
    pb = client.post(f"/api/session/{s['id']}/answers", json={"answers": []}).json()
    assert pb["headline"] and pb["given"][1] == "Size: 10 UK"
    assert "Budget: no more than £100" in pb["deal_breakers"]
    # On the brief they fix what the goal implied: a new ceiling, and one line taken away.
    edits = {"given": ["Fit: Wide", "Size: 10 UK", "Budget: £120"]}
    assert "run" in client.post(f"/api/session/{s['id']}/go", json={"edits": edits}).json()
    intent = sessions.SESSIONS[s["id"]].intent
    assert intent.values["budget"] == 120 and intent.values["surface"] == "no preference"
    assert "Budget: no more than £120" in intent.deal_breakers


def test_the_validator_only_caps_and_checks_quality():
    d = vague_draft()
    for i in range(3):                                                        # 9 questions: past the ceiling
        d["dimensions"].append({"id": f"extra_{i}", "label": f"Extra {i}", "kind": "choice", "hint": "choice",
                                "options": ["A", "B", "C"], "prompt": "Which?", "why": "It narrows the list."})
    pack, errs = planner.build(d, VAGUE_GOAL, None, BUDGET)
    assert pack is None and any("at most 8 questions" in e for e in errs)
    d = clear_draft()
    d["dimensions"][4]["why"] = ""                                            # a question must say what it changes
    pack, errs = planner.build(d, CLEAR_GOAL, None, BUDGET)
    assert pack is None and any("what its answer changes" in e for e in errs)


def test_a_given_dimension_needs_what_they_said():
    d = clear_draft()
    d["dimensions"][1]["default"] = ""
    pack, errs = planner.build(d, CLEAR_GOAL, None, BUDGET)
    assert pack is None and any("size is given" in e for e in errs)


def test_given_timing_and_hard_nos_keep_what_they_said():
    """The validator's own fill-ins (no fixed date, none) never overwrite what the goal stated."""
    d = clear_draft()
    d["dimensions"].insert(0, {"id": "needed_by", "label": "When", "kind": "choice", "hint": "when", "given": True,
                               "default": "This weekend", "prompt": "When?", "why": "Stock."})
    pack, errs = planner.build(d, CLEAR_GOAL + ", by this weekend", None, BUDGET)
    assert errs == [] and pack.persona["given"]["needed_by"] == "This weekend"
    assert pack.persona["defaults"]["needed_by"] == "This weekend" and "needed_by" not in _asked(pack)


def test_given_values_become_the_intent_and_the_brief():
    pack, _ = planner.build(clear_draft(), CLEAR_GOAL, None, BUDGET)
    intent = Intent(pack=pack.name, notes=CLEAR_GOAL)
    intent.apply(Answer(invitation_id="q-priority", dimension="priority", value="Grip"))
    pb = engine.fallback_playback(pack, intent)
    assert pb["given"] == ["Fit: Wide", "Size: 10 UK", "Budget: £100", "Court surface: Clay, twice a week"]
    assert intent.values["budget"] == 100 and intent.values["size"] == 10
    assert "Budget: no more than £100" in pb["deal_breakers"]                 # a stated ceiling is a hard limit
    ctx = executor._context(pack, intent)                                     # and the agents get it
    assert ctx["size"] == "10 UK" and ctx["surface"] == "Clay, twice a week"
    p = engine.progress(pack, intent)
    assert p["asked"] == 1 and p["total"] == len(pack.scripted)              # the count is of real questions only


def test_an_answer_wins_over_a_given_value():
    pack, _ = planner.build(clear_draft(), CLEAR_GOAL, None, BUDGET)
    intent = Intent(pack=pack.name)
    intent.values["budget"] = 120
    engine.derive(pack, intent)
    assert intent.values["budget"] == 120


def test_the_prompt_asks_by_information_gain(monkeypatch):
    seen = {}

    async def model(system, user, schema, **k):
        seen["system"], seen["schema"] = system, schema
        return clear_draft()
    monkeypatch.setattr(planner, "call_model", model)
    asyncio.run(planner.plan_journey(CLEAR_GOAL))
    s = seen["system"]
    para = s[s.index("- dimensions:"):s.index("- candidates:")]
    assert "given true" in para and "earns its place" in para and "highest-value questions first" in para
    assert "ask nothing" in para and "what the answer changes" in para
    assert not any(band in para for band in ("4-7", "1-3", "never fewer than"))   # no fixed number
    assert "given" in seen["schema"]["properties"]["dimensions"]["items"]["properties"]
