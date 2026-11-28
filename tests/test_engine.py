import asyncio, os, re
from pathlib import Path

import pytest

os.environ.setdefault("GIST_FAKE", "1")

from app.core import engine
from app.core.intent import Answer, Intent
from app.core.packs import load_pack

SAMPLE = {"budget": 400000, "work": "Manchester Piccadilly station", "commute_max": 35,
          "priorities": ["A garden", "Good primary school", "Short commute"],
          "garden_vs_bedroom": "A real garden", "vibe": "Quiet and leafy",
          "deal_breakers": ["On a main road", "Leasehold"], "fuel": "Electric or hybrid"}


def sample_value(inv):
    v = SAMPLE.get(inv["dimension"])
    if v is not None:
        return v
    return inv.get("default") or (inv.get("options") or ["x"])[0]


def walk(pack_name):
    pack = load_pack(pack_name)
    intent = Intent(pack=pack_name)
    seen = []
    while True:
        inv = asyncio.run(engine.next_invitation(pack, intent))
        if inv is None:
            break
        assert inv["dimension"] not in seen, "asked the same dimension twice"
        assert inv["widget"] in {"this_or_that", "slider", "rank", "toggle_set", "choice", "map_pin", "text"}
        seen.append(inv["dimension"])
        intent.apply(Answer(invitation_id=inv["id"], dimension=inv["dimension"], value=sample_value(inv)))
        assert len(seen) <= 10
    return pack, intent, seen


@pytest.mark.parametrize("name,count", [("house", len(load_pack("house").scripted)), ("car", len(load_pack("car").scripted))])
def test_walks_all_scripted_then_none(name, count):
    pack, intent, seen = walk(name)
    assert seen == [s["dimension"] for s in pack.scripted]  # fakes fall back to the scripted order
    assert len(seen) == count
    assert engine.progress(pack, intent) == {"asked": count, "total": count}


def test_model_error_falls_back(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(engine, "call_model", boom)
    pack = load_pack("house")
    inv = asyncio.run(engine.next_invitation(pack, Intent(pack="house")))
    assert inv == pack.scripted[0]


def test_model_wording_kept_bounds_from_pack(monkeypatch):
    async def good(system, user, schema, **k):
        return {"dimension": "budget", "widget": "slider", "prompt": "How high could you really stretch?",
                "why": "You said a garden matters most; that costs.", "max": 9}
    monkeypatch.setattr(engine, "call_model", good)
    pack = load_pack("house")
    inv = asyncio.run(engine.next_invitation(pack, Intent(pack="house")))
    assert inv["prompt"].startswith("How high") and inv["max"] == 600000 and inv["id"] == "q-budget"


def test_bad_widget_falls_back(monkeypatch):
    async def bad(system, user, schema, **k):
        return {"dimension": "budget", "widget": "map_pin", "prompt": "Pin your money somewhere?", "why": "x" * 10}
    monkeypatch.setattr(engine, "call_model", bad)
    pack = load_pack("house")
    assert asyncio.run(engine.next_invitation(pack, Intent(pack="house"))) == pack.scripted[0]


def test_playback_shape_and_text():
    pack, intent, _ = walk("house")
    pb = asyncio.run(engine.playback(pack, intent))
    for k in ("headline", "summary"):
        assert isinstance(pb[k], str) and pb[k]
    for k in ("priorities", "deal_breakers", "trade_offs", "may_do_alone", "must_ask_first"):
        assert isinstance(pb[k], list) and pb[k] and all(isinstance(x, str) for x in pb[k])
    assert pb["priorities"][0] == "A garden"
    assert any("Leasehold" in d for d in pb["deal_breakers"])
    assert any("over" in t for t in pb["trade_offs"])
    assert any("book a viewing" in m.lower() for m in pb["must_ask_first"])
    assert any("£400,000" in m and "35 min" in m for m in pb["must_ask_first"])
    text = engine.intent_text(pack, intent)
    assert "1. A garden" in text and "£400,000" in text and "35 min" in text


def test_edits_survive():
    pack, intent, _ = walk("car")
    engine.apply_edits(intent, {"priorities": ["Safety first, always"]})
    assert "Safety first, always" in engine.intent_text(pack, intent)
    assert asyncio.run(engine.playback(pack, intent))["priorities"] == ["Safety first, always"]


def test_engine_is_domain_free():
    src = Path(engine.__file__).read_text().lower()
    for w in ("house", "home", "school", "garden", "commute", "bedroom", "car ", "budget", "tom", "maya"):
        assert not re.search(r"\b" + w.strip() + r"\b", src), w


SCOUT = {"facts": [{"fact": "3-beds in the suburbs typically ask around 380,000", "source": "Price site",
                    "url": "https://example.org/p"}],
         "candidates": ["Alpha", "Beta", "Gamma"],
         "ranges": {"budget": {"min": 100000, "max": 900000, "typical": 382000}, "commute_max": {"min": 20, "max": 60}}}


@pytest.mark.parametrize("name", ["house", "car"])
def test_survey_fallback_shape(name):
    pack = load_pack(name)
    s = asyncio.run(engine.make_survey(pack, "help me", SCOUT))
    assert s["title"] and s["intro"] and s["grounded_in"] == []
    assert [q["dimension"] for q in s["questions"]] == [q["dimension"] for q in pack.scripted]


def test_survey_ranges_only_widen_and_default_is_the_packs():
    pack = load_pack("house")
    s = asyncio.run(engine.make_survey(pack, "help me", SCOUT))
    b = next(q for q in s["questions"] if q["dimension"] == "budget")
    scripted = next(q for q in pack.scripted if q["dimension"] == "budget")
    assert b["default"]["stretch"] == scripted["default"]            # never the scout's typical price
    assert (b["min"], b["max"]) == (100000, 900000)                  # widened to the real range
    c = next(q for q in s["questions"] if q["dimension"] == "commute_max")
    assert (c["min"], c["max"]) == (10, 75)                          # a narrower real range never narrows it
    narrow = dict(SCOUT, ranges={"budget": {"min": 300000, "max": 450000, "typical": 290000}})
    b = next(q for q in asyncio.run(engine.make_survey(pack, "x", narrow))["questions"] if q["dimension"] == "budget")
    assert (b["min"], b["max"], b["default"]["stretch"]) == (250000, 600000, scripted["default"])


def test_survey_model_grounds_and_keeps_all(monkeypatch):
    async def good(system, user, schema, **k):
        return {"title": "Your move, grounded", "intro": "We looked at prices and areas first.",
                "questions": [{"dimension": "budget", "widget": "slider", "prompt": "Where does it really top out?",
                               "why": "Typical 3-beds ask about 380k, per the price site.", "fact": 0},
                              {"dimension": "nope", "widget": "slider", "prompt": "xxxxxxxxxx", "why": "yyyyyyyyy",
                               "fact": 5}]}
    monkeypatch.setattr(engine, "call_model", good)
    pack = load_pack("house")
    s = asyncio.run(engine.make_survey(pack, "help me", SCOUT))
    assert s["questions"][0]["dimension"] == "budget" and "380k" in s["questions"][0]["why"]
    assert s["questions"][0]["max"] == 900000
    assert len(s["questions"]) == len(load_pack("house").scripted) and s["grounded_in"][0]["url"] == "https://example.org/p"


def test_agent_picks_places_not_the_user(monkeypatch):
    pack = load_pack("house")
    dim = engine._focus_dim(pack)
    assert dim is not None and dim.id not in {q["dimension"] for q in pack.scripted}   # no question asks it
    s = asyncio.run(engine.make_survey(pack, "help me", SCOUT))
    assert dim.id not in [q["dimension"] for q in s["questions"]]
    # fakes: the pick falls back to the scout's first three, and shows on the brief
    i = Intent(pack="house", values={"budget": 400000, "commute_max": 35})
    pb = asyncio.run(engine.playback(pack, i, SCOUT))
    assert i.values[dim.id] == ["Alpha", "Beta", "Gamma"]
    assert pb["focus"]["items"] == ["Alpha", "Beta", "Gamma"] and pb["focus"]["line"].startswith("Areas we'll")
    # the user can change it on the brief
    engine.apply_edits(i, {"focus": ["Beta", "Delta"]})
    assert i.values[dim.id] == ["Beta", "Delta"]
    assert asyncio.run(engine.playback(pack, i, SCOUT))["focus"]["items"] == ["Beta", "Delta"]


def test_pick_candidates_model_and_validation(monkeypatch):
    pack = load_pack("house")
    scout = dict(SCOUT, candidates=["Alpha", "Beta", "Gamma", "Delta", "Epsilon"])

    async def good(system, user, schema, **k):
        assert "35 min" in user
        return {"chosen": ["Delta", "Beta", "Alpha"], "why": "A quick search suggests these fit the commute."}

    async def bad(system, user, schema, **k):
        return {"chosen": ["Delta", "Nowhere"], "why": "too few"}
    i = Intent(pack="house", values={"commute_max": 35})
    monkeypatch.setattr(engine, "call_model", good)
    assert asyncio.run(engine.pick_candidates(pack, i, scout))["chosen"] == ["Delta", "Beta", "Alpha"]
    monkeypatch.setattr(engine, "call_model", bad)
    assert asyncio.run(engine.pick_candidates(pack, i, scout)) == {"chosen": ["Alpha", "Beta", "Gamma"], "why": ""}



def _answer(pack, **vals):
    i = Intent(pack=pack.name)
    for k, v in vals.items():
        i.apply(Answer(invitation_id="x", dimension=k, value=v))
    return engine.derive(pack, i)


def test_new_widget_answers_become_the_intent():
    from app.core import propose
    pack = load_pack("house")
    i = _answer(pack, budget={"comfort": 380000, "stretch": 420000},
                commute_max={"min": 15, "max": 40},
                priorities={"A garden": 50, "Short commute": 30, "Good primary school": 20, "Local vibe": 0},
                deal_breakers={"Leasehold": "no", "No parking": "nice", "On a main road": "must"},
                work={"place": "Manchester Piccadilly station", "minutes": 35})
    assert i.values["budget"] == 420000 and i.values["budget_comfort"] == 380000
    assert i.values["commute_max"] == 40 and i.values["commute_max_min"] == 15
    assert i.priorities == ["A garden", "Short commute", "Good primary school"]
    assert "No: Leasehold" in i.deal_breakers and "Must have: On a main road" in i.deal_breakers
    assert i.values["_nice_to_haves"] == ["No parking"]
    assert i.values["work"] == "Manchester Piccadilly station"
    text = engine.intent_text(pack, i)
    assert "comfortable at £380,000, could stretch to £420,000" in text and "Nice to have" in text
    assert "by weight: A garden 50" in text
    # downstream readers see plain values: limits are numbers, deal-breakers are words
    assert {l["id"]: l["value"] for l in propose._limits(pack, i)}["budget"] == 420000
    assert propose._breaker_words(pack, i) == ["Leasehold"]
    # normalising twice changes nothing
    assert engine.intent_text(pack, i) == text
    assert asyncio.run(engine.playback(pack, i))["nice_to_haves"] == ["No parking"]


def test_widget_choice_and_params(monkeypatch):
    pack = load_pack("house")
    assert "budget_band" in engine._widgets_for(pack.dimension("budget"), None)
    assert "points" in engine._widgets_for(pack.dimension("priorities"), None)
    assert "tristate" in engine._widgets_for(pack.dimension("deal_breakers"), None)
    assert "map_radius" in engine._widgets_for(pack.dimension("work"), None)

    async def m(system, user, schema, **k):
        return {"title": "Your move", "intro": "We looked first, then wrote these.",
                "questions": [{"dimension": "priorities", "widget": "points", "prompt": "Share 100 points?",
                               "why": "Weights break ties fairly.", "fact": -1},
                              {"dimension": "budget", "widget": "budget_band", "prompt": "Comfortable and stretch?",
                               "why": "So we know where to look.", "fact": -1}]}
    monkeypatch.setattr(engine, "call_model", m)
    s = asyncio.run(engine.make_survey(pack, "x", {}))
    pts = next(q for q in s["questions"] if q["dimension"] == "priorities")
    assert pts["widget"] == "points" and pts["total"] == 100 and len(pts["options"]) == 6
    band = next(q for q in s["questions"] if q["dimension"] == "budget")
    assert band["widget"] == "budget_band" and band["min"] == 250000 and band["unit"] == "£"


def test_widget_kit_answer_shapes():
    pack = load_pack("house")
    i = _answer(pack, budget={"comfortable": 380000, "stretch": 420000},
                deal_breakers={"must": ["On a main road"], "nice": ["No parking"], "no": ["Leasehold"]},
                vibe=[{"title": "Quiet and leafy", "verdict": "yes"}, {"title": "Village high street with cafes",
                                                                         "verdict": "no"}],
                work={"label": "Piccadilly", "lat": 53.47, "lng": -2.23, "minutes": 35})
    assert i.values["budget"] == 420000 and i.values["budget_comfort"] == 380000
    assert "No: Leasehold" in i.deal_breakers and "Must have: On a main road" in i.deal_breakers
    assert i.values["_nice_to_haves"] == ["No parking"]
    assert i.values["vibe"] == ["Quiet and leafy"] and i.values["work"] == "Piccadilly"
    assert i.values["work_minutes"] == 35
    assert "not keen on Village high street with cafes" in engine.intent_text(pack, i)


def test_survey_prefers_budget_band_and_tristate():
    pack = load_pack("house")
    s = asyncio.run(engine.make_survey(pack, "x", {}))                  # fakes -> fallback survey
    w = {q["dimension"]: q["widget"] for q in s["questions"]}
    assert w["budget"] == "budget_band" and w["deal_breakers"] == "tristate"
    band = next(q for q in s["questions"] if q["dimension"] == "budget")
    assert band["min"] == 250000 and band["default"] == {"comfortable": 380000, "stretch": 400000}


def test_skipped_place_gets_a_destination():
    pack = load_pack("house")
    i = _answer(pack, budget=400000)                                     # answered something, skipped the pin
    assert i.values["work"] == "Manchester Piccadilly station"
    assert "Manchester Piccadilly station" in engine.intent_text(pack, i)
    assert "work" not in engine.derive(pack, Intent(pack="house")).values   # nothing filled before any answer


def test_memory_prefills_survey_and_shows_on_brief():
    pack = load_pack("house")
    mem = ["What matters most to them, in order: Short commute; A garden.", "A hard no for them: On a main road.",
           "Lives or is moving to Manchester."]
    s = asyncio.run(engine.make_survey(pack, "x", {}, memory=mem))      # fakes -> fallback survey, prefilled
    q = {x["dimension"]: x for x in s["questions"]}
    assert q["deal_breakers"]["default"] == {"must": [], "nice": [], "no": ["On a main road"]}
    assert q["deal_breakers"]["why"].startswith("Remembered from last time:")
    assert q["priorities"]["default"][:2] == ["Short commute", "A garden"]
    i = _answer(pack, budget=400000)
    pb = asyncio.run(engine.playback(pack, i))
    assert len(pb["remembered"]) == 3 and pb["remembered"][1] == "Remembered from last time: A hard no for them: On a main road."
    assert "From earlier journeys" in engine.intent_text(pack, i)
    engine.apply_edits(i, {"remembered": [pb["remembered"][0]]})        # they removed two lines
    assert asyncio.run(engine.playback(pack, i))["remembered"] == [pb["remembered"][0]]
    assert "On a main road." not in engine.intent_text(pack, i).split("From earlier journeys")[1]


def test_planner_takes_memory(monkeypatch):
    from app.core import planner
    seen = []

    async def m(system, user, schema, **k):
        seen.append(user)
        return {}
    monkeypatch.setattr(planner, "call_model", m)
    asyncio.run(planner.plan_journey("a goal", memory=["A hard no for them: On a main road."]))
    assert "What we know about this person from before" in seen[0] and "On a main road" in seen[0]


def test_when_answer_becomes_a_brief_line_and_a_value():
    from app.core.packs import Dimension
    pack = load_pack("house")
    pack = __import__("copy").deepcopy(pack)
    pack.dimensions.append(Dimension(id="keys", label="When you'd like the keys", kind="choice", hint="when",
                                     options=["As soon as possible", "In 1–3 months"]))
    i = _answer(pack, keys={"choice": "Within a month", "date": "2026-12-28"}, budget=400000)
    assert i.values["keys"] == "within a month (by 28 Dec)" and i.values["keys_date"] == "2026-12-28"
    assert "When you'd like the keys: within a month (by 28 Dec)" in engine.intent_text(pack, i)
    assert _answer(pack, keys={"choice": "By a date", "date": "2026-12-28"}).values["keys"] == "by 28 Dec"
    j = _answer(pack, keys={"choice": "As soon as possible"})
    assert j.values["keys"] == "As soon as possible"


def test_likes_and_hard_nos_on_one_list():
    """The love-it / hard-no chips send {option: "nice"|"no"}: likes rank, hard nos filter; a plain list still works."""
    from app.core import propose
    pack = load_pack("house")
    i = _answer(pack, deal_breakers={"A garden nearby": "nice", "Leasehold": "no"})
    assert i.deal_breakers == ["No: Leasehold"]
    assert i.values["_nice_to_haves"] == ["A garden nearby"]
    assert propose._breaker_words(pack, i) == ["Leasehold"]
    assert "Nice to have: A garden nearby" in propose._brief_lines(pack, i)
    pb = asyncio.run(engine.playback(pack, i))
    assert pb["nice_to_haves"] == ["A garden nearby"] and pb["deal_breakers"] == ["No: Leasehold"]
    # a like removed on the brief stays removed when the intent is derived again
    engine.apply_edits(i, {"nice_to_haves": []})
    engine.derive(pack, i)
    assert i.values["_nice_to_haves"] == []
    # the older answer, a plain list of hard nos, reads as before
    old = _answer(pack, deal_breakers=["On a main road", "Leasehold"])
    assert old.deal_breakers == ["No: On a main road", "No: Leasehold"] and not old.values.get("_nice_to_haves")
    # nothing marked arrives as an empty list: no hard nos, no likes
    none = _answer(pack, deal_breakers=[])
    assert none.deal_breakers == [] and not none.values.get("_nice_to_haves")
