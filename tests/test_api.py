"""The whole HTTP walk on fakes: packs -> session -> answers -> playback -> go -> run.done."""
import json, os, time
import pytest

os.environ["GIST_FAKE"] = "1"
from fastapi.testclient import TestClient
from app.core import events


def _value(inv):
    w, opts = inv["widget"], inv.get("options") or []
    if w == "slider":
        return inv.get("default", inv.get("min", 1))
    if w in ("rank", "toggle_set"):
        return opts[:2]
    if w == "map_pin":
        return {"lat": 51.5, "lng": -0.1, "label": "pin"}
    if w == "text":
        return "fine"
    return opts[0] if opts else "yes"


def walk(client, pack, bodies=None):
    """Run the full flow; returns (run id, events). Every response body goes into `bodies` if given."""
    def keep(r):
        assert r.status_code == 200, r.text
        if bodies is not None:
            bodies.append(r.text)
        return r.json()

    names = [p["name"] for p in keep(client.get("/api/packs"))]
    assert pack in names
    s = keep(client.post("/api/session", json={"pack": pack}))
    assert s["pack"]["name"] == pack and s["invitation"] and "asked" in s["progress"]
    inv, n = s["invitation"], 0
    while inv:
        r = keep(client.post(f"/api/session/{s['id']}/answer",
                             json={"invitation_id": inv["id"], "dimension": inv["dimension"], "value": _value(inv)}))
        inv, n = r["invitation"], n + 1
        assert r["ready"] == (inv is None)
        assert n < 20
    pb = keep(client.get(f"/api/session/{s['id']}/playback"))
    for k in ("headline", "summary", "priorities", "deal_breakers", "trade_offs", "may_do_alone", "must_ask_first"):
        assert k in pb
    run = keep(client.post(f"/api/session/{s['id']}/go", json={"edits": {"deal_breakers": ["none"]}}))["run"]
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        evs = keep(client.get(f"/api/run/{run}"))["events"]
        if any(e["type"] == "run.done" for e in evs):
            break
        time.sleep(0.05)
    else:
        pytest.fail(f"run never finished: {[e['type'] for e in evs]}")
    from app.core import act
    if act.has(run):  # stays open past run.done for the act stage; test_act covers its stream
        return run, evs
    with client.stream("GET", f"/api/run/{run}/stream") as r:
        text = "".join(r.iter_text())
    if bodies is not None:
        bodies.append(text)
    streamed = [json.loads(l[6:]) for l in text.splitlines() if l.startswith("data: ")]
    assert streamed[0]["type"] == "run.started" and streamed[-1]["type"] == "run.done"
    return run, evs


def journey(client, goal, pack=None, bodies=None):
    """The owner's journey: goal -> scout -> survey -> answers (brief) -> go -> run.done. Returns (session, events)."""
    def keep(r):
        assert r.status_code == 200, r.text
        if bodies is not None:
            bodies.append(r.text)
        return r.json()

    body = {"goal": goal} | ({"pack": pack} if pack else {})
    s = keep(client.post("/api/session", json=body))
    assert s["scout_run"] and s["pack"]["name"]
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        sv = keep(client.get(f"/api/session/{s['id']}/survey"))
        if sv["status"] == "ready":
            break
        time.sleep(0.05)
    else:
        pytest.fail("survey never ready")
    scout = keep(client.get(f"/api/run/{s['scout_run']}"))["events"]
    assert any(e["type"] == "scout.done" for e in scout)
    survey = sv["survey"]
    assert survey["questions"] and "grounded_in" in survey
    answers = [{"invitation_id": q["id"], "dimension": q["dimension"], "value": _value(q)} for q in survey["questions"]]
    brief = keep(client.post(f"/api/session/{s['id']}/answers", json={"answers": answers}))
    assert "headline" in brief and "must_ask_first" in brief
    run = keep(client.post(f"/api/session/{s['id']}/go", json={}))["run"]
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        evs = keep(client.get(f"/api/run/{run}"))["events"]
        if any(e["type"] == "run.done" for e in evs):
            break
        time.sleep(0.05)
    else:
        pytest.fail(f"run never finished: {[e['type'] for e in evs]}")
    assert "scout" not in {e["data"].get("stage") for e in evs if e["type"] == "stage.started"}
    return s, evs


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RUNS", tmp_path / "runs")
    from app.server import app
    from app.core import act
    act.ACTS.clear()          # act state is per process; each test starts clean
    app.state.tmp = str(tmp_path)
    with TestClient(app) as c:
        yield c


def test_walk_house(client):
    run, evs = walk(client, "house")
    types = [e["type"] for e in evs]
    assert "agent.step" in types and "synthesis" in types


def test_index_and_404s(client):
    assert client.get("/").status_code == 200
    assert client.post("/api/session", json={"pack": "nope"}).status_code == 404
    assert client.get("/api/session/nope/playback").status_code == 404


def test_health_hides_key(client, monkeypatch):
    monkeypatch.setenv("HAI_API_KEY", "hai-SENTINEL-health-123456")
    r = client.get("/api/health")
    assert r.status_code == 200 and "SENTINEL" not in r.text
    h = r.json()
    assert h["holo_key_present"] is True and isinstance(h["claude_cli"], bool) and "car" in h["packs"]
    monkeypatch.setenv("GIST_CONTACT_NAME", "Zed Sentinelson")
    monkeypatch.setenv("GIST_CONTACT_EMAIL", "zed@example.invalid")
    monkeypatch.setenv("GIST_CONTACT_PHONE", "07700 900123")
    r = client.get("/api/health")
    assert r.json()["contact_present"] is True and "Sentinelson" not in r.text


def test_env_file_loads_without_overriding(tmp_path, monkeypatch):
    from app.server import load_env_file
    f = tmp_path / ".env.local"
    f.write_text("# c\nGIST_T_A=one\nexport GIST_T_B='two'\nGIST_T_C=three\n")
    monkeypatch.setenv("GIST_T_C", "kept")
    monkeypatch.delenv("GIST_T_A", raising=False)
    monkeypatch.delenv("GIST_T_B", raising=False)
    assert sorted(load_env_file(f)) == ["GIST_T_A", "GIST_T_B"]
    assert os.environ["GIST_T_A"] == "one" and os.environ["GIST_T_B"] == "two" and os.environ["GIST_T_C"] == "kept"
    monkeypatch.delenv("GIST_T_A"); monkeypatch.delenv("GIST_T_B")


@pytest.mark.parametrize("pack", ["house", "car"])
def test_journey(client, pack):
    s, _ = journey(client, "We need something for the family, no idea where to start", pack)
    assert s["pack"]["name"] == pack


def test_journey_is_planned_from_a_goal(client):
    from app import sessions
    s, _ = journey(client, "help us move to a new city")
    assert s["planning"] is True
    assert sessions.SESSIONS[s["id"]].pack.sources   # planned (or the closest written pack): a real plan with sources


def test_classify_falls_back_on_error(monkeypatch):
    import asyncio
    from app import sessions
    from app.core import model

    async def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(model, "call_model", boom)
    monkeypatch.setenv("GIST_DEFAULT_PACK", "house")
    assert asyncio.run(sessions.classify("anything", ["car", "house"])) == "house"


def test_survey_stops_waiting_for_a_slow_scout(client, monkeypatch):
    from app import sessions
    async def never(run_id, pack, goal):
        await asyncio.sleep(60)
    import asyncio
    monkeypatch.setattr(sessions, "_executor", lambda: type("X", (), {"run_scout": staticmethod(never)}))
    s = client.post("/api/session", json={"goal": "x", "pack": "car"}).json()
    assert client.get(f"/api/session/{s['id']}/survey").json()["status"] == "pending"
    sessions.SESSIONS[s["id"]].scout_started -= sessions.SCOUT_LIMIT + 1
    sv = client.get(f"/api/session/{s['id']}/survey").json()
    assert sv["status"] == "ready" and sv["survey"]["questions"]


def test_survey_uses_engine_and_scout_streams(client, monkeypatch):
    from app.core import engine
    calls = []
    real = engine.make_survey

    async def spy(pack, goal, scout):
        calls.append((pack.name, goal, scout))
        return await real(pack, goal, scout)
    monkeypatch.setattr(engine, "make_survey", spy)
    s = client.post("/api/session", json={"goal": "a calm place", "pack": "car"}).json()
    with client.stream("GET", f"/api/run/{s['scout_run']}/stream") as r:  # closes on scout.done
        text = "".join(r.iter_text())
    assert '"scout.done"' in text
    deadline = time.monotonic() + 60   # survey building is in the background: poll with a pause, by the clock
    while time.monotonic() < deadline:
        sv = client.get(f"/api/session/{s['id']}/survey").json()
        if sv["status"] == "ready":
            break
        time.sleep(0.05)
    assert sv["status"] == "ready" and sv["survey"]["questions"]
    assert len(calls) == 1 and calls[0][:2] == ("car", "a calm place") and calls[0][2] is not None
    client.get(f"/api/session/{s['id']}/survey")
    assert len(calls) == 1  # cached


def test_packs_list_default_first(client, monkeypatch):
    for first in ("house", "car"):
        monkeypatch.setenv("GIST_DEFAULT_PACK", first)
        assert client.get("/api/packs").json()[0]["name"] == first


def test_env_file_fills_an_empty_value(tmp_path, monkeypatch):
    from app.server import load_env_file
    f = tmp_path / ".env.local"
    f.write_text("GIST_T_E=from-file\n")
    monkeypatch.setenv("GIST_T_E", "")
    assert load_env_file(f) == ["GIST_T_E"] and os.environ["GIST_T_E"] == "from-file"


def test_agent_sdk_sees_key_from_env_file(tmp_path, monkeypatch):
    """The agent SDK reads HAI_API_KEY from the environment, so a key in .env.local reaches it with no proxy."""
    hai = pytest.importorskip("hai_agents")
    from app.server import load_env_file
    monkeypatch.delenv("HAI_API_KEY", raising=False)
    (tmp_path / ".env.local").write_text("HAI_API_KEY=hai-test-from-file-123456\n")
    load_env_file(tmp_path / ".env.local")
    c = hai.AsyncClient()
    w = getattr(c, "_client_wrapper", None)
    assert w is not None and w.get_headers()["Authorization"] == "Bearer hai-test-from-file-123456"


def test_playback_gets_the_scout_and_go_focus_edits_reach_the_intent(client, monkeypatch):
    from app import sessions
    from app.core import engine
    seen = {}
    real = engine.playback

    async def spy(pack, intent, scout=None):
        seen["scout"] = scout
        return await real(pack, intent, scout)
    monkeypatch.setattr(engine, "playback", spy)
    s = client.post("/api/session", json={"goal": "moving north", "pack": "house"}).json()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        sv = client.get(f"/api/session/{s['id']}/survey").json()
        if sv["status"] == "ready":
            break
        time.sleep(0.02)
    answers = [{"invitation_id": q["id"], "dimension": q["dimension"], "value": _value(q)}
               for q in sv["survey"]["questions"]]
    brief = client.post(f"/api/session/{s['id']}/answers", json={"answers": answers}).json()
    assert isinstance(seen["scout"], dict) and "candidates" in seen["scout"]   # the scout reached the brief
    sess = sessions.SESSIONS[s["id"]]
    dim = sess.intent.values.get(engine.FOCUS_DIM_KEY)
    r = client.post(f"/api/session/{s['id']}/go", json={"edits": {"focus": ["Somewhere", "Elsewhere"]}})
    assert r.status_code == 200
    assert dim == "places"   # the engine picked the house pack's places to research first
    assert sess.intent.values[dim] == ["Somewhere", "Elsewhere"]
    assert "focus" not in brief or isinstance(brief["focus"], (list, dict))


def test_health_reports_privacy(client, monkeypatch):
    assert client.get("/api/health").json()["privacy"] == "on"
    monkeypatch.setenv("GIST_PRIVACY", "0")
    assert client.get("/api/health").json()["privacy"] == "off"
