"""The first look's agent cards: frames reach them when the agent has a screen, and they end in an honest state."""
import asyncio
from pathlib import Path

from app.core import executor
from app.core.events import new_run, read_events
from app.sessions import scout_pack

MASCOT = (Path(__file__).resolve().parents[1] / "web" / "mascot.js").read_text()


def test_scout_steps_carry_frames_when_the_agent_has_them(monkeypatch):
    monkeypatch.setenv("GIST_FAKE_SHOTS", "1")
    run = new_run()
    asyncio.run(executor.run_scout(run, scout_pack("a quiet weekend away"), "a quiet weekend away"))
    steps = [e["data"] for e in read_events(run) if e["type"] == "agent.step"]
    assert steps and all(s["shot"].startswith("data:image/svg+xml,") for s in steps)
    assert {s["source"] for s in steps} == {"scout-options", "scout-costs"}


def test_scout_steps_without_frames_carry_none():
    run = new_run()
    asyncio.run(executor.run_scout(run, scout_pack("a quiet weekend away"), "a quiet weekend away"))
    assert not any("shot" in e["data"] for e in read_events(run) if e["type"] == "agent.step")


def test_card_keeps_repainting_until_it_leaves_the_page():
    # A card is built before it is added to the page; its first paint must not stop the repaint timer.
    assert "if (!b.isConnected) { if (placed) clearInterval(t); return; }" in MASCOT
    assert "if (!b.isConnected) { clearInterval(t); return; }" not in MASCOT


def test_live_only_while_the_agent_works_and_finished_cards_say_so():
    assert "const running = state === 'working' || state === 'asking';" in MASCOT
    assert "live.hidden = !running;" in MASCOT
    assert "['done', 'error', 'skipped'].includes(state)" in MASCOT
