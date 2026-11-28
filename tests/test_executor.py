import asyncio, os
os.environ["GIST_FAKE"] = "1"

import pytest
from app.core import executor, replay, holo
from app.core.events import read_events, new_run
from app.core.intent import Intent
from app.core.packs import load_pack


@pytest.mark.parametrize("name", ["house", "car"])
def test_run_plan_with_fakes(name):
    pack = load_pack(name)
    run = new_run()
    asyncio.run(executor.run_plan(run, pack, Intent(pack=name, values={})))
    types = [e["type"] for e in read_events(run)]
    assert types[0] == "run.started" and types[-1] == "run.done" and types[-2] == "synthesis"
    assert "stage.started" in types and "agent.answer" in types
    assert read_events(run)[-1]["data"]["stats"]["agents"] >= 1


def test_replay_marks_recorded():
    pack = load_pack("house")
    src = new_run()
    asyncio.run(executor.run_plan(src, pack, Intent(pack="house")))
    dst = new_run()
    asyncio.run(replay.replay(dst, src, speed=100))
    evs = read_events(dst)
    assert evs[0]["data"]["recorded"] is True and evs[-1]["type"] == "run.done"


def test_parse_answer_tolerates_prose():
    assert holo.parse_answer('{"findings": [{"subject": "a", "summary": "b"}]}')["findings"][0]["subject"] == "a"
    assert holo.parse_answer("just words")["findings"][0]["summary"] == "just words"
    assert holo.parse_answer("x ```json\n{\"findings\": []}\n``` y") == {"findings": []}


def test_guardrail_action_text():
    d = {"tool_reqs": [{"tool_name": "click_web", "args": {"element": "Send enquiry button"}}]}
    from app.core.guardrails import is_irreversible
    assert is_irreversible(holo._action_text(d), load_pack("house"))
    assert not holo._action_text({"tool_reqs": [{"tool_name": "scroll_web", "args": {}}]})


def test_scout_emits_done_and_tiles():
    pack = load_pack("house")
    run = new_run()
    asyncio.run(executor.run_scout(run, pack, "move city with a family"))
    evs = read_events(run)
    assert evs[-1]["type"] == "scout.done" and {"facts", "candidates", "ranges"} <= set(evs[-1]["data"])
    assert any(e["type"] == "agent.started" for e in evs)


def test_plan_skips_scout_and_top_has_evidence():
    pack = load_pack("house")
    run = new_run()
    asyncio.run(executor.run_plan(run, pack, Intent(pack="house")))
    evs = read_events(run)
    assert all(p["stage"] != "scout" for p in evs[0]["data"]["plan"])
    syn = next(e for e in evs if e["type"] == "synthesis")["data"]
    assert all("evidence" in t for t in syn["top"])


def test_resynth_from_recording():
    pack = load_pack("house")
    run = new_run()
    asyncio.run(executor.run_plan(run, pack, Intent(pack="house")))
    synth, done = asyncio.run(executor.resynthesise(pack, Intent(pack="house"), read_events(run)))
    assert "top" in synth and "stats" in done


def test_fact_table_rows_split_per_candidate():
    rows = executor._rows_for_check([{"subject": "Times", "facts": {"A": "26 min", "B": "45 min"}}])
    assert [r["subject"] for r in rows] == ["A", "B"]
