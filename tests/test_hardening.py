"""Hold up on goals and sites we have never seen: odd agent answers, failing sites, empty results, odd prices,
unfilled placeholders, slow planning. Fakes only."""
import asyncio, json, os, re, time
from dataclasses import replace
os.environ["GIST_FAKE"] = "1"

import pytest
from app.core import act, executor, fakes, holo, planner
from app.core.events import log_event, new_run, read_events
from app.core.intent import Intent
from app.core.packs import load_pack
from app.core.propose import _price, fallback_propose, propose


class _Scripted:
    """A fake agent that plays a script: answer data, an error, an exception, or a hang."""
    def __init__(self, sid, schema, script):
        self.source_id, self.schema, self.script, self.view_url = sid, schema, script, None

    async def events(self):
        for ev in self.script(self.source_id, self.schema):
            if ev == "hang":
                await asyncio.sleep(3600)
            if isinstance(ev, Exception):
                raise ev
            yield ev

    async def reply(self, text):
        pass

    async def cancel(self):
        pass


def _ok(sid, schema):
    return [{"kind": "answer", "data": fakes._fill(schema)}]


def _listing(sid):
    return sid.startswith("listings")


def _run(monkeypatch, script, pack="house"):
    async def start(sid, agent, task, schema, **k):
        return _Scripted(sid, schema, script)
    monkeypatch.setattr(holo, "start", start)
    p = load_pack(pack)
    run = new_run()
    asyncio.run(asyncio.wait_for(executor.run_plan(run, p, Intent(pack=p.name)), 30))
    return run, read_events(run)


def _shown(evs) -> str:
    """Everything the page could show from a run, as one string."""
    return json.dumps([e["data"] for e in evs if e["type"] in ("agent.error", "agent.step", "synthesis")])


# ---------- odd answers never stop the run ----------

@pytest.mark.parametrize("data", [
    [{"subject": "a list, not an object", "summary": "x"}],
    "plain prose, no JSON at all",
    None,
    {"findings": None, "note": None},
    {"findings": "one string"},
    {"findings": ["a", None, 3, {"subject": None, "summary": None}]},
    {"findings": [{"subject": "Thing", "summary": "ok", "facts": "price £3, in stock", "url": None}]},
])
def test_odd_answers_still_finish_the_run(monkeypatch, data):
    run, evs = _run(monkeypatch, lambda sid, sc: [{"kind": "answer", "data": data}])
    types = [e["type"] for e in evs]
    assert types[-1] == "run.done" and "synthesis" in types
    for e in evs:
        if e["type"] == "agent.answer":
            d = e["data"]["data"]
            assert isinstance(d, dict) and isinstance(d["findings"], list)
            assert all(isinstance(f, dict) for f in d["findings"])
            assert "null" not in json.dumps(d)


def test_clean_answer_shapes():
    c = executor.clean_answer
    assert c(None) == {"findings": []}
    assert c([{"subject": "a"}])["findings"] == [{"subject": "a"}]
    assert c("just words")["findings"][0]["summary"] == "just words"
    f = c({"findings": [{"subject": "A", "facts": {"price": {"amount": 5, "currency": "GBP"},
                                                    "sizes": [8, 9], "photo": None}}]})["findings"][0]
    assert f["facts"] == {"price": "5 GBP", "sizes": "8, 9"}
    f = c({"findings": [{"subject": "A", "summary": "nice", "facts": "£3 each"}]})["findings"][0]
    assert "facts" not in f and f["summary"] == "nice £3 each"


# ---------- sites that fail: an honest end, never invented picks ----------

@pytest.mark.parametrize("err,line", [("Login required: 401 Unauthorized", "wants a login"),
                                      ("Access denied (403) Cloudflare", "turned our agent away")])
def test_failing_sites_end_honestly(monkeypatch, err, line):
    run, evs = _run(monkeypatch, lambda sid, sc: [{"kind": "error", "error": err}])
    errors = [e["data"]["error"] for e in evs if e["type"] == "agent.error"]
    assert errors and all(line in x for x in errors)
    assert not any(re.search(r"40[13]|Cloudflare|Unauthorized", x) for x in errors)
    syn = [e["data"] for e in evs if e["type"] == "synthesis"][-1]
    assert syn["top"] == [] and "no picks" in syn["headline"]
    assert evs[-1]["type"] == "run.done"


def test_agents_that_raise_or_never_start(monkeypatch):
    run, evs = _run(monkeypatch, lambda sid, sc: [RuntimeError('boom {"x": null}')])
    assert evs[-1]["type"] == "run.done"
    assert "boom" not in _shown(evs) and "RuntimeError" not in _shown(evs)

    async def start(*a, **k):
        raise RuntimeError("HAI 500")
    monkeypatch.setattr(holo, "start", start)
    run = new_run()
    asyncio.run(executor.run_plan(run, load_pack("house"), Intent(pack="house")))
    evs = read_events(run)
    assert evs[-1]["type"] == "run.done" and [e for e in evs if e["type"] == "synthesis"][-1]["data"]["top"] == []


def test_hanging_agents_never_hang_the_run(monkeypatch):
    monkeypatch.setattr(executor, "MAX_MINUTES", 0.1)
    monkeypatch.setattr(executor, "FORCE_GRACE", 0.5)
    t = time.monotonic()
    run, evs = _run(monkeypatch, lambda sid, sc: ["hang"])
    assert time.monotonic() - t < 20 and evs[-1]["type"] == "run.done"
    assert any("out of time" in e["data"]["error"].lower() or "ran out of time" in e["data"]["error"].lower()
               for e in evs if e["type"] == "agent.error")


def test_no_listings_means_no_picks_from_research(monkeypatch):
    """The marketplace found nothing: research findings (areas, reviews) are never passed off as picks."""
    run, evs = _run(monkeypatch, lambda sid, sc: [{"kind": "answer", "data": {"findings": [], "note": "No results"}}]
                    if _listing(sid) else _ok(sid, sc))
    syn = [e["data"] for e in evs if e["type"] == "synthesis"][-1]
    assert syn["top"] == [] and syn["headline"]


# ---------- odd prices ----------

def test_prices_in_other_formats():
    assert _price("1.299,00 €")[0] == 1299 and _price("€1.299")[0] == 1299 and _price("12.500,50 EUR")[0] == 12500.5
    assert _price("£9.99")[0] == 9.99 and _price("1.5 miles")[0] == 1.5 and _price("£1.2m")[0] == 1_200_000
    assert _price("89,95€")[0] == 89.95 and _price("£425,000")[0] == 425_000 and _price("POA")[0] is None


def test_odd_prices_never_show_as_code():
    pack = load_pack("house")
    rows = [{"subject": f"Item {i}", "summary": "nice", "url": f"https://ex.com/{i}", "facts": {"price": p}}
            for i, p in enumerate([{"amount": 5, "currency": "GBP"}, [1, 2], None, "POA"])]
    data = executor.clean_answer({"findings": rows})
    found = [{"source": "listings-1", "stage": "listing", "site": "Site", "url": "", "data": data}]
    for t in fallback_propose(pack, Intent(pack="house"), found)["top"]:
        assert not re.search(r"[{}\[\]]|None", t["price"]), t["price"]


# ---------- the act stage with 0, 1 or 2 picks ----------

def _act_run(pack, top):
    run = new_run()
    assert act.prepare(run, pack, Intent(pack=pack.name, values={"days_a_week": 3}))
    log_event(run, "synthesis", {"top": top, "areas": [], "note": ""})
    log_event(run, "run.done", {"stats": {}})
    return run


@pytest.mark.parametrize("n", [0, 1, 2])
def test_act_handles_zero_one_two_picks(n):
    pack = load_pack("house")
    top = [{"title": f"Pick {i}", "url": f"https://example.invalid/{i}"} for i in range(1, n + 1)]
    run = _act_run(pack, top)
    acts = act.propose(run)
    per_pick = [a for a in acts if a["kind"] != "calendar"]
    assert len(per_pick) == n
    types = [e["type"] for e in read_events(run)]
    if not acts:
        assert "act.closed" in types and act.ACTS[run].closed      # the stream ends: nothing waits forever


def test_act_with_no_actions_at_all_closes():
    pack = replace(load_pack("house"), act={"actions": [{"id": "book", "kind": "book", "per_pick": True,
                                                         "title": "Ask: {title}", "task": "x STOP", "message": ""}]})
    run = _act_run(pack, [{"title": "No link", "url": ""}])
    assert act.propose(run) == [] and read_events(run)[-1]["type"] == "act.closed"


def test_planned_message_is_filled_from_the_answers():
    from app.core.packs import Dimension
    pack = load_pack("house")
    pack = replace(pack, dimensions=pack.dimensions + [Dimension(id="days_a_week", label="Days", kind="number",
                                                                  hint="stepper", unit="days")],
                   act={"actions": [{"id": "book", "kind": "book", "per_pick": True,
                                     "title": "Ask {title} about {days_a_week} {nothing_fills_this}",
                                     "task": "Open {url}. STOP before send.",
                                     "message": "Hello, I need help about {days_a_week} a week, from {unknown}. "
                                                "Thanks, {contact_name}"}]})
    run = _act_run(pack, [{"title": "Sunny Care", "url": "https://example.invalid/1"}])
    st = act.ACTS[run]
    [a] = [x for x in act.propose(run)]
    assert a["title"] == "Ask Sunny Care about 3 days"
    words = act.book_words(st, st.actions[a["id"]], {"contact_name": "Sam"}, "")
    assert words["message"] == "Hello, I need help about 3 days a week, from. Thanks, Sam"
    assert "{" not in words["message"] and "3 days" in words["message"]


def test_pick_without_a_title_gets_a_plain_one():
    pack = load_pack("house")
    run = _act_run(pack, [{"url": "https://example.invalid/1"}])
    titles = [a["title"] for a in act.propose(run) if a["kind"] != "calendar"]
    assert titles and not any("{" in t for t in titles)


# ---------- the planner on goals with no next step, and when it is slow ----------

def _raw_plan(kind):
    return {
        "title": "Weekend walk", "goal": "a walk", "role": "someone", "persona": {"situation": "you", "opening": "x",
                                                                                 "city": "London"},
        "dimensions": [
            {"id": "distance", "label": "Distance", "kind": "number", "hint": "slider", "min": 5, "max": 30,
             "default": 12, "unit": "km", "prompt": "How far?", "why": "x"},
            {"id": "pace", "label": "Pace", "kind": "choice", "hint": "choice", "options": ["Easy", "Steady", "Fast"],
             "default": "Easy", "prompt": "Pace?", "why": "x"},
            {"id": "views", "label": "Views or woods", "kind": "choice", "hint": "this_or_that",
             "options": ["Views", "Woods"], "prompt": "Which?", "why": "x"},
            {"id": "no_gos", "label": "No-gos", "kind": "text", "hint": "toggle_set", "options": ["Mud", "Crowds"],
             "prompt": "Any no-gos?", "why": "x"}],
        "candidates": {"label": "walk", "seed": ["Box Hill", "Seven Sisters"]},
        "sources": [{"id": "s", "stage": "scout", "lens": "Look", "name": "Web", "url": "https://www.bing.com/",
                     "task": "Find walks for {goal}"},
                    {"id": "r", "stage": "area", "lens": "Routes", "name": "Routes", "url": "https://www.example.com/",
                     "per_candidate": True, "task": "Check {candidate}"},
                    {"id": "l", "stage": "listing", "lens": "Trails", "name": "Trails",
                     "url": "https://www.example.org/", "task": "Find routes near {candidate}"}],
        "synthesis": "rank", "guardrails": ["buy anything"], "glance": [],
        "act": {"kind": kind, "calendar": False, "action_title": "", "action_task": "", "message": ""}}


def test_a_goal_with_no_next_step_plans_no_action():
    pack, errs = planner.build(_raw_plan("none"), "a weekend walk", None, planner.DEFAULT_BUDGET)
    assert not errs and pack.act == {"actions": []}
    assert not act.prepare(new_run(), pack, Intent(pack=pack.name))      # the run ends at run.done


def test_slow_planning_falls_back_in_time(monkeypatch):
    """Two slow tries must not outlast the session's wait, or it swaps in a written journey for another goal."""
    calls = []

    async def slow(*a, timeout=60, **k):
        calls.append(timeout)
        await asyncio.sleep(timeout + 1)
    monkeypatch.setattr(planner, "call_model", slow)
    monkeypatch.setattr(planner, "PLAN_TOTAL", 1.0)
    monkeypatch.setattr(planner, "PLAN_TIMEOUT", 0.6)
    monkeypatch.setattr(planner, "MIN_TRY", 0.2)
    monkeypatch.delenv("GIST_FAKE", raising=False)
    t = time.monotonic()
    try:
        pack = asyncio.run(planner.plan_journey("a plumber for a leaking tap"))
    finally:
        os.environ["GIST_FAKE"] = "1"
    assert time.monotonic() - t < 3 and pack.planned is False and pack.name.startswith("plan_generic")


def test_price_read_from_prose_has_no_trailing_comma():
    from app.core.propose import _text_price
    assert _text_price("price £3, in stock") == "£3" and _text_price("£1,200 a month") == "£1,200"


def test_error_lines_match_whole_words_only():
    p = executor._plain_error
    for raw in ("element not found near bottom of page", "both tabs closed", "https://robotshop.com/x",
                "catalogindex missing"):
        assert "turned our agent away" not in p(raw, "x") and "wants a login" not in p(raw, "x"), raw
    assert "wants a login" in p("Please log in to continue", "x")
    assert "turned our agent away" in p("Are you a bot?", "x")


def test_research_only_plan_still_gets_a_shortlist(monkeypatch):
    """A plan with no marketplace (a route, advice) ranks its research instead of ending empty."""
    pack = load_pack("house")
    pack = replace(pack, sources=[s for s in pack.sources if s.get("stage") not in ("listing", "check")])
    async def start(sid, agent, task, schema, **k):
        return _Scripted(sid, schema, lambda s, sc: [{"kind": "answer", "data": {"findings": [
            {"subject": "Option A", "summary": "Option A, £100, well reviewed", "url": "https://ex.com/a"}]}}])
    monkeypatch.setattr(holo, "start", start)
    run = new_run()
    asyncio.run(executor.run_plan(run, pack, Intent(pack=pack.name)))
    syn = [e["data"] for e in read_events(run) if e["type"] == "synthesis"][-1]
    assert syn["top"]


# ---------- from a live run: the brief, picks that miss the brief, photos ----------

def _shoe_pack(given=None):
    from app.core.packs import Dimension
    p = load_pack("car")
    dims = [Dimension(id="budget", label="Budget", kind="number", hint="budget_band", unit="£", min=40, max=250),
            Dimension(id="shoe_size", label="Shoe size (UK)", kind="number", hint="stepper", unit="UK", min=3, max=14),
            Dimension(id="width", label="Width", kind="choice", hint="choice",
                      options=["Standard", "Wide (2E)", "Extra wide (4E)"]),
            Dimension(id="priorities", label="What matters most", kind="rank", hint="points",
                      options=["Grip", "Cushioning", "Durability", "Weight"])]
    return replace(p, dimensions=dims, persona={**p.persona, "given": given or {}}, glance=[])


def _shoe_intent(points):
    return Intent(pack="x", values={"budget": 120, "shoe_size": 9, "width": "Wide (2E)", "priorities": points},
                  answers=[{"invitation_id": "q-budget", "dimension": "budget", "value": 120}])


def test_brief_plays_back_exact_needs_and_unweighted_points():
    from app.core.engine import derive
    pack = _shoe_pack()
    it = derive(pack, _shoe_intent({"Grip": 25, "Cushioning": 25, "Durability": 25, "Weight": 25}))
    assert "Budget: no more than £120" in it.deal_breakers                     # money is a ceiling
    assert "Shoe size (UK): 9 UK" in it.deal_breakers                          # a size is not
    assert not any("no more than 9" in b for b in it.deal_breakers)
    assert "Width: Wide (2E)" in it.deal_breakers                              # a 3-way choice is on the brief
    assert it.priorities == []                                                 # no points spent: none claimed
    it = derive(pack, _shoe_intent({"Grip": 60, "Cushioning": 40, "Durability": 0, "Weight": 0}))
    assert it.priorities == ["Grip", "Cushioning"]


def test_a_size_from_the_goal_is_said_once_not_a_ceiling():
    from app.core.engine import derive, given_lines
    pack = _shoe_pack(given={"shoe_size": 9})
    it = derive(pack, _shoe_intent({"Grip": 100}))
    assert "Shoe size (UK): 9 UK" in given_lines(pack)
    assert not any(b.startswith("Shoe size") for b in it.deal_breakers)


def test_a_size_is_never_a_price_limit_in_ranking():
    from app.core.propose import _limits
    pack = _shoe_pack()
    assert [l["id"] for l in _limits(pack, _shoe_intent({"Grip": 100}))] == ["budget"]


def _pick(title, glance):
    return {"title": title, "url": f"https://ex.com/{title}", "glance": glance}


def test_a_pick_that_misses_the_brief_leaves_the_shortlist():
    pack = _shoe_pack()
    synth = {"top": [_pick("Narrow One", [{"key": "in_size", "label": "In your size", "kind": "yesno", "value": False}]),
                     _pick("Wide One", [{"key": "wide_fit", "label": "Wide fit", "kind": "yesno", "value": True}]),
                     _pick("Std Width", [{"key": "wide_fit", "label": "Wide fit", "kind": "yesno", "value": "No"}])],
             "ruled_out": [], "headline": "Three picks that pass every hard limit you set."}
    out = executor.enforce_brief(pack, _shoe_intent({"Grip": 100}), synth)
    assert [t["title"] for t in out["top"]] == ["Wide One"]
    assert {r["title"]: r["why"] for r in out["ruled_out"]} == {"Narrow One": "In your size: No",
                                                                "Std Width": "Wide fit: No"}
    assert out["headline"].startswith("Only one fits everything you asked for")


def test_an_unrelated_no_never_rules_a_pick_out():
    pack = _shoe_pack()
    synth = {"top": [_pick("A", [{"key": "gift_wrap", "label": "Gift wrap", "kind": "yesno", "value": False},
                                 {"key": "in_size", "label": "In your size", "kind": "yesno", "value": None}])]}
    assert len(executor.enforce_brief(pack, _shoe_intent({"Grip": 100}), synth)["top"]) == 1


def test_only_photos_that_load_are_used(monkeypatch):
    from app import photos
    async def fetch(u, timeout=15):
        return (b"\x89PNG\r\n\x1a\n", "image/png") if u.endswith("good.png") else None
    monkeypatch.setattr(photos, "fetch", fetch)
    monkeypatch.setattr(executor, "CHECK_PHOTOS", True)
    synth = {"top": [{"title": "A", "photo": "https://shop.example/good.png", "facts": {"photo": "https://shop.example/good.png"}},
                     {"title": "B", "photo": "https://shop.example/404.jpg", "facts": {"photo": "https://shop.example/404.jpg"}},
                     {"title": "C", "photo": "not a url"}]}
    out = asyncio.run(executor.check_photos(synth))["top"]
    assert out[0]["photo"].endswith("good.png") and "photo" not in out[1] and "photo" not in out[1]["facts"]
    assert "photo" not in out[2]
