"""A planned journey shaped like a live one: a budget band, a timing question with a date, a place and a count the
goal already gave, and a fixed-or-flexible card over all four. "Play it back" must never fail."""
import asyncio, os

os.environ.setdefault("GIST_FAKE", "1")
import pytest
from app import memory
from app.core import engine, executor, planner, propose
from app.core.intent import Answer, Intent
from tests.test_planner import _draft
from tests.test_api import client  # noqa: F401

ROWS = ["Venue budget", "When", "Where to look", "Guests"]


def _pack():
    d = _draft()
    d["dimensions"] = [
        {"id": "venue_budget", "label": "Venue budget", "kind": "number", "hint": "budget_band", "unit": "£",
         "min": 2000, "max": 25000, "default": 8000, "prompt": "Budget?", "why": "Sets which venues."},
        {"id": "when", "label": "When", "kind": "choice", "hint": "when", "prompt": "When is it?", "why": "Books up.",
         "options": ["This month", "Next month", "In 3 months"]},
        {"id": "where", "label": "Where to look", "kind": "place", "hint": "map_pin", "given": True,
         "default": "London", "prompt": "", "why": ""},
        {"id": "guests", "label": "Guests", "kind": "number", "hint": "stepper", "given": True, "default": 104,
         "min": 10, "max": 300, "prompt": "", "why": ""},
        {"id": "style", "label": "Style", "kind": "choice", "hint": "choice", "options": ["Modern", "Historic", "Garden"],
         "prompt": "Style?", "why": "Ranks venues."},
        {"id": "deal_breakers", "label": "Hard nos", "kind": "text", "hint": "toggle_set",
         "options": ["No step-free access", "No catering"], "prompt": "Any?", "why": "Filtered."},
        {"id": "give", "label": "What can bend", "kind": "text", "hint": "flex", "options": ROWS,
         "prompt": "Fixed or bend?", "why": "So agents know."}]
    for s in d["sources"]:
        s["task"] = s["task"].replace("{width}", "{style}").replace("{budget}", "{venue_budget}")
    pack, errs = planner.build(d, "a venue in London for 104 guests", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [], errs
    return pack


def _brief(pack, **vals):
    i = Intent(pack=pack.name)
    for k, v in vals.items():
        i.apply(Answer(invitation_id=f"q-{k}", dimension=k, value=v))
    return i, asyncio.run(engine.playback(pack, i))


BAND = {"comfort": 4500, "stretch": 19700}
WHEN = {"choice": "Next month", "date": "2027-01-20"}


def test_flex_rows_point_at_every_question_and_show_what_the_goal_said():
    q = {x["dimension"]: x for x in _pack().scripted}["give"]
    assert q["targets"] == ["venue_budget", "when", "where", "guests"]
    assert q["said"] == ["", "", "London", "104"]


def test_all_fixed_plays_back():
    pack = _pack()
    i, pb = _brief(pack, venue_budget=BAND, when=WHEN, deal_breakers={"No catering": "nice"},
                   give={r: "fixed" for r in ROWS})
    assert "Venue budget: no more than £19,700" in pb["deal_breakers"]
    assert "When: next month (by 20 Jan 2027) (fixed)" in pb["deal_breakers"]
    assert "Where to look: London (fixed)" in pb["deal_breakers"]
    assert "Hold exactly, never stretch: Venue budget; When; Where to look; Guests" in executor.intent_words(pack, i)


def test_a_date_never_overwrites_what_they_would_love():
    pack = _pack()
    i, pb = _brief(pack, when=WHEN, deal_breakers={"No catering": "nice"})
    assert pb.get("nice_to_haves") == ["No catering"]      # was split into the date's letters: "2", "0", "J"...


def test_a_count_that_can_bend_is_not_a_ceiling():
    pack = _pack()
    i, pb = _brief(pack, venue_budget=BAND, give={"Guests": "flexible", "Venue budget": "flexible"})
    assert "Guests: 104, but can bend" in pb["trade_offs"]
    assert "Venue budget: about £19,700, can go a little over for the right one" in pb["trade_offs"]
    assert not any("Guests" in x for x in pb["must_ask_first"])     # a count is not a limit to ask past


@pytest.mark.parametrize("budget", [BAND, {"min": 4500, "max": 19700}, 4500, "£4,500", None])
@pytest.mark.parametrize("when", [WHEN, {"choice": "By a date", "date": "2027-01-20"}, "Next month", None,
                                  {"choice": "", "date": ""}])
@pytest.mark.parametrize("give", [{r: "fixed" for r in ROWS}, {r: "Fixed" for r in ROWS}, {r: "flexible" for r in ROWS},
                                  {"Unknown row": "fixed"}, {}, None, "none", ["Venue budget"]])
def test_play_it_back_never_fails(budget, when, give):
    pack = _pack()
    i, pb = _brief(pack, venue_budget=budget, when=when, give=give, style="Modern")
    assert pb["headline"]
    executor.intent_words(pack, i), propose._brief_lines(pack, i), propose._limits(pack, i)
    memory.facts_from(pb, i, "a venue")


def test_a_row_it_cannot_read_is_skipped(monkeypatch):
    pack = _pack()
    real = engine._said
    def boom(d, intent):
        if d.id == "when":
            raise ValueError("unreadable")
        return real(d, intent)
    monkeypatch.setattr(engine, "_said", boom)
    _, pb = _brief(pack, when=WHEN, give={r: "fixed" for r in ROWS})
    assert "Where to look: London (fixed)" in pb["deal_breakers"]
    assert not any(x.startswith("When") for x in pb["deal_breakers"])


def test_play_it_back_survives_a_failing_brief(monkeypatch):
    pack = _pack()
    async def bad(*a, **k):
        raise RuntimeError("model down")
    monkeypatch.setattr(engine, "_playback_text", bad)
    monkeypatch.setattr(engine, "fallback_playback", lambda *a, **k: 1 / 0)
    _, pb = _brief(pack, venue_budget=BAND, give={r: "fixed" for r in ROWS})
    assert pb["headline"] and "deal_breakers" in pb


# The exact answers a live wedding-venue journey sent when "Play it back" returned 500.
LIVE = [{"invitation_id": "q-budget", "dimension": "budget", "value": {"comfort": 4500, "stretch": 19700}},
        {"invitation_id": "q-guests", "dimension": "guests", "value": 104},
        {"invitation_id": "q-area", "dimension": "area",
         "value": {"place": {"label": "London", "lat": 51.507446, "lng": -0.127765}, "minutes": 20}},
        {"invitation_id": "q-when", "dimension": "when", "value": {"choice": "Summer 2027"}},
        {"invitation_id": "q-style", "dimension": "style",
         "value": {"Barn or rustic": "no", "Country house": "maybe", "Hotel": "no", "City venue or pub": "no",
                   "Garden or marquee": "yes", "Castle or historic": "yes"}},
        {"invitation_id": "q-deal_breakers", "dimension": "deal_breakers",
         "value": {"Outdoor ceremony option": "nice", "Late licence after midnight": "nice"}},
        {"invitation_id": "q-flex", "dimension": "flex",
         "value": {"Venue budget": "fixed", "When": "fixed", "Where to look": "fixed", "Guests": "fixed"}}]


def _live_pack():
    d = _draft()
    d["dimensions"] = [
        {"id": "budget", "label": "Venue budget", "kind": "number", "hint": "budget_band", "unit": "£",
         "min": 2000, "max": 30000, "default": 8000, "prompt": "Budget?", "why": "Sets which venues."},
        {"id": "guests", "label": "Guests", "kind": "number", "hint": "stepper", "min": 10, "max": 300,
         "default": 104, "prompt": "Guests?", "why": "Capacity."},
        {"id": "area", "label": "Where to look", "kind": "place", "hint": "map_radius", "default": "London",
         "prompt": "Where?", "why": "Search area."},
        {"id": "when", "label": "When", "kind": "choice", "hint": "when", "prompt": "When?", "why": "Books up.",
         "options": ["Spring 2027", "Summer 2027", "Autumn 2027"]},
        {"id": "style", "label": "Style", "kind": "text", "hint": "swipe", "prompt": "Which appeal?", "why": "Ranks.",
         "options": ["Barn or rustic", "Country house", "Hotel", "City venue or pub", "Garden or marquee",
                     "Castle or historic"]},
        {"id": "deal_breakers", "label": "Hard nos", "kind": "text", "hint": "tristate", "prompt": "Love or no?",
         "why": "Filtered.", "options": ["Outdoor ceremony option", "Late licence after midnight"]},
        {"id": "flex", "label": "What can bend", "kind": "text", "hint": "flex", "options": ROWS,
         "prompt": "Fixed or bend?", "why": "So agents know."}]
    for s in d["sources"]:
        s["task"] = s["task"].replace("{width}", "{style}")
    pack, errs = planner.build(d, "a wedding venue near London for 104 guests", None,
                               {"max_agents": 6, "max_minutes": 4})
    assert errs == [], errs
    return pack


def test_live_payload_plays_back(client, monkeypatch):  # noqa: F811
    pack = _live_pack()
    async def plan(*a, **k):
        return pack
    monkeypatch.setattr(planner, "plan_journey", plan)
    from tests.test_new_cards_save import _wait
    s = client.post("/api/session", json={"goal": "a wedding venue near London for 104 guests"}).json()
    _wait(client, f"/api/session/{s['id']}/survey", lambda r: r.get("status") == "ready")
    r = client.post(f"/api/session/{s['id']}/answers", json={"answers": LIVE})
    assert r.status_code == 200, r.text
    pb = r.json()
    assert "When: Summer 2027 (fixed)" in pb["deal_breakers"]
    assert "Venue budget: no more than £19,700" in pb["deal_breakers"]
    assert set(pb.get("nice_to_haves") or []) == {"Outdoor ceremony option", "Late licence after midnight"}
    assert client.post(f"/api/session/{s['id']}/go", json={}).status_code == 200


ODD = [None, "", "fixed", 3, [], ["Venue budget"], {}, {"Venue budget": None}, {"Nope": "fixed"},
       {"Venue budget": ["fixed"]}, {"Venue budget": {"x": 1}}, {"left": None, "right": None, "lean": None},
       {"lean": "lots"}, {"choice": None, "date": 7}, {"comfort": "a", "stretch": None}, {"min": "x", "max": []}]


@pytest.mark.parametrize("odd", ODD)
def test_answers_never_500_on_odd_shapes(client, monkeypatch, odd):  # noqa: F811
    """Any one answer in an odd shape, on any question: the step still plays back."""
    pack = _live_pack()
    async def plan(*a, **k):
        return pack
    monkeypatch.setattr(planner, "plan_journey", plan)
    from tests.test_new_cards_save import _wait
    s = client.post("/api/session", json={"goal": "a wedding venue near London for 104 guests"}).json()
    _wait(client, f"/api/session/{s['id']}/survey", lambda r: r.get("status") == "ready")
    for row in LIVE:
        answers = [dict(a, value=odd) if a is row else a for a in LIVE]
        r = client.post(f"/api/session/{s['id']}/answers", json={"answers": answers})
        assert r.status_code == 200, (row["dimension"], odd, r.text)


def test_answers_never_500_even_if_the_brief_breaks(client, monkeypatch, capsys):  # noqa: F811
    from app import sessions
    pack = _live_pack()
    async def plan(*a, **k):
        return pack
    monkeypatch.setattr(planner, "plan_journey", plan)
    from tests.test_new_cards_save import _wait
    s = client.post("/api/session", json={"goal": "a wedding venue near London for 104 guests"}).json()
    _wait(client, f"/api/session/{s['id']}/survey", lambda r: r.get("status") == "ready")
    async def broken(*a, **k):
        raise TypeError("Secret Name in a value")
    monkeypatch.setattr(sessions, "playback", broken)
    r = client.post(f"/api/session/{s['id']}/answers", json={"answers": LIVE})
    assert r.status_code == 200 and r.json()["headline"]
    out = capsys.readouterr().out
    assert "TypeError" in out and "Secret Name" not in out          # the warning never carries the answer
