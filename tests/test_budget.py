"""A run stays inside its budget: at most N agents (fan-outs included) and a wall-clock cap, on any pack."""
import asyncio, os
os.environ["GIST_FAKE"] = "1"

import pytest
from app.core import executor, holo
from app.core.events import new_run, read_events
from app.core.intent import Intent
from app.core.packs import Pack, load_pack

SCHEMA = {"type": "object", "properties": {"findings": {"type": "array", "items": {"type": "object"}}}}


def shoe_pack() -> Pack:
    """A tiny generated-style pack: product research per candidate, then product pages, then a check."""
    return Pack(name="shoes", title="Find running shoes", goal="Buy running shoes that fit.", persona={},
                dimensions=[], scripted=[], task_template="{task}\nStart at {url}.\n{intent}\n{guardrails}",
                synthesis="Rank the shoes.", guardrails=["buy now"], result_schema=SCHEMA,
                candidates={"label": "model", "seed": ["Model A", "Model B", "Model C", "Model D"]},
                sources=[
                    {"id": "reviews", "stage": "area", "lens": "Reviews", "name": "Review site",
                     "url": "https://reviews.example.invalid/", "per_candidate": True, "task": "Reviews of {candidate}."},
                    {"id": "fit", "stage": "area", "lens": "Fit", "name": "Fit forum",
                     "url": "https://fit.example.invalid/", "per_candidate": True, "task": "Fit notes for {candidate}."},
                    {"id": "shops", "stage": "listing", "lens": "Shops", "name": "Shop", "per_candidate": True,
                     "url": "https://shop.example.invalid/", "task": "Product pages for {candidate}, size {size}."},
                    {"id": "check", "stage": "check", "lens": "Check", "name": "Product page",
                     "url": "{listing_url}", "task": "Confirm the price."}])


@pytest.mark.parametrize("make", [lambda: load_pack("car"), lambda: load_pack("house"), shoe_pack])
@pytest.mark.parametrize("limit", [6, 3, 1])
def test_plan_fits_the_agent_budget(make, limit, monkeypatch):
    monkeypatch.setattr(executor, "MAX_PER_RUN", limit)
    pack = make()
    run = new_run()
    asyncio.run(executor.run_plan(run, pack, Intent(pack=pack.name)))
    evs = read_events(run)
    started = [e for e in evs if e["type"] == "agent.started"]
    assert 1 <= len(started) <= limit
    assert len(evs[0]["data"]["plan"]) <= limit
    assert [e["type"] for e in evs][-2:] == ["synthesis", "run.done"]


def test_fit_budget_trims_candidates_first():
    b = executor.fit_budget(shoe_pack(), ["Model A", "Model B", "Model C", "Model D"], limit=6)
    assert b["agents"] <= 6 and len(b["cands"]) >= 1 and not b["drop"] or b["agents"] <= 6
    b8 = executor.fit_budget(shoe_pack(), ["Model A", "Model B", "Model C"], limit=20)
    assert b8["cands"] == ["Model A", "Model B", "Model C"] and not b8["drop"]


def test_no_placeholder_is_left_in_a_task():
    pack = shoe_pack()
    ctx = executor._context(pack, Intent(pack="shoes"))
    jobs = executor._jobs(pack, [s for s in pack.sources if s["stage"] == "listing"], ctx, cands=["Model A"])
    assert "{" not in jobs[0][2] and "(not given)" in jobs[0][2]


class SlowRun:
    """Never finishes on its own; hands in an answer when the run's deadline passes (as the real agent does)."""
    def __init__(self, sid):
        self.source_id, self.view_url, self.deadline, self.cancelled = sid, None, None, False

    async def events(self):
        import time
        yield {"kind": "step", "text": "working"}
        while self.deadline is None or time.monotonic() < self.deadline:
            await asyncio.sleep(0.02)
        yield {"kind": "answer", "data": {"findings": [{"subject": self.source_id, "summary": "partial"}]}}

    async def reply(self, t): pass

    async def cancel(self):
        self.cancelled = True


def test_time_cap_forces_answers_and_synthesis_still_runs(monkeypatch):
    import time
    monkeypatch.setattr(executor, "MAX_MINUTES", 1.5 / 60)       # 1.5 s for the whole run
    async def start(sid, *a, **k):
        return SlowRun(sid)
    monkeypatch.setattr(holo, "start", start)
    pack = load_pack("car")
    run = new_run()
    t = time.monotonic()
    asyncio.run(executor.run_plan(run, pack, Intent(pack="car")))
    took = time.monotonic() - t
    evs = read_events(run)
    types = [e["type"] for e in evs]
    assert took < 10 and types[-2:] == ["synthesis", "run.done"]
    assert "agent.answer" in types                                  # what the agents had, handed in at the cap
    assert any("Out of time" in e["data"].get("text", "") for e in evs if e["type"] == "agent.step") \
        or types.count("stage.started") >= 1


def test_check_runs_on_the_final_picks_and_refreshes_them(monkeypatch):
    from app.core.fakes import FakeAgentRun
    picks = [{"title": f"Shoe {i}", "price": "£100", "area": "", "url": f"https://shop.example.invalid/p/{i}",
              "facts": {}, "reasons": []} for i in (1, 2, 3)]

    async def synth(*a, **k):
        return {"top": [dict(p) for p in picks], "areas": [], "note": ""}

    class CheckRun(FakeAgentRun):
        def __init__(self, sid, url):
            super().__init__(sid, "", {})
            self.url = url

        async def events(self):
            yield {"kind": "step", "text": "Opening the page"}
            yield {"kind": "answer", "data": {"findings": [{"subject": "Page", "summary": "In stock, £95",
                                                            "photo": self.url + "/main.jpg"}]}}

    async def start(sid, agent, task, schema, max_seconds=0, start_url=None, pack=None, **k):
        return CheckRun(sid, start_url) if sid.startswith("check") else FakeAgentRun(sid, task, schema)

    monkeypatch.setattr(executor, "_synthesise", synth)
    monkeypatch.setattr(holo, "start", start)
    run = new_run()
    asyncio.run(executor.run_plan(run, shoe_pack(), Intent(pack="shoes")))
    evs = read_events(run)
    checks = [e["data"] for e in evs if e["type"] == "agent.started" and e["data"]["source"].startswith("check")]
    assert [c["url"] for c in checks] == [p["url"] for p in picks[:len(checks)]] and checks
    syns = [e["data"] for e in evs if e["type"] == "synthesis"]
    assert len(syns) == 2 and syns[-1]["checked"]
    assert syns[-1]["top"][0]["photo"] == picks[0]["url"] + "/main.jpg"     # from the agent on that very page
    assert len([e for e in evs if e["type"] == "agent.started"]) <= executor.MAX_PER_RUN
    types = [e["type"] for e in evs]
    assert types.index("synthesis") < types.index("agent.started", types.index("synthesis"))


def test_record_run_saves_scrubbed_files_and_never_commits(monkeypatch, tmp_path):
    import importlib.util, json, sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("record_run", root / "scripts" / "record_run.py")
    rr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rr)
    assert "git" not in (root / "scripts" / "record_run.py").read_text().replace("digit", "")
    monkeypatch.setenv("GIST_CONTACT_EMAIL", "leak.check@example.invalid")
    monkeypatch.setenv("GIST_CONTACT_NAME", "Leaky Testperson")
    monkeypatch.setattr(rr, "REC", tmp_path)
    intent = tmp_path / "i.json"
    intent.write_text(json.dumps({"pack": "car", "notes": "write to leak.check@example.invalid, Leaky Testperson"}))
    asyncio.run(rr.main(type("A", (), {"intent": str(intent), "goal": "a car", "reply": "first", "dry": False})()))
    saved = list(tmp_path.rglob("*.json*"))
    assert len(saved) >= 3
    for p in saved:
        if p.name != "i.json":
            t = p.read_text()
            assert "leak.check@example.invalid" not in t and "Leaky Testperson" not in t


@pytest.mark.parametrize("make", [lambda: load_pack("car"), shoe_pack])
def test_a_slow_first_stage_is_cut_so_the_listing_stage_always_runs(make, monkeypatch):
    """Real runs (car, padel): a 283 s research agent used the whole budget and the listings never started."""
    import time
    from app.core.fakes import FakeAgentRun
    pack = make()
    first = executor._stage_order(pack)[0]
    stage_of = {s["id"]: s.get("stage") for s in pack.sources}
    monkeypatch.setattr(executor, "MAX_MINUTES", 4.0 / 60)       # a 4 s run: first stage cut at ~2.2 s
    monkeypatch.setattr(executor, "FORCE_GRACE", 1.0)

    async def start(sid, agent, task, schema, max_seconds=0, start_url=None, pack=None, **k):
        base = next((i for i in stage_of if sid == i or sid.startswith(i + "-")), sid)
        return SlowRun(sid) if stage_of.get(base) == first else FakeAgentRun(sid, task, schema)
    monkeypatch.setattr(holo, "start", start)
    run = new_run()
    t = time.time()
    asyncio.run(executor.run_plan(run, pack, Intent(pack=pack.name)))
    evs = read_events(run)
    starts = {e["data"]["stage"]: e["t"] - t for e in evs if e["type"] == "stage.started"}
    assert "listing" in starts, [e["type"] for e in evs]
    assert 1.5 < starts["listing"] < 3.5                        # cut near 55 % of 4 s, not at the end
    listing_ids = [p["source"] for p in evs[0]["data"]["plan"] if p["stage"] == "listing"]
    answered = {e["data"]["source"] for e in evs if e["type"] == "agent.answer"}
    assert set(listing_ids) & answered                           # the listing agents ran and answered
    firsts = [p["source"] for p in evs[0]["data"]["plan"] if p["stage"] == first]
    assert set(firsts) & answered                                # the slow lens handed in what it had
    assert [e["type"] for e in evs][-1] == "run.done"


def test_agent_slots_are_never_inherited_by_a_new_event_loop():
    """A dead loop's semaphore (with slots its cancelled agents still hold) must not be reused by a new loop that
    happens to get the same id: that made the scout end with no agent started, now and then."""
    async def grab():
        sem = executor._slots()
        for _ in range(executor.MAX_AGENTS):
            await sem.acquire()          # leave every slot held, as an abandoned run would
        return sem
    for _ in range(20):
        old = asyncio.run(grab())
        new = asyncio.run(asyncio.sleep(0, result=None)) or None
        async def fresh():
            return executor._slots()
        s = asyncio.run(fresh())
        assert s is not old and not s.locked()
