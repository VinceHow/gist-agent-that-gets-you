"""The trade-off dial and the fixed-or-flexible card: planner validation, answer normalisation, the brief and the
ranking rules. Fakes only, no spend."""
import os

os.environ.setdefault("GIST_FAKE", "1")

from app.core import engine, planner, propose
from app.core.intent import Intent
from tests.test_planner import _draft

BUDGET = {"max_agents": 6, "max_minutes": 4}


def _plan(extra_dims):
    d = _draft()
    d["dimensions"] = d["dimensions"] + extra_dims
    return planner.build(d, "I need running shoes", None, BUDGET)


TRADE = {"id": "grip_vs_weight", "label": "Grip or weight", "kind": "choice", "hint": "tradeoff",
         "options": ["Grip", "Light weight"], "prompt": "How far do you lean?", "why": "They pull apart."}
FLEX = {"id": "give", "label": "What can bend", "kind": "text", "hint": "flex", "options": ["Budget", "Hard nos"],
        "prompt": "Which of these are fixed?", "why": "So agents know what they may stretch."}


# ---------- planner ----------

def test_planner_accepts_tradeoff_and_flex():
    pack, errs = _plan([TRADE, FLEX])
    assert errs == []
    q = {x["dimension"]: x for x in pack.scripted}
    assert q["grip_vs_weight"]["widget"] == "tradeoff" and q["grip_vs_weight"]["options"] == ["Grip", "Light weight"]
    assert q["give"]["widget"] == "flex" and q["give"]["targets"] == ["budget", "deal_breakers"]
    assert pack.dimension("give").kind == "text" and pack.dimension("grip_vs_weight").kind == "choice"


def test_planner_tradeoff_needs_two_poles():
    pack, errs = _plan([dict(TRADE, options=["A", "B", "C"])])
    assert errs == [] and {x["dimension"]: x for x in pack.scripted}["grip_vs_weight"]["widget"] == "choice"
    _, errs = _plan([dict(TRADE, options=["A"])])
    assert any("needs at least 2 options" in e for e in errs)


def test_planner_flex_fills_targets_when_none_match():
    pack, errs = _plan([dict(FLEX, options=["Something unrelated"])])
    assert errs == []
    q = {x["dimension"]: x for x in pack.scripted}["give"]
    assert q["targets"] == ["budget", "deal_breakers"] and q["options"] == ["Budget", "Hard nos"]


def test_planner_one_flex_per_survey():
    _, errs = _plan([FLEX, dict(FLEX, id="give2")])
    assert any("at most one flex" in e for e in errs)


def test_skipped_flex_defaults_to_nothing_bending():
    pack, _ = _plan([FLEX])
    assert pack.persona["defaults"]["give"] == "none"


# ---------- engine: normalisation, brief lines, agent text ----------

def _intent(pack, **vals):
    i = Intent(pack=pack.name)
    i.values.update(vals)
    return engine.derive(pack, i)


def test_tradeoff_normalises_to_a_plain_trade_off():
    pack, _ = _plan([TRADE])
    i = _intent(pack, grip_vs_weight={"left": "Grip", "right": "Light weight", "lean": -2})
    assert i.values["grip_vs_weight"] == "Grip"
    assert "Grip or weight: Grip over light weight, clearly" in i.trade_offs
    i = _intent(pack, grip_vs_weight={"left": "Grip", "right": "Light weight", "lean": 1})
    assert "Grip or weight: Light weight over grip, a little" in i.trade_offs
    i = _intent(pack, grip_vs_weight={"left": "Grip", "right": "Light weight", "lean": 0})
    assert i.values["grip_vs_weight"] == engine.BALANCED
    assert "Grip or weight: Grip and light weight matter as much" in i.trade_offs
    assert "Grip or weight: Grip and light weight matter as much" in engine.intent_text(pack, i)


def test_tradeoff_untouched_is_no_preference():
    pack, _ = _plan([TRADE])
    i = _intent(pack, grip_vs_weight=None)
    assert i.values["grip_vs_weight"] == "no preference" and not i.trade_offs


def test_flex_fixed_keeps_hard_limits():
    pack, _ = _plan([FLEX])
    i = _intent(pack, budget=130, deal_breakers=["No returns"], give={"Budget": "fixed", "Hard nos": "fixed"})
    assert i.values[engine.FLEX_KEY] == {"budget": "fixed", "deal_breakers": "fixed"}
    assert "Budget: no more than £130" in i.deal_breakers and "No: No returns" in i.deal_breakers
    assert "Hold exactly, never stretch: Budget; Hard nos" in engine.intent_text(pack, i)


def test_flex_flexible_turns_limits_into_trade_offs():
    pack, _ = _plan([FLEX])
    i = _intent(pack, budget=130, deal_breakers=["No returns"], give={"Budget": "flexible", "Hard nos": "flexible"})
    assert not any(x.startswith("Budget:") for x in i.deal_breakers) and "No: No returns" not in i.deal_breakers
    assert "Budget: about £130, can go a little over for the right one" in i.trade_offs
    assert "Rather not: No returns (not a deal-breaker)" in i.trade_offs
    assert i.values["give"] == ["Budget", "Hard nos"]
    text = engine.intent_text(pack, i)
    assert "May stretch a little (about 10%)" in text and "Budget; Hard nos" in text


def test_flex_skipped_or_partial():
    pack, _ = _plan([FLEX])
    i = _intent(pack, budget=130, give="none")
    assert i.values[engine.FLEX_KEY] == {} and "Budget: no more than £130" in i.deal_breakers
    i = _intent(pack, budget=130, give={"Budget": "flexible"})
    assert i.values[engine.FLEX_KEY] == {"budget": "flexible"}


def test_flex_on_a_choice_reads_fixed_or_can_bend():
    pack, _ = _plan([dict(FLEX, options=["Fit", "Budget"])])
    i = _intent(pack, budget=130, width="Wide", give={"Fit": "fixed", "Budget": "flexible"})
    assert "Fit: Wide (fixed)" in i.deal_breakers
    i = _intent(pack, budget=130, width="Wide", give={"Fit": "flexible"})
    assert "Fit: Wide, but can bend" in i.trade_offs


def test_flex_question_always_comes_last_and_keeps_its_widget():
    pack, _ = _plan([FLEX, TRADE])
    flex = next(q for q in pack.scripted if q["widget"] == "flex")
    pack.scripted = [flex] + [q for q in pack.scripted if q is not flex]     # put it first on purpose
    qs = engine.fallback_survey(pack)["questions"]
    assert qs[-1]["widget"] == "flex"
    assert engine._widgets_for(pack.dimension("give"), None) == ["flex"]
    assert "tradeoff" in engine._widgets_for(pack.dimension("width"), None)


def test_old_answers_still_normalise_the_same():
    """Recorded runs: shapes from before these cards read exactly as they did."""
    pack, _ = _plan([])
    i = _intent(pack, budget={"comfortable": 110, "stretch": 130}, width="Wide",
                deal_breakers={"No returns": "no", "Under 4 stars": "nice"})
    assert i.values["budget"] == 130 and "Budget: no more than £130" in i.deal_breakers
    assert "Fit: Wide over Standard" in i.trade_offs and "No: No returns" in i.deal_breakers
    assert i.values[engine.FLEX_KEY] == {}


# ---------- ranking ----------

def test_flexible_limit_lets_a_little_over_through():
    pack, _ = _plan([FLEX])
    fixed = _intent(pack, budget=130, deal_breakers=["No returns"], give={"Budget": "fixed", "Hard nos": "fixed"})
    bend = _intent(pack, budget=130, deal_breakers=["No returns"], give={"Budget": "flexible", "Hard nos": "flexible"})
    c = {"title": "Shoe A", "price": "£139", "facts": {"returns": "No returns accepted"}}
    lim_f, lim_b = propose._limits(pack, fixed), propose._limits(pack, bend)
    assert lim_f[0]["value"] == 130 and lim_b[0]["value"] == 143 and lim_b[0]["stated"] == 130
    assert propose._rule_check(c, lim_f, propose._breaker_words(pack, fixed))[0].startswith("£139 is over your limit")
    assert propose._breaker_words(pack, bend) == []
    assert propose._rule_check(c, lim_b, propose._breaker_words(pack, bend)) is None
    why, line = propose._rule_check({"title": "Shoe B", "price": "£160"}, lim_b, [])
    assert "even with the give you allowed" in why
    assert line == "Budget: about £130, can go a little over for the right one"
    assert line in propose._brief_lines(pack, bend)
    # the shortlist claim still speaks to what they stated, not the stretch
    assert propose._claims(pack, bend, [{"title": "x", "price": "£139", "reasons": []}]) == []


def test_flex_can_point_at_what_the_goal_already_said():
    pack, errs = _plan([dict(FLEX, options=["Budget", "Pace"]),
                        {"id": "pace", "label": "Pace", "kind": "number", "unit": "min/km", "min": 3, "max": 8,
                         "given": True, "default": 5, "prompt": "", "why": ""}])
    assert errs == []
    q = {x["dimension"]: x for x in pack.scripted}["give"]
    assert q["targets"] == ["budget", "pace"] and q["said"] == ["", "5 min/km"]
