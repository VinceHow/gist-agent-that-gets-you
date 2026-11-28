"""Key facts per pick, read from the real recorded findings (no model, no agents)."""
import json
from pathlib import Path

import pytest
from app.core.glance import glance
from app.core.packs import load_pack

REC = Path(__file__).resolve().parents[1] / "docs" / "recorded" / "111515-f70780"


@pytest.fixture(scope="module")
def found():
    F = json.loads(REC.with_suffix(".findings.json").read_text())
    evs = [json.loads(l) for l in REC.with_suffix(".jsonl").read_text().splitlines() if l.strip()]
    cand = {e["data"]["source"]: e["data"].get("candidate") for e in evs if e["type"] == "agent.started"}
    for f in F:
        f["candidate"] = cand.get(f["source"])
    return F


def _g(pick, found):
    return {g["key"]: g for g in glance(load_pack("house"), pick, found)}


def test_lily_close(found):
    g = _g({"title": "Lily Close, Stockport SK3 8QH", "area": "Stockport",
            "url": "https://www.rightmove.co.uk/properties/91991991#/?channel=RES_BUY"}, found)
    assert g["price"]["value"] == "£320,000" and g["garden"]["value"] == "Yes"
    assert g["tenure"]["value"] == "Freehold" and g["commute"]["value"] == 26 and g["bedrooms"]["value"] == 3
    assert g["school"]["value"] == "Good"          # "No Outstanding-rated ... best available is Good"
    assert g["price"]["source"] == "Rightmove" and g["commute"]["source"]


def test_place_comes_from_the_listing_agents_candidate(found):
    g = _g({"title": "Leicester Avenue, Timperley", "area": "Timperley",
            "url": "https://www.rightmove.co.uk/properties/88403052#/?channel=RES_BUY"}, found)
    assert g["commute"]["value"] == 30 and g["school"]["value"] == "Outstanding"   # searched as Altrincham
    assert g["price"]["value"].startswith("£350,000")


def test_unknown_is_none_never_a_guess(found):
    g = _g({"title": "Nowhere Street", "area": "Atlantis", "url": "https://example.invalid/x"}, found)
    assert all(v["value"] is None for v in g.values())


def test_recording_carries_glance():
    evs = [json.loads(l) for l in REC.with_suffix(".jsonl").read_text().splitlines() if l.strip()]
    top = next(e for e in evs if e["type"] == "synthesis")["data"]["top"]
    assert all(len(t.get("glance") or []) == 6 for t in top)


def test_icon_from_pack_or_kind(found):
    g = _g({"title": "Lily Close, Stockport SK3 8QH", "area": "Stockport",
            "url": "https://www.rightmove.co.uk/properties/91991991#/?channel=RES_BUY"}, found)
    specs = {s["key"]: s for s in load_pack("house").glance}
    assert all(g[k]["icon"] == (specs[k].get("icon") or specs[k]["kind"]) for k in g)


def test_photo_from_listing_field_or_link():
    from app.core.glance import photo
    pick = {"title": "Elm Row, Town", "url": "https://example.invalid/l/1"}
    F = [{"stage": "listing", "source": "listings-1", "data": {"findings": [
        {"subject": "Elm Row, Town", "summary": "3 bed", "url": "https://example.invalid/l/1",
         "photo": "https://img.example.invalid/a.jpg"}]}}]
    assert photo(pick, F) == "https://img.example.invalid/a.jpg"
    F[0]["data"]["findings"][0].pop("photo")
    F[0]["data"]["findings"][0]["summary"] = "3 bed, see https://img.example.invalid/b.jpeg?w=800"
    assert photo(pick, F) == "https://img.example.invalid/b.jpeg?w=800"
    assert photo({"title": "Nowhere", "url": "x"}, F) is None
