import asyncio, os

os.environ.setdefault("GIST_FAKE", "1")

from app.core import checkin
from app.core.intent import Intent
from app.core.packs import load_pack


def _intent():
    return Intent(pack="house", values={"budget": 400000, "commute_max": 35})


def test_fake_gives_no_checkin():
    assert asyncio.run(checkin.find_conflict(load_pack("house"), _intent(), [{"x": 1}])) is None


def test_conflict_shape(monkeypatch):
    async def m(system, user, schema, **k):
        assert "400,000" in user and "found" in user
        return {"conflict": True, "question": "Nothing under the limit is within 35 minutes. Which gives?",
                "options": ["Stretch the money", "Accept 50 minutes", "Stretch the money", "Keep looking"]}
    monkeypatch.setattr(checkin, "call_model", m)
    out = asyncio.run(checkin.find_conflict(load_pack("house"), _intent(), {"a": [1]}))
    assert out == {"question": "Nothing under the limit is within 35 minutes. Which gives?",
                   "options": ["Stretch the money", "Accept 50 minutes", "Keep looking"]}


def test_no_conflict_or_error(monkeypatch):
    async def none(*a, **k):
        return {"conflict": False, "question": "", "options": []}

    async def boom(*a, **k):
        raise RuntimeError("down")
    for f in (none, boom):
        monkeypatch.setattr(checkin, "call_model", f)
        assert asyncio.run(checkin.find_conflict(load_pack("car"), Intent(pack="car"), [])) is None


def test_hard_limit_fires_without_model(monkeypatch):
    async def never(*a, **k):
        raise AssertionError("model should not be needed")
    monkeypatch.setattr(checkin, "call_model", never)
    f = [{"source": "commute", "data": {"findings": [
        {"subject": "Sale", "summary": "25 min tram", "facts": {"minutes": 25}},
        {"subject": "Macclesfield", "summary": "45 min train", "facts": {"minutes": 45}}]}}]
    out = asyncio.run(checkin.find_conflict(load_pack("house"), _intent(), f))
    assert out["question"] == "Macclesfield is 45 min, over your 35 min limit. Drop it, or stretch?"
    assert out["options"] == ["Drop Macclesfield", "Stretch to 45 min", "Keep it but rank it lower"]
    assert out["clash"]["limit"] == "35 min" and out["clash"]["found"] == "45 min"
    assert out["clash"]["candidate"] == "Macclesfield"
    assert len(out["consequences"]) == 3 and "Macclesfield" in out["consequences"][0]
    assert "45 min" in out["consequences"][1]
    assert out["evidence"]["text"] == "Macclesfield: 45 min train"


def test_hard_limit_from_text_only_and_money_rule():
    p = load_pack("house")
    f = {"findings": [{"subject": "Marple", "summary": "About 50 minutes door to desk"}]}
    assert "Marple is 50 min" in checkin.limit_conflict(p, _intent(), f)["question"]
    one_over = [{"data": {"findings": [{"subject": "A", "summary": "3 bed", "facts": {"price": "£520,000"}},
                                       {"subject": "B", "summary": "3 bed", "facts": {"price": "£390,000"}}]}}]
    assert checkin.limit_conflict(p, Intent(pack="house", values={"budget": 400000}), one_over) is None
    all_over = [{"data": {"findings": [{"subject": "A", "summary": "3 bed for £520,000"},
                                       {"subject": "B", "summary": "3 bed for £450k"}]}}]
    assert "£520,000" in checkin.limit_conflict(p, Intent(pack="house", values={"budget": 400000}), all_over)["question"]
    assert checkin.limit_conflict(p, _intent(), [{"data": {"findings": [{"subject": "Sale", "summary": "25 min"}]}}]) is None


def test_money_facts_all_over():
    p = load_pack("house")
    f = [{"data": {"findings": [{"subject": "A", "facts": {"price": "£520,000"}},
                                {"subject": "B", "facts": {"price": "£450,000"}}]}}]
    assert "A is £520,000" in checkin.limit_conflict(p, Intent(pack="house", values={"budget": 400000}), f)["question"]


def test_keyed_facts_name_the_candidate():
    # shape seen on a real run: one finding whose facts are keyed by candidate name
    f = [{"data": {"findings": [{"subject": "Public Transport Journey Times (8am)", "summary": "...",
                                 "facts": {"Stockport": "26 min - Train", "Altrincham": "30 min - Tram",
                                           "Macclesfield": "45 min - Train"}}]}}]
    out = checkin.limit_conflict(load_pack("house"), _intent(), f)
    assert out["question"].startswith("Macclesfield is 45 min") and out["options"][0] == "Drop Macclesfield"


def test_evidence_names_the_agent_and_site():
    rows = [{"subject": "Macclesfield", "summary": "Journey times: 45 min - Train", "_source": "commute",
             "_site": "Google Maps directions", "_lens": "Commute", "url": "https://maps.example/x"}]
    ev = checkin.limit_conflict(load_pack("house"), _intent(), rows)["evidence"]
    assert ev == {"source": "commute", "site": "Google Maps directions", "lens": "Commute",
                  "text": "Macclesfield: Journey times: 45 min - Train", "url": "https://maps.example/x"}


def test_keyed_facts_evidence_quotes_the_line():
    f = [{"data": {"findings": [{"subject": "Journey times", "facts": {"Stockport": "26 min - Train",
                                                                     "Macclesfield": "45 min - Train"}}]}}]
    out = checkin.limit_conflict(load_pack("house"), _intent(), f)
    assert out["evidence"]["text"] == "Macclesfield: 45 min - Train"


def test_model_consequences_and_evidence_optional(monkeypatch):
    async def m(system, user, schema, **k):
        return {"conflict": True, "question": "Nothing under the limit is within 35 minutes. Which gives?",
                "options": ["Stretch the money", "Accept 50 minutes"],
                "consequences": ["We look up to 450k", "We allow longer trips"],
                "evidence": "Rightmove: cheapest within 35 min is 470k"}
    monkeypatch.setattr(checkin, "call_model", m)
    out = asyncio.run(checkin.find_conflict(load_pack("house"), _intent(), {"a": [1]}))
    assert out["consequences"] == ["We look up to 450k", "We allow longer trips"]
    assert out["evidence"] == {"text": "Rightmove: cheapest within 35 min is 470k"}

    async def short(system, user, schema, **k):     # a consequence missing: none are shown, not a misaligned set
        return {"conflict": True, "question": "Nothing under the limit is within 35 minutes. Which gives?",
                "options": ["Stretch the money", "Accept 50 minutes"], "consequences": ["Only one"]}
    monkeypatch.setattr(checkin, "call_model", short)
    out = asyncio.run(checkin.find_conflict(load_pack("house"), _intent(), {"a": [1]}))
    assert "consequences" not in out and "evidence" not in out


def test_ask_event_carries_the_extras():
    from app.core.executor import _ask_extras, _rows_for_check
    c = checkin.limit_conflict(load_pack("house"), _intent(), _rows_for_check([
        {"subject": "Journey times", "facts": {"Stockport": "26 min", "Macclesfield": "45 min"},
         "_source": "commute", "_site": "Google Maps directions", "_lens": "Commute"}]))
    d = _ask_extras(c, c["options"])
    assert d["recommended"] == 0 and d["evidence"]["source"] == "commute"
    assert d["clash"]["found"] == "45 min" and len(d["consequences"]) == 3
    assert set(_ask_extras({"question": "Which?"}, ["A", "B"])) == {"question", "options", "recommended"}
