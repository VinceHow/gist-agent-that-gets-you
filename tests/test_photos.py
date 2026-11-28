"""Real photos for the shortlist, on fake pages: only known pages, og:image or the agent's photo, cached, else 404."""
import asyncio, importlib.util, json, os, sys
from pathlib import Path

import httpx
import pytest

os.environ["GIST_FAKE"] = "1"
from app import photos  # noqa: E402
from app.core import events  # noqa: E402
from tests.test_api import client  # noqa: E402,F401

JPEG = b"\xff\xd8\xff\xe0fake-jpeg"
PAGE = "https://listings.example.invalid/p/1"
OG_PAGE = f'<html><head><meta property="og:image" content="https://img.example.invalid/main.jpg"></head></html>'


@pytest.fixture
def web(monkeypatch, tmp_path):
    """A fake web: pages and images by URL; records every request."""
    pages = {PAGE: ("text/html", OG_PAGE.encode()), "https://img.example.invalid/main.jpg": ("image/jpeg", JPEG),
             "https://img.example.invalid/agent.jpg": ("image/jpeg", JPEG + b"-agent")}
    seen = []

    def handler(req):
        seen.append((str(req.url), req.headers.get("user-agent", "")))
        if str(req.url) not in pages:
            return httpx.Response(404)
        ctype, body = pages[str(req.url)]
        return httpx.Response(200, content=body, headers={"content-type": ctype})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(photos, "DISK", tmp_path / "photos")
    monkeypatch.setattr(photos, "RECORDED", tmp_path / "recorded")
    photos.CACHE.clear()
    return pages, seen


def _known(url, photo=None):
    run = events.new_run()
    f = {"subject": "x", "summary": "y", "url": url} | ({"photo": photo} if photo else {})
    events.log_event(run, "run.started", {"plan": [{"source": "listings", "stage": "listing"}]})
    events.log_event(run, "agent.answer", {"source": "listings", "data": {"findings": [f]}})
    events.log_event(run, "synthesis", {"top": [{"title": "x", "url": url}], "areas": [], "note": ""})
    return run


def test_unknown_page_is_refused_without_fetching(client, web):  # noqa: F811
    _, seen = web
    assert client.get("/api/photo", params={"u": PAGE}).status_code == 404
    assert client.get("/api/photo", params={"u": "file:///etc/passwd"}).status_code == 404
    assert seen == []


def test_og_image_fetched_cached_and_saved(client, web):  # noqa: F811
    _, seen = web
    _known(PAGE)
    r = client.get("/api/photo", params={"u": PAGE})
    assert r.status_code == 200 and r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    assert [u for u, _ in seen] == [PAGE, "https://img.example.invalid/main.jpg"]
    assert "Mozilla/5.0" in seen[0][1]                       # a normal browser user agent
    assert photos.disk_path(PAGE).read_bytes() == JPEG
    photos.CACHE.clear()
    assert client.get("/api/photo", params={"u": PAGE}).content == JPEG and len(seen) == 2   # from disk


def test_agent_photo_preferred(client, web):  # noqa: F811
    _, seen = web
    _known(PAGE, photo="https://img.example.invalid/agent.jpg")
    r = client.get("/api/photo", params={"u": PAGE})
    assert r.content == JPEG + b"-agent" and [u for u, _ in seen] == ["https://img.example.invalid/agent.jpg"]


def test_no_image_on_page_is_404(client, web):  # noqa: F811
    pages, _ = web
    pages[PAGE] = ("text/html", b"<html><body>nothing here</body></html>")
    _known(PAGE)
    assert client.get("/api/photo", params={"u": PAGE}).status_code == 404


def test_gallery_fallback_skips_icons():
    html = ('<img src="/logo.png"><div class="gallery-main"><img src="/icons/sprite.png">'
            '<img data-src="/photos/front.jpg"></div>')
    assert photos.find_image(html, "https://a.invalid/p/1") == "https://a.invalid/photos/front.jpg"
    assert photos.find_image("<meta name='twitter:image' content='//cdn.invalid/x.jpg'>",
                             "https://a.invalid/") == "https://cdn.invalid/x.jpg"


def test_cache_script_saves_a_recordings_photos(web, tmp_path, monkeypatch, capsys):
    _, seen = web
    rec = tmp_path / "rec.jsonl"
    evs = [{"t": 1, "type": "run.started", "data": {"plan": [{"source": "listings", "stage": "listing"}]}},
           {"t": 2, "type": "agent.answer", "data": {"source": "listings", "data": {"findings": [
               {"subject": "a", "summary": "b", "url": PAGE},
               {"subject": "c", "summary": "d", "url": "https://listings.example.invalid/missing"}]}}},
           {"t": 3, "type": "synthesis", "data": {"top": [{"title": "a", "url": PAGE}]}}]
    rec.write_text("\n".join(json.dumps(e) for e in evs))
    assert photos.listing_urls(evs) == [PAGE, "https://listings.example.invalid/missing"]
    spec = importlib.util.spec_from_file_location("cache_photos", Path(__file__).resolve().parents[1] / "scripts/cache_photos.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "argv", ["cache_photos.py", str(rec)])
    spec.loader.exec_module(mod)
    assert asyncio.run(mod.main()) == 0
    out = capsys.readouterr().out
    assert "1/2 photos saved" in out and photos.disk_path(PAGE).read_bytes() == JPEG
