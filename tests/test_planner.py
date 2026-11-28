import asyncio, os

os.environ.setdefault("GIST_FAKE", "1")

from app.core import planner
from app.core.packs import Pack, WIDGETS


def _draft():
    return {
        "title": "Find running shoes", "goal": "Running shoes for a half marathon", "role": "a runner",
        "persona": {"situation": "You need shoes.", "opening": "I need running shoes", "city": ""},
        "dimensions": [
            {"id": "budget", "label": "Budget", "kind": "number", "hint": "slider", "unit": "£", "min": 50,
             "max": 200, "default": 130, "prompt": "Top budget?", "why": "We search under it."},
            {"id": "width", "label": "Fit", "kind": "choice", "hint": "this_or_that", "options": ["Wide", "Standard"],
             "prompt": "Wide?", "why": "Fit first."},
            {"id": "priorities", "label": "Priorities", "kind": "rank", "hint": "rank",
             "options": ["Cushioning", "Weight", "Price", "Durability"], "prompt": "Order these", "why": "Ties."},
            {"id": "deal_breakers", "label": "Hard nos", "kind": "text", "hint": "toggle_set",
             "options": ["No returns", "Under 4 stars"], "prompt": "Hard nos?", "why": "Filtered."}],
        "candidates": {"label": "model", "seed": ["Shoe A", "Shoe B", "Shoe C"]},
        "sources": [
            {"id": "scout", "stage": "scout", "lens": "First look", "name": "Search", "url": "https://www.bing.com/",
             "task": "Popular shoes for {goal}"},
            {"id": "reviews", "stage": "area", "lens": "Reviews", "name": "Reviews site",
             "url": "https://www.runrepeat.com/", "per_candidate": True, "task": "Review verdict for {candidate}"},
            {"id": "fit", "stage": "area", "lens": "Fit", "name": "Fit guide", "url": "https://www.example.co.uk/",
             "per_candidate": True, "task": "Is {candidate} available in wide for {width}?"},
            {"id": "shop", "stage": "listing", "lens": "Buy", "name": "Shop", "url": "https://www.sportsshoes.com/",
             "task": "Find {areas} under {budget}"},
            {"id": "check", "stage": "check", "lens": "Check", "name": "Listing", "url": "{listing_url}",
             "task": "Confirm size and price"}],
        "synthesis": "Deal-breakers first.", "guardrails": ["place an order"],
        "glance": [{"key": "price", "label": "Price", "from": "listing", "kind": "money"},
                   {"key": "rating", "label": "Rating", "from": "area", "lens": "Reviews", "kind": "rating"},
                   {"key": "bad", "label": "Bad", "from": "area", "lens": "Nope", "kind": "text"}],
        "act": {"calendar": False, "action_title": "Add to basket: {title}",
                "action_task": "Open {url}, choose the size and add to basket.", "message": "n/a"}}


def test_build_valid_plan_within_budget():
    pack, errs = planner.build(_draft(), "I need running shoes", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and isinstance(pack, Pack)
    assert 4 <= len(pack.dimensions) <= 7 and len(pack.scripted) == len(pack.dimensions)
    assert all(q["widget"] in WIDGETS for q in pack.scripted)
    assert planner._agent_count(pack.sources) <= 6
    assert all(s["max_seconds"] <= 240 for s in pack.sources)
    assert pack.persona["name"] == "you" and "place an order" in pack.guardrails
    assert any("personal details" in g for g in pack.guardrails)            # generic guardrails always added
    assert [g["key"] for g in pack.glance] == ["price", "rating"]              # glance with an unknown lens dropped
    assert "stop" in pack.act["actions"][-1]["task"].lower()                  # the act step always stops first
    assert pack.scripted[0]["default"] == 130


def test_build_reports_errors():
    d = _draft()
    d["sources"][1]["url"] = "http://insecure.example"
    d["sources"][3]["task"] = "Find {mystery}"
    d["dimensions"] = d["dimensions"][:2]
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert pack is None and any("https" in e for e in errs) and any("mystery" in e for e in errs)
    assert any("4-7 dimensions" in e for e in errs)


def test_plan_journey_retries_then_falls_back(monkeypatch):
    calls = []

    async def bad(system, user, schema, **k):
        calls.append(user)
        return {"dimensions": []}
    monkeypatch.setattr(planner, "call_model", bad)
    p = asyncio.run(planner.plan_journey("We need our first family car, around £15k"))
    assert len(calls) == 2 and "problems" in calls[1]
    assert p.name == "car" and p.planned is False                              # offline only: nearest example


def test_real_failure_never_borrows_another_journey(monkeypatch):
    async def bad(system, user, schema, **k):
        return {"dimensions": []}
    monkeypatch.setattr(planner, "call_model", bad)
    monkeypatch.delenv("GIST_FAKE", raising=False)
    p = asyncio.run(planner.plan_journey("We need our first family car, around £15k"))
    assert p.name.startswith("plan_generic") and p.planned is False


def test_examples_are_neutral():
    ex = planner._examples()
    assert "format example (venue" in ex
    for p in ("packs/house", "packs/car"):
        assert p not in ex


def test_checkout_act_for_shopping():
    d = _draft()
    d["dimensions"].append({"id": "shoe_size", "label": "Size", "kind": "choice", "hint": "choice",
                            "options": ["UK 8", "UK 9", "UK 10"], "prompt": "Your size?", "why": "To buy the right pair."})
    d["act"] = {"kind": "checkout", "ships_to_address": True, "calendar": False, "action_title": "Buy {title}", "action_task": "",
                "message": "", "variant": [{"label": "Size", "dimension": "shoe_size"}]}
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and pack.act["actions"] == [{"id": "buy", "kind": "checkout", "per_pick": True,
                                                   "title": "Buy {title}", "variant": {"Size": "{shoe_size}"}}]


def test_plan_journey_uses_model_and_scout(monkeypatch):
    async def good(system, user, schema, **k):
        return _draft()
    monkeypatch.setattr(planner, "call_model", good)
    p = asyncio.run(planner.plan_journey("I need running shoes", scout={"candidates": ["X1", "X2"]}))
    assert p.title == "Find running shoes" and p.candidates["seed"] == ["X1", "X2"] and p.planned is True


def test_fakes_fall_back_to_generic_for_unknown_goal():
    p = asyncio.run(planner.plan_journey("Plan a birthday party for twelve children"))
    assert isinstance(p, Pack) and p.sources and p.scripted


def test_scout_tasks_only_use_goal_and_city():
    d = _draft()
    d["sources"][0]["task"] = "Popular shoes under {budget} for {width} feet"
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    t = pack.sources[0]["task"]
    assert "{budget}" not in t and "{width}" not in t and "{goal}" in t


def test_no_question_asks_to_pick_candidates():
    d = _draft()
    d["dimensions"].append({"id": "models", "label": "Models", "kind": "choice", "hint": "toggle_set",
                            "options": ["Shoe A", "Shoe B", "Shoe C"], "prompt": "Which ones?", "why": "We compare."})
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and "models" not in [q["dimension"] for q in pack.scripted]
    assert pack.dimension("models").from_scout


def test_new_widgets_get_their_params():
    d = _draft()
    d["dimensions"][0]["hint"] = "budget_band"
    d["dimensions"][2]["hint"] = "points"
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    band = next(q for q in pack.scripted if q["dimension"] == "budget")
    assert band["widget"] == "budget_band" and band["min"] == 50 and band["max"] == 200 and band["default"] == 130
    assert next(q for q in pack.scripted if q["dimension"] == "priorities")["total"] == 100


def test_every_used_question_has_a_default():
    d = _draft()
    d["dimensions"].append({"id": "court", "label": "Where you play", "kind": "place", "hint": "map_pin",
                            "prompt": "Where do you play?", "why": "Shops near you."})
    d["sources"][3]["task"] = "Find {areas} under {budget} near {court}"
    d["sources"][2]["task"] = "Travel time from {candidate} to {court}"
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert pack is None and any("court" in e and "default" in e for e in errs)     # no city to fall back on
    d["persona"]["city"] = "Bath"
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and pack.persona["defaults"]["court"] == "Bath city centre"
    assert next(q for q in pack.scripted if q["dimension"] == "court")["default"] == "Bath city centre"
    shop = next(s for s in pack.sources if s["stage"] == "listing")
    assert "If where you play is not given, use Bath city centre." in shop["task"]
    assert pack.persona["defaults"]["budget"] == 130


def test_defaults_for_lists_and_units():
    d = _draft()
    d["dimensions"][3]["default"] = "No returns"                     # a model default for a hard-no list
    d["sources"][3]["task"] = "Find {areas} under £{budget}, avoiding {deal_breakers}"
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and pack.persona["defaults"]["deal_breakers"] == "none"
    assert pack.persona["defaults"]["priorities"] == ["Cushioning", "Weight", "Price", "Durability"]
    assert "£{budget}" not in next(s for s in pack.sources if s["stage"] == "listing")["task"]


def test_listing_runs_per_candidate():
    pack, errs = planner.build(_draft(), "x", None, {"max_agents": 6, "max_minutes": 4})
    shop = next(s for s in pack.sources if s["stage"] == "listing")
    assert shop.get("per_candidate") and "{candidate}" in shop["task"] and "{areas}" not in shop["task"]
    assert planner._agent_count(pack.sources) <= 6


def test_trimmed_fanout_keeps_a_fillable_task():
    pack, errs = planner.build(_draft(), "x", None, {"max_agents": 4, "max_minutes": 4})
    for s in pack.sources:
        if s["stage"] == "area" and not s.get("per_candidate"):
            assert "{candidate}" not in s["task"]
    assert planner._agent_count(pack.sources) <= 4


def test_buying_needs_a_listing_and_checks_only_open_listings():
    d = _draft()
    d["sources"] = [s for s in d["sources"] if s["stage"] != "listing"]
    d["sources"][-1]["url"] = "https://www.euroncap.com/"                 # a check aimed back at a review site
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert pack is None and any("listing" in e for e in errs)
    pack, _ = planner.build(_draft(), "x", None, {"max_agents": 6, "max_minutes": 4})
    assert all(s["url"] == "{listing_url}" for s in pack.sources if s["stage"] == "check")


def test_listing_agents_return_the_glance_keys():
    pack, _ = planner.build(_draft(), "x", None, {"max_agents": 6, "max_minutes": 4})
    facts = pack.result_schema["properties"]["findings"]["items"]["properties"]["facts"]
    assert set(facts["properties"]) == {"price", "photo"}
    assert "facts.photo" in next(s for s in pack.sources if s["stage"] == "listing")["task"]
    shop = next(s for s in pack.sources if s["stage"] == "listing")
    assert "price (Price)" in shop["task"] and "url" in shop["task"]


def test_glance_reads_the_agents_own_fields():
    from app.core import glance
    pack, _ = planner.build(_draft(), "x", None, {"max_agents": 6, "max_minutes": 4})
    pack.glance = [{"key": "mileage", "label": "Mileage", "from": "listing", "kind": "text"},
                   {"key": "price", "label": "Price", "from": "listing", "kind": "money"},
                   {"key": "year", "label": "Year", "from": "listing", "kind": "count", "words": ["year"]}]
    pick = {"title": "Shoe A", "url": "https://shop.example/a"}
    found = [{"source": "shop-1", "stage": "listing", "site": "Shop", "url": "https://shop.example/",
              "data": {"findings": [{"subject": "Shoe A", "summary": "x", "url": "https://shop.example/a",
                                     "facts": {"mileage": "45,000 miles", "price": "£14,495", "year": "2019"}}]}}]
    got = {g["key"]: g["value"] for g in glance.glance(pack, pick, found)}
    assert got == {"mileage": "45,000 miles", "price": "£14,495", "year": 2019}


def test_glance_free_text_area_fact():
    from app.core import glance
    assert glance._read({"key": "reliability", "kind": "text"}, "Ok. reliability: Above average; boot 500l") == \
        "Above average"

def test_a_place_they_travel_to_needs_a_travel_lens():
    d = _draft()
    d["persona"]["city"] = "Bath"
    d["dimensions"].append({"id": "club", "label": "Your club", "kind": "place", "hint": "map_pin", "role": "destination",
                            "prompt": "Where do you play?", "why": "Travel matters.", "default": "Bath Padel Club"})
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert pack is None and any("travel time" in e and "{club}" in e for e in errs)
    d["sources"][2]["task"] = "Public transport time from each of {candidates} to {club}"
    d["sources"][2]["per_candidate"] = False
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == []
    travel = next(s for s in pack.sources if "{club}" in s["task"])
    assert travel.get("per_candidate") and "{candidate}" in travel["task"]
    assert [s for s in pack.sources if s["stage"] == "area"][0] is travel        # kept first, trimmed last


def test_no_place_no_travel_lens_needed():
    pack, errs = planner.build(_draft(), "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == []


def test_a_search_area_gets_no_travel_lens():
    d = _draft()
    d["persona"]["city"] = "Bath"
    d["dimensions"].append({"id": "near", "label": "Search near", "kind": "place", "hint": "map_radius",
                            "role": "search_area", "prompt": "Where should we look?", "why": "Local shops."})
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and not any("{near}" in s["task"] for s in pack.sources if s["stage"] == "area")


def test_glance_rows_sharing_a_search_page_url_keep_their_own_facts():
    # real run: two listings with the same search-results url; the second pick got the first one's facts
    from app.core import glance
    pack, _ = planner.build(_draft(), "x", None, {"max_agents": 6, "max_minutes": 4})
    pack.glance = [{"key": "price", "label": "Price", "from": "listing", "kind": "money"},
                   {"key": "year", "label": "Year", "from": "listing", "kind": "text"},
                   {"key": "boot", "label": "Boot space", "from": "area", "lens": "Reviews", "kind": "text"}]
    page = "https://shop.example/search?model=A"
    found = [{"source": "shop-1", "stage": "listing", "site": "Shop", "url": page, "candidate": "Model A",
              "data": {"findings": [
                  {"subject": "2016 Model A EX", "url": page, "facts": {"price": "£10,950", "year": "2016"}},
                  {"subject": "2013 Model A SE", "url": page, "facts": {"price": "£4,000", "year": "2013"}}]}},
             {"source": "reviews-Model A", "stage": "area", "lens": "Reviews", "candidate": "Model A",
              "data": {"findings": [{"subject": "Boot Space", "summary": "A roomy 500-litre boot. Seats split 60:40."}]}}]
    got = {g["key"]: g["value"] for g in glance.glance(pack, {"title": "2013 Model A SE", "url": page}, found)}
    assert got == {"price": "£4,000", "year": "2013", "boot": "A roomy 500-litre boot"}


def test_timing_is_a_when_question_and_text_is_rare():
    d = _draft()
    d["dimensions"].append({"id": "keys", "label": "Timing", "kind": "text", "hint": "text",
                            "prompt": "Roughly when would you like to get the keys?", "why": "Sets the search window."})
    d["dimensions"].append({"id": "notes", "label": "Anything else", "kind": "text", "hint": "text",
                            "prompt": "Anything else we should know?", "why": "Free notes.",
                            "examples": ["Near my parents", "Quiet street", "Room for a dog"]})
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == []
    q = next(q for q in pack.scripted if q["dimension"] == "keys")
    assert q["widget"] == "when" and q["options"] == planner.WHEN_CHOICES
    assert pack.persona["defaults"]["keys"] == "no fixed date"
    d["dimensions"].append({"id": "more", "label": "More notes", "kind": "text", "hint": "text",
                            "prompt": "Tell us more", "why": "More."})
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert pack is None and any("at most one free-text" in e for e in errs)
    d["dimensions"][-1]["options"] = ["Quiet", "Lively"]                        # options given: chips, not text
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and next(q for q in pack.scripted if q["dimension"] == "more")["widget"] == "choice"


def test_text_question_gets_examples():
    d = _draft()
    d["dimensions"].append({"id": "notes", "label": "Anything else", "kind": "text", "hint": "text",
                            "prompt": "Describe your ideal weekend", "why": "Feel."})
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert pack is None and any("example answers" in e for e in errs)
    d["dimensions"][-1]["examples"] = ["Long walks", "Cafes and markets", "Quiet at home", "A very long example answer that goes on"]
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    q = next(q for q in pack.scripted if q["dimension"] == "notes")
    assert errs == [] and q["examples"] == ["Long walks", "Cafes and markets", "Quiet at home"] and q["long"] is True


def _rental():
    d = _draft()
    d["title"] = "Find a flat to rent"
    d["dimensions"] = [
        {"id": "budget", "label": "Monthly rent", "kind": "number", "hint": "slider", "unit": "£", "min": 800,
         "max": 3000, "default": 1500, "prompt": "Top rent?", "why": "We search under it."},
        {"id": "priorities", "label": "What matters most", "kind": "rank", "hint": "points",
         "options": ["Short commute", "Furnished", "Balcony", "Quiet street"], "prompt": "Share 100 points", "why": "Ties."},
        {"id": "deal_breakers", "label": "Must, nice or no", "kind": "text", "hint": "tristate",
         "options": ["Pets allowed", "Ground floor", "Bills included"], "prompt": "Must, nice or no?", "why": "Filters."},
        {"id": "area", "label": "Area", "kind": "choice", "hint": "choice", "options": ["North", "South"],
         "prompt": "Which side?", "why": "Where to look."}]
    d["sources"][2]["task"] = "Is {candidate} well reviewed?"
    d["glance"] = [{"key": "price", "label": "Rent", "from": "listing", "kind": "money"},
                   {"key": "bedrooms", "label": "Bedrooms", "from": "listing", "kind": "count", "words": ["bed"]}]
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [], errs
    return pack


def test_key_facts_follow_the_brief():
    from app.core import engine
    from app.core.intent import Intent, Answer
    pack = _rental()
    i = Intent(pack=pack.name)
    i.apply(Answer(invitation_id="x", dimension="priorities",
                   value={"Short commute": 50, "Furnished": 30, "Balcony": 20, "Quiet street": 0}))
    i.apply(Answer(invitation_id="x", dimension="deal_breakers",
                   value={"must": ["Pets allowed"], "nice": [], "no": ["Ground floor"]}))
    engine.intent_text(pack, i)                                          # what the executor calls at go
    keys = [g["key"] for g in pack.glance]
    assert keys[:5] == ["price", "short_commute", "furnished", "balcony", "pets_allowed"], keys
    shop = next(s for s in pack.sources if s["stage"] == "listing")
    assert "short_commute (Short commute)" in shop["task"] and "pets_allowed (Pets allowed)" in shop["task"]
    assert shop["task"].count("Also put these in facts") == 1
    engine.intent_text(pack, i)                                          # again: nothing doubles up
    assert next(s for s in pack.sources if s["stage"] == "listing")["task"].count("Also put these") == 1
    facts = pack.result_schema["properties"]["findings"]["items"]["properties"]["facts"]["properties"]
    assert {"photo", "short_commute", "pets_allowed"} <= set(facts)


def test_photo_flows_from_a_finding_to_the_card():
    from app.core import glance
    pack = _rental()
    pick = {"title": "Flat A, North Street", "url": "https://shop.example/flat-a"}
    found = [{"source": "shop-1", "stage": "listing", "site": "Lets", "url": "https://shop.example/search",
              "data": {"findings": [{"subject": "Flat A, North Street", "url": "https://shop.example/flat-a",
                                     "facts": {"price": "£1,450 pcm", "photo": "https://img.example/a/1.jpg"}}]}}]
    assert glance.photo(pick, found) == "https://img.example/a/1.jpg"
    assert {g["key"]: g["value"] for g in glance.glance(pack, pick, found)}["price"].startswith("£1,450")


def test_recipes_reach_the_prompt(monkeypatch):
    seen = []

    async def m(system, user, schema, **k):
        seen.append(user)
        return {}
    monkeypatch.setattr(planner, "call_model", m)
    r = {"title": "Find a car", "fields": [{"id": "budget", "label": "Budget", "widget": "budget_band"}],
         "lenses": [{"lens": "Reviews", "url": "https://r.example/", "answered": True},
                    {"lens": "Owners", "url": "https://o.example/", "answered": False}], "glance_filled": ["price"]}
    asyncio.run(planner.plan_journey("a goal", recipes=[r]))
    assert "A past journey like this, Find a car" in seen[0] and "Sites that failed (drop): Owners on https://o.example/" in seen[0]


def test_when_keeps_the_plans_own_chips():
    d = _draft()
    d["dimensions"].append({"id": "trip", "label": "Which weekend", "kind": "choice", "hint": "when",
                            "options": ["This weekend", "Next weekend", "In a month"], "prompt": "When?", "why": "Dates."})
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == []
    assert next(q for q in pack.scripted if q["dimension"] == "trip")["options"] == ["This weekend", "Next weekend", "In a month"]
    assert not any(q["widget"] == "when" for q in planner.build(_draft(), "x", None,
                   {"max_agents": 6, "max_minutes": 4})[0].scripted)                 # no timing asked: none forced


def test_no_send_step_where_contacting_needs_an_account():
    d = _draft()
    d["act"]["kind"] = "request"
    d["sources"][3]["url"] = "https://www.ebay.co.uk/"
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and pack.act["actions"] == []
    d["sources"][3]["url"] = "https://www.dealer.example.co.uk/"
    assert planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})[0].act["actions"][-1]["kind"] == "book"
    d["act"] = {"kind": "open", "calendar": True, "action_title": "", "action_task": "", "message": ""}
    d["sources"][3]["url"] = "https://www.gumtree.com/"
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and pack.act["actions"] == []


def test_open_on_a_site_with_a_public_form_still_offers_the_enquiry():
    d = _draft()
    d["act"] = {"kind": "open", "calendar": False, "action_title": "", "action_task": "", "message": ""}
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    assert errs == [] and pack.act["actions"][-1]["kind"] == "book" and "STOP" in pack.act["actions"][-1]["task"]


def test_no_checkout_for_a_dated_booking():
    d = _draft()
    d["act"] = {"kind": "checkout", "calendar": False, "action_title": "Book {title}", "action_task": "",
                "message": ""}
    pack, errs = planner.build(d, "x", None, {"max_agents": 6, "max_minutes": 4})
    a = pack.act["actions"][-1]
    assert errs == [] and a["kind"] == "book" and a["title"] == "Ask about {title}" and "STOP" in a["task"]
    assert not any(x["kind"] == "checkout" for x in pack.act["actions"])
