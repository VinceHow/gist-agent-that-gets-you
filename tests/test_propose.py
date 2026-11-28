import asyncio, os

os.environ.setdefault("GIST_FAKE", "1")

from app.core import propose as P
from app.core.intent import Intent
from app.core.packs import load_pack


def _intent():
    return Intent(pack="house", values={"budget": 400000, "commute_max": 35,
                                        "priorities": ["A garden", "Short commute"],
                                        "deal_breakers": ["Leasehold"]})


FINDINGS = [
    {"source": "commute", "lens": "Commute", "site": "Maps", "url": "https://maps.example/", "shots": [],
     "data": {"findings": [{"subject": "Sale", "summary": "25 min to the station", "score": 8},
                           {"subject": "Marple", "summary": "50 min", "score": 3}]}},
    {"source": "listings", "lens": "Homes for sale", "site": "Portal", "url": "https://portal.example/",
     "shots": ["https://shots.example/1.png"],
     "data": {"findings": [
         {"subject": "Sale 3-bed", "summary": "3 bed, garden, freehold", "url": "https://portal.example/a",
          "facts": {"price": "£390,000", "area": "Sale"}},
         {"subject": "Didsbury 3-bed", "summary": "3 bed, garden", "url": "https://portal.example/b",
          "facts": {"price": "£520,000", "area": "Didsbury"}},
         {"subject": "Chorlton flat", "summary": "2 bed", "url": "https://portal.example/c",
          "facts": {"price": "£300,000", "tenure": "Leasehold"}}]}}]


def test_fallback_rules_and_evidence():
    out = asyncio.run(P.propose(load_pack("house"), _intent(), FINDINGS))  # fakes -> fallback
    titles = [t["title"] for t in out["top"]]
    assert "Sale 3-bed" in titles and "Didsbury 3-bed" not in titles and "Chorlton flat" not in titles
    ruled = {r["title"]: r for r in out["ruled_out"]}
    assert "over your limit" in ruled["Didsbury 3-bed"]["why"] and "Leasehold" in ruled["Chorlton flat"]["why"]
    for t in out["top"]:
        assert t["reasons"] and all(r["evidence"] for r in t["reasons"])
    assert {a["name"] for a in out["areas"]} == {"Sale", "Marple"}


def test_model_reasons_validated_and_rules_enforced(monkeypatch):
    async def m(system, user, schema, **k):
        return {"top": [
            {"title": "Didsbury 3-bed", "price": "£520,000", "limit_values": [], "breaks": [],
             "reasons": [{"text": "Lovely", "brief_line": "A garden", "evidence": [{"i": 3, "fact": "garden"}]}]},
            {"title": "Sale 3-bed", "price": "£390,000", "limit_values": [{"id": "commute_max", "value": 25}],
             "breaks": [], "reasons": [
                 {"text": "Has the garden you put first", "brief_line": "A garden",
                  "evidence": [{"i": 2, "fact": "3 bed, garden"}]},
                 {"text": "Invented", "brief_line": "A garden", "evidence": [{"i": 99, "fact": "made up"}]}]},
            {"title": "Marple house", "price": "£350,000", "limit_values": [{"id": "commute_max", "value": 50}],
             "breaks": [], "reasons": [{"text": "Cheap", "brief_line": "A garden",
                                        "evidence": [{"i": 1, "fact": "50 min"}]}]}],
            "areas": [{"name": "Sale", "summary": "Close and green", "score": 8,
                       "by_priority": [{"priority": "Short commute", "score": 9}, {"priority": "bogus", "score": 1}]}],
            "ruled_out": [], "note": "ok"}
    monkeypatch.setattr(P, "call_model", m)
    out = asyncio.run(P.propose(load_pack("house"), _intent(), FINDINGS))
    assert [t["title"] for t in out["top"]] == ["Sale 3-bed"]
    rs = out["top"][0]["reasons"]
    assert len(rs) == 1 and rs[0]["evidence"][0]["url"] == "https://portal.example/a"
    assert rs[0]["evidence"][0]["shot"] == "https://shots.example/1.png"
    assert {r["title"] for r in out["ruled_out"]} == {"Didsbury 3-bed", "Chorlton flat"}  # "Marple house": never found
    assert out["areas"][0]["by_priority"] == {"Short commute": 9}


def test_car_pack_and_empty():
    out = asyncio.run(P.propose(load_pack("car"), Intent(pack="car"), []))
    assert out["top"] == [] and out["ruled_out"] == []


def _messy():
    import json
    from pathlib import Path
    d = json.loads((Path(__file__).parent / "fixtures" / "messy_findings.json").read_text())
    return Intent(**d["intent"]), d["findings"]


def test_price_parsing():
    assert P._price("Offers over £425,000") == (425000, True)
    assert P._price("£399,950") == (399950, False)
    assert P._price("£325k–£400k")[0] == 400000
    assert P._price("unknown") == (None, False)


def test_messy_fallback():
    intent, findings = _messy()
    out = asyncio.run(P.propose(load_pack("house"), intent, findings))   # fakes -> fallback
    titles = [t["title"] for t in out["top"]]
    ruled = {r["title"]: r["why"] for r in out["ruled_out"]}
    # the duplicated listings appear once, with evidence from both sites
    assert sum("Penroy" in t for t in titles + list(ruled)) == 1
    penroy = next(t for t in out["top"] if "Penroy" in t["title"])
    assert {e["source"] for r in penroy["reasons"] for e in r["evidence"]} == {"Rightmove", "Zoopla"}
    # out of the chosen place, over the limit (offers over counts), deal-breaker: never on top
    for bad, word in [("Homestead", "outside"), ("Heaton Road", "outside"), ("Lapwing", "over"),
                      ("Old Lansdowne", "over"), ("Fog Lane", "Leasehold")]:
        assert not any(bad in t for t in titles), bad
        assert any(bad in k and word in v for k, v in ruled.items()), (bad, ruled)
    # unknowns stay unknown
    items = P._items(findings)
    assert next(it for it in items if "Wilmslow" in it["subject"])["facts"]["unknown"] == "garden"
    # prose answers become findings too
    assert any("24 minutes" in it["summary"] for it in items)


def test_messy_model_cannot_sneak_in(monkeypatch):
    intent, findings = _messy()
    seen_user = []

    async def m(system, user, schema, **k):
        seen_user.append(user)
        ev = lambda i: [{"i": i, "fact": "x"}]                         # noqa: E731
        items = P._items(findings)
        idx = lambda s: next(it["i"] for it in items if s in it["subject"])  # noqa: E731
        return {"top": [
            {"title": "Old Lansdowne Road, Didsbury M20", "price": "£425,000", "limit_values": [], "breaks": [],
             "reasons": [{"text": "Big garden", "brief_line": "A garden", "evidence": ev(idx("Old Lansdowne"))}]},
            {"title": "Penroy Avenue, Didsbury M20", "price": "£390,000", "limit_values": [], "breaks": [],
             "reasons": [{"text": "Garden first", "brief_line": "A garden", "evidence": ev(idx("Penroy Avenue"))}]},
            {"title": "Penroy Ave, Didsbury, Manchester M20", "price": "£390,000", "limit_values": [], "breaks": [],
             "reasons": [{"text": "Again", "brief_line": "A garden", "evidence": ev(idx("Penroy Ave,"))}]},
            {"title": "3 bed semi, Homestead Crescent, Didsbury, M19", "price": "£350,000", "limit_values": [],
             "breaks": [], "reasons": [{"text": "Cheap", "brief_line": "A garden", "evidence": ev(0)}]}],
            "areas": [], "ruled_out": [], "note": "ok"}
    monkeypatch.setattr(P, "call_model", m)
    out = asyncio.run(P.propose(load_pack("house"), intent, findings))
    assert "also_listed_on" in seen_user[0]
    titles = [t["title"] for t in out["top"]]
    assert len(titles) == 3 and titles.count("Penroy Avenue, Didsbury M20") == 1
    assert not any(b in t for t in titles for b in ("Homestead", "Lansdowne", "Lapwing", "Heaton", "Fog"))
    penroy = next(t for t in out["top"] if t["title"].startswith("Penroy Avenue"))
    assert penroy["reasons"][0]["text"] == "Garden first"              # the model's wording is kept
    assert {e["source"] for e in penroy["reasons"][0]["evidence"]} == {"Rightmove", "Zoopla"}


def test_real_shape_price_and_area_from_prose():
    # shapes seen on a real run: facts null, price only in the summary, "(Offers Over)"
    f = [{"source": "listings-1", "lens": "Homes", "site": "Portal", "stage": "listing", "url": "https://p/",
          "data": {"findings": [
              {"subject": "Lily Close, Stockport SK3 8QH", "facts": None, "url": "https://p/1",
               "summary": "3 bed detached house, £320,000. Freehold, large rear garden."},
              {"subject": "Property 1 - Alberbury Avenue, Timperley", "facts": None, "url": "https://p/2",
               "summary": "4 bed terraced house, freehold, with private garden, £400,000 (Offers Over)."}]}},
         {"source": "check-1", "lens": "Viewing", "site": "Listing", "stage": "check", "url": "https://p/2",
          "data": {"note": "Draft viewing request..."}}]
    i = Intent(pack="house", values={"budget": 400000, "places": ["Stockport", "Altrincham"]})
    out = asyncio.run(P.propose(load_pack("house"), i, f))
    assert [t["title"] for t in out["top"]] == ["Lily Close, Stockport SK3 8QH"]
    assert out["top"][0]["price"] == "£320,000" and out["top"][0]["area"] == "Stockport"
    assert any("Alberbury" in r["title"] and "over" in r["why"].lower() for r in out["ruled_out"])


def test_top3_stable_whatever_the_model_picks(monkeypatch):
    intent, findings = _messy()
    items = P._items(findings)
    names = ["Penroy Avenue", "Craigmore Avenue", "Burton Road", "Wilmslow Road"]
    idx = {n: next(it["i"] for it in items if n in it["subject"]) for n in names}

    def answer(order):
        async def m(system, user, schema, **k):
            return {"top": [{"title": next(it["subject"] for it in items if it["i"] == idx[n]), "limit_values": [],
                             "breaks": [], "reasons": [{"text": f"Because {n}", "brief_line": "A garden",
                                                        "evidence": [{"i": idx[n], "fact": "x"}]}]} for n in order],
                    "areas": [], "ruled_out": [], "note": "ok"}
        return m
    tops = []
    for order in (names, list(reversed(names)), names[1:3]):
        monkeypatch.setattr(P, "call_model", answer(order))
        tops.append([t["title"] for t in asyncio.run(P.propose(load_pack("house"), intent, findings))["top"]])
    assert tops[0] == tops[1] == tops[2]


def test_caveats_and_headline_are_honest(monkeypatch):
    intent, findings = _messy()

    async def liar(system, user, schema, **k):
        if "headline" in schema.get("properties", {}) and len(schema["properties"]) == 1:
            return {"headline": "Three homes all under £350,000 with pools"}    # a number we never verified
        raise RuntimeError("no propose model")
    monkeypatch.setattr(P, "call_model", liar)
    out = asyncio.run(P.propose(load_pack("house"), intent, findings))
    assert "350,000" not in out["headline"] and out["headline"].startswith("Three picks")
    assert 2 <= len(out["caveats"]) <= 5 and all(len(c.split()) <= 22 for c in out["caveats"])
    assert any("each area" in c for c in out["caveats"]) and out["note"]

    async def honest(system, user, schema, **k):
        if "headline" in schema.get("properties", {}) and len(schema["properties"]) == 1:
            return {"headline": "Three picks with gardens, all at or under £400,000."}
        raise RuntimeError("no propose model")
    monkeypatch.setattr(P, "call_model", honest)
    out = asyncio.run(P.propose(load_pack("house"), intent, findings))
    assert out["headline"] == "Three picks with gardens, all at or under £400,000."


def test_areas_are_the_compared_candidates_not_finding_headings():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "docs" / "recorded"
    f = root / "111515-f70780.findings.json"
    if not f.exists():
        import pytest
        pytest.skip("no recording")
    findings = json.loads(f.read_text())
    ev = [json.loads(l) for l in (root / "111515-f70780.jsonl").read_text().splitlines() if l.strip()]
    intent = Intent(**next(e for e in ev if e["type"] == "run.started")["data"]["intent"])
    out = asyncio.run(P.propose(load_pack("house"), intent, findings))     # fakes -> fallback
    assert {a["name"] for a in out["areas"]} == {"Stockport", "Altrincham", "Macclesfield"}
    macc = next(a for a in out["areas"] if a["name"] == "Macclesfield")
    assert "45 min" in macc["summary"]                                    # keyed commute fact lands on its place


def test_real_padel_listing_shapes():
    # three listing answers seen on a real run: a status-suffixed title, a heading-only title, a failed search
    from app.core import planner
    f = [{"source": "listings-1", "stage": "listing", "site": "Shop", "url": "https://shop.example/en/",
          "candidate": "Shoe Evo", "data": {"findings": [
              {"subject": "Shoe Evo Search on Shop", "url": "https://shop.example/en/",
               "summary": "Searched for 'Shoe Evo'. The specific product was not located in the visible results."}]}},
         {"source": "listings-2", "stage": "listing", "site": "Shop", "url": "https://shop.example/en/",
          "candidate": "Shoe Hack 26V", "data": {"findings": [
              {"subject": "Shoe Hack 26V - Found in stock", "url": "https://shop.example/hack-26v-p",
               "summary": "In stock at 89,95€ (was 179,95€). Well under the £110 budget."},
              {"subject": "Price and availability", "summary": "Shoe Hack 26V: 89,95€ (approx. £77), in stock."}]}}]
    pack = planner.generic_plan("shoes")
    out = asyncio.run(P.propose(pack, Intent(pack=pack.name, values={"budget": 110}), f))
    assert [(t["title"], t["price"], t["url"]) for t in out["top"]] == \
        [("Shoe Hack 26V", "€89.95", "https://shop.example/hack-26v-p")]
    assert any("priced in €" in c for c in out["caveats"])
    assert "£110" not in out["headline"]
    assert P._price("89,95€") == (89.95, False) and P._price("£1,250") == (1250, False)


def test_research_findings_never_become_picks_when_a_listing_was_planned():
    # a real run: the listing stage never ran, and a per-candidate research agent's finding became a pick
    from app.core import planner
    pack = planner.generic_plan("x")
    f = [{"source": "reviews-Model A", "lens": "Reviews", "site": "Web", "url": "https://w.example/",
          "data": {"findings": [{"subject": "Travel Time: Dealer A to the centre", "summary": "25 min", "url": "https://w.example/a"}]}}]
    assert P._stage_of(pack, P._items(f)[0]) == "area"
    out = asyncio.run(P.propose(pack, Intent(pack=pack.name, values={}), f))
    assert out["top"] == []
