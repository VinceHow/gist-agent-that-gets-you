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


@pytest.mark.parametrize("name,count", [("house", 7), ("car", 3)])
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
