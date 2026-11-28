"""Real check of the grounded survey on a recorded scout. Spends model credit: runs only with GIST_REAL=1."""
import asyncio, json, os, time
from pathlib import Path

import pytest

from app.core import engine
from app.core.packs import load_pack

REC = Path(os.environ.get("GIST_RECORDED") or Path(__file__).resolve().parents[1] / "docs" / "recorded")
pytestmark = pytest.mark.skipif(os.environ.get("GIST_REAL") != "1", reason="real run: set GIST_REAL=1")


def _events(p: Path):
    text = p.read_text()
    try:
        data = json.loads(text)
        return data.get("events", [data]) if isinstance(data, dict) else data
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]


def _recorded_scout():
    for p in sorted(REC.glob("*.json*"), key=lambda p: p.stat().st_mtime, reverse=True) if REC.exists() else []:
        try:
            evs = _events(p)
        except Exception:
            continue
        for ev in evs if isinstance(evs, list) else []:
            if isinstance(ev, dict) and ev.get("type") == "scout.done":
                return p, ev.get("data") or {}
    return None, None


def test_survey_on_recorded_scout(monkeypatch):
    monkeypatch.delenv("GIST_FAKE", raising=False)
    path, scout = _recorded_scout()
    if not scout:
        pytest.skip("no recorded scout.done in docs/recorded yet")
    pack = load_pack(os.environ.get("GIST_PACK", "house"))
    t = time.time()
    s = asyncio.run(engine.make_survey(pack, pack.persona.get("opening", pack.goal), scout))
    dt = time.time() - t
    print(f"\n{path.name}: {dt:.1f}s, {len(s['questions'])} questions, {len(s['grounded_in'])} facts cited")
    for q in s["questions"]:
        print(" -", q["dimension"], q["widget"], "|", q["prompt"], "|", q["why"])
    assert dt < engine.SURVEY_TIMEOUT + 2
    assert len(s["questions"]) == len(pack.scripted)
    assert s["grounded_in"], "model fell back: no facts cited"
    urls = {f.get("url") for f in scout.get("facts") or []}
    assert all(g["url"] in urls for g in s["grounded_in"])
