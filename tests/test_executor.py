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


class _Ev(dict):
    def model_dump(self):
        return dict(self)


class _Req:
    def __init__(self, cid):
        self.tool_req = type("T", (), {"id": cid})()

    def model_dump(self):
        return {"tool_req": {"id": self.tool_req.id}}


class _FakeHandle:
    """Ends its first stream with a call held for approval; the second stream answers."""
    def __init__(self):
        self.round, self.approved, self.denied, self.cancelled = 0, [], [], False

    async def stream(self, **kw):
        self.round += 1
        yield _Ev(type="AgentStartedEvent", data={})
        if self.round == 1:
            yield _Ev(type="AgentEvent", data={"kind": "policy_event", "content": "Filling the form",
                                               "tool_reqs": [{"tool_name": "click_web", "args": {"element": "Name"}}]})
        else:
            yield _Ev(type="AgentEvent", data={"kind": "answer_event", "answer": {"sent": True}})

    async def status(self):
        return type("S", (), {"pending_approvals": [_Req("call-1")] if self.round == 1 else []})()

    async def approve(self, cid):
        self.approved.append(cid)

    async def deny(self, cid, msg=None):
        self.denied.append(cid)

    async def cancel(self):
        self.cancelled = True


def _holo_run(allow):
    r = holo.HoloRun("act-1", "agent", "task", {}, 60, None, None)
    r._handle = _FakeHandle()
    r.allow_irreversible = allow
    return r


async def _drain(r):
    r._pump = asyncio.create_task(r._run())
    return [e async for e in r.events()]


@pytest.mark.parametrize("allow", [False, True])
def test_held_approval_is_settled_then_stream_reopens(allow):
    r = _holo_run(allow)
    evs = asyncio.run(_drain(r))
    h = r._handle
    assert h.round == 2 and any(e["kind"] == "answer" for e in evs)
    assert (h.approved, h.denied) == ((["call-1"], []) if allow else ([], ["call-1"]))
    assert r.allow_irreversible is False      # one approval covers one action


def test_irreversible_click_stopped_unless_approved_and_only_once():
    class H(_FakeHandle):
        async def stream(self, **kw):
            self.round += 1
            for _ in range(2):
                yield _Ev(type="AgentEvent", data={"kind": "policy_event", "content": "",
                          "tool_reqs": [{"tool_name": "click_web", "args": {"element": "Submit enquiry"}}]})
    r = holo.HoloRun("act-1", "agent", "task", {}, 60, None, None)
    r._handle, r.allow_irreversible = H(), True
    evs = asyncio.run(_drain(r))
    assert r._handle.cancelled and any("irreversible" in e.get("error", "") for e in evs)


def test_act_stage_end_to_end_on_recorded_picks(monkeypatch, tmp_path):
    """Recorded live run -> replay -> act proposes per pick -> approve -> filled form waits -> Send -> sent."""
    from app.core import act, events as ev
    monkeypatch.setattr(ev, "RUNS", tmp_path)
    monkeypatch.setenv("GIST_CONTACT_NAME", "Test Person")
    monkeypatch.setenv("GIST_CONTACT_EMAIL", "t@example.invalid")
    monkeypatch.setenv("GIST_CONTACT_PHONE", "+44 7700 900000")

    async def go():
        from app.core.replay import RECORDED
        rec = sorted(RECORDED.glob("*.jsonl"))[0].stem
        run = new_run()
        assert act.prepare(run, load_pack("house"), Intent(pack="house"))
        await replay.replay(run, rec, speed=10000)
        acts = act.propose(run)
        book = next(a for a in acts if a["kind"] == "book")
        act.approve(run, book["id"])
        for _ in range(1200):
            if any(e["type"] == "act.ready" for e in read_events(run)):
                break
            await asyncio.sleep(0.01)
        assert not any(e["type"] == "act.sent" for e in read_events(run))   # nothing sent before the Send tap
        await act.send(run, book["id"])
        for _ in range(1200):
            if any(e["type"] == "act.sent" for e in read_events(run)):
                break
            await asyncio.sleep(0.01)
        return run, book
    run, book = asyncio.run(go())
    types = [e["type"] for e in read_events(run)]
    assert "synthesis" in types and "act.proposed" in types and "act.sent" in types
    assert "Lily Close" in book["title"] or book["title"].startswith("Request a viewing")
    assert "t@example.invalid" not in (tmp_path / f"{run}.jsonl").read_text()   # contact details scrubbed


def test_only_the_approved_button_passes():
    r = holo.HoloRun("act-1", "agent", "task", {}, 60, None, None)
    r.send_button, r.allow_irreversible = "Send email", True
    assert not r._passes_once("Submit enquiry")          # a different irreversible button
    assert r._passes_once("Send email button")           # the approved one, once
    assert not r._passes_once("Send email button")       # never twice


def test_request_send_event_carries_button_and_fields():
    async def go():
        r = holo.HoloRun("act-1", "agent", "task", {}, 60, None, None)
        t = asyncio.create_task(r._request_send("Viewing request", "Send email", {"name": "x"}))
        ev = await r._q.get()
        await r.reply("Approved")
        return ev, await t
    ev, ans = asyncio.run(go())
    assert ev["send"] and ev["button"] == "Send email" and ev["fields"] == {"name": "x"} and ans == "Approved"


@pytest.mark.parametrize("raw", ["ReadError:", "TimeoutError: ", "ConnectError: [Errno 111]", "Traceback (most recent call",
                                 "HTTP 502 Bad Gateway", "", "httpx.RemoteProtocolError: peer closed"])
def test_technical_agent_errors_read_as_one_plain_line(raw, tmp_path, monkeypatch):
    from app.core import events as ev
    monkeypatch.setattr(ev, "RUNS", tmp_path)
    executor._meta["owners"] = {"name": "Parkers"}
    run = new_run()
    executor._agent_error(run, "owners", raw)
    err = read_events(run)[-1]["data"]["error"]
    assert err == "Couldn't finish reading Parkers; carrying on with the other sites."
    for bad in ("Error", "Traceback", "502", "httpx", "Errno"):
        assert bad not in err


def test_known_stops_keep_their_meaning(tmp_path, monkeypatch):
    from app.core import events as ev
    monkeypatch.setattr(ev, "RUNS", tmp_path)
    run = new_run()
    executor._agent_error(run, "x", "stopped before an irreversible step: Send enquiry")
    executor._agent_error(run, "x", "ran out of time after 200s")
    errs = [e["data"]["error"] for e in read_events(run)]
    assert "can't be undone" in errs[0] and "Ran out of time" in errs[1]
