"""A key in the environment never reaches run logs, HTTP responses or the web files."""
from pathlib import Path
from app.core import events
from tests.test_api import walk, journey, client  # noqa: F401

SENTINEL = "hai-SENTINEL-do-not-leak-7f3a9c"
ROOT = Path(__file__).resolve().parents[1]


def test_key_never_leaks(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HAI_API_KEY", SENTINEL)
    bodies: list[str] = []
    walk(client, "house", bodies)
    journey(client, "we are moving", "house", bodies)
    assert bodies and not any(SENTINEL in b for b in bodies)
    for p in Path(events.RUNS).glob("*.jsonl"):
        assert SENTINEL not in p.read_text()
    for p in (ROOT / "web").rglob("*") if (ROOT / "web").is_dir() else []:
        if p.is_file():
            assert SENTINEL not in p.read_text(errors="ignore")


def test_scrub_redacts():
    import os
    os.environ["HAI_API_KEY"] = SENTINEL
    try:
        assert SENTINEL not in events.scrub(f"error: bad key {SENTINEL}")
    finally:
        del os.environ["HAI_API_KEY"]


def _mock_upstream(monkeypatch, status=200):
    """Upstream that records the auth header and echoes it back in its body, to prove we never pass it on."""
    import httpx
    seen = []

    def handler(req):
        seen.append(req.headers.get("authorization", ""))
        return httpx.Response(status, content=b"\x89PNG fake " + req.headers.get("authorization", "").encode(),
                              headers={"content-type": "image/png"})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return seen


def test_shot_sends_key_upstream_but_never_back(client, monkeypatch):  # noqa: F811
    from app import shots
    shots.CACHE.clear()
    monkeypatch.setattr(shots, "DISK", Path(client.app.state.tmp) / "shots")
    monkeypatch.setenv("HAI_API_KEY", SENTINEL)
    seen = _mock_upstream(monkeypatch, status=500)
    r = client.get("/api/shot", params={"u": "https://agp.eu.hcompany.ai/api/v1/trajectories/t/x.png"})
    assert r.status_code == 200 and r.headers["x-gist-shot"] == "placeholder" and r.content == shots.PLACEHOLDER
    assert SENTINEL.encode() not in r.content and seen == [f"Bearer {SENTINEL}"]


def test_shot_allowlist_and_cache(client, monkeypatch):  # noqa: F811
    from app import shots
    shots.CACHE.clear()
    monkeypatch.setattr(shots, "DISK", Path(client.app.state.tmp) / "shots")
    seen = _mock_upstream(monkeypatch)
    for bad in ["https://example.com/x.png", "http://agp.hcompany.ai/x.png", "https://agp.hcompany.ai.evil.com/x",
                "https://user@agp.hcompany.ai/x", "https://agp.hcompany.ai:8443/x", "https://agp.hcompany.ai/../x",
                "file:///etc/passwd", ""]:
        assert client.get("/api/shot", params={"u": bad}).status_code == 400, bad
    u = "https://agp.hcompany.ai/api/v1/trajectories/t/shot.png"
    a, b = client.get("/api/shot", params={"u": u}), client.get("/api/shot", params={"u": u})
    assert a.status_code == b.status_code == 200 and a.headers["content-type"] == "image/png"
    assert "max-age" in a.headers["cache-control"] and len(seen) == 1  # second came from the cache


def test_shots_recorded_to_disk_and_served_offline(client, monkeypatch):  # noqa: F811
    import httpx
    from app import shots
    shots.CACHE.clear()
    disk = Path(client.app.state.tmp) / "shots"
    monkeypatch.setattr(shots, "DISK", disk)
    monkeypatch.setenv("GIST_RECORD_SHOTS", "1")
    _mock_upstream(monkeypatch)
    u = "https://agp.eu.hcompany.ai/api/v1/trajectories/t/rec.png"
    live = client.get("/api/shot", params={"u": u})
    assert live.headers["x-gist-shot"] == "real" and shots.disk_path(u).is_file()
    # a run that names a screenshot the UI never asked for also gets it saved
    u2 = "https://agp.hcompany.ai/api/v1/trajectories/t/other.png"
    import asyncio
    assert asyncio.run(shots.save_all([{"data": {"text": f"see {u2}"}}, {"data": {"shot": u}}])) == 2
    # now the network is gone: both still come back real, from disk
    shots.CACHE.clear()
    real = httpx.AsyncClient
    offline_client = lambda **kw: real(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("offline"))), **kw)
    monkeypatch.setattr(httpx, "AsyncClient", offline_client)
    for x in (u, u2):
        r = client.get("/api/shot", params={"u": x})
        assert r.headers["x-gist-shot"] == "real" and r.content.startswith(b"\x89PNG")
    r = client.get("/api/shot", params={"u": "https://agp.hcompany.ai/never-seen.png"})
    assert r.status_code == 200 and r.headers["x-gist-shot"] == "placeholder"


def test_sponsor_ids_are_masked_too(monkeypatch):
    monkeypatch.setenv("GIST_INCIDENT_SOURCE_ID", "src-SENTINEL-77777")
    monkeypatch.setenv("GIST_PAYMENT_VAULT", "vault-SENTINEL-88888")
    out = events.scrub("posting to src-SENTINEL-77777 with vault-SENTINEL-88888")
    assert "SENTINEL" not in out
