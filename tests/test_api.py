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
    for _ in range(300):
        evs = keep(client.get(f"/api/run/{run}"))["events"]
        if evs and evs[-1]["type"] == "run.done":
            break
        time.sleep(0.05)
    else:
        pytest.fail(f"run never finished: {[e['type'] for e in evs]}")
    with client.stream("GET", f"/api/run/{run}/stream") as r:
        text = "".join(r.iter_text())
    if bodies is not None:
        bodies.append(text)
    streamed = [json.loads(l[6:]) for l in text.splitlines() if l.startswith("data: ")]
    assert streamed[0]["type"] == "run.started" and streamed[-1]["type"] == "run.done"
    return run, evs


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RUNS", tmp_path / "runs")
    from app.server import app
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
