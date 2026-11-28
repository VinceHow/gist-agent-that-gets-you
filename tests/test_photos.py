"""Photos on the shortlist: only image URLs an agent reported as `photo`; nothing scraped; cached; else 404."""
import os

import httpx
import pytest

os.environ["GIST_FAKE"] = "1"
from app import photos  # noqa: E402
from app.core import events  # noqa: E402
from tests.test_api import client  # noqa: E402,F401

JPEG = b"\xff\xd8\xff\xe0fake-jpeg"
PHOTO = "https://img.example.invalid/listing/main.jpg"
PAGE = "https://listings.example.invalid/p/1"


@pytest.fixture
def web(monkeypatch, tmp_path):
    files = {PHOTO: ("image/jpeg", JPEG), PAGE: ("text/html", b"<html>a page</html>"),
             "https://img.example.invalid/not-an-image": ("text/html", b"<html>nope</html>")}
    seen = []

    def handler(req):
        seen.append(str(req.url))
        if str(req.url) not in files:
            return httpx.Response(404)
        ctype, body = files[str(req.url)]
        return httpx.Response(200, content=body, headers={"content-type": ctype})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(photos, "DISK", tmp_path / "photos")
    monkeypatch.setattr(photos, "RECORDED", tmp_path / "recorded")
    photos.CACHE.clear()
    return seen


def _reported(photo, in_facts=False):
    run = events.new_run()
    f = {"subject": "x", "summary": "y", "url": PAGE}
    if in_facts:
        f["facts"] = {"photo": photo}
    else:
        f["photo"] = photo
    events.log_event(run, "agent.answer", {"source": "listings", "data": {"findings": [f]}})
    return run


def test_reported_photo_served_and_cached(client, web):  # noqa: F811
    _reported(PHOTO)
    r = client.get("/api/photo", params={"u": PHOTO})
    assert r.status_code == 200 and r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    assert web == [PHOTO] and photos.disk_path(PHOTO).read_bytes() == JPEG
    photos.CACHE.clear()
    assert client.get("/api/photo", params={"u": PHOTO}).content == JPEG and web == [PHOTO]   # from disk, offline


def test_photo_in_facts_counts(client, web):  # noqa: F811
    _reported(PHOTO, in_facts=True)
    assert client.get("/api/photo", params={"u": PHOTO}).status_code == 200


def test_nothing_is_scraped(client, web):  # noqa: F811
    _reported(PHOTO)
    # the listing page itself is known as a url, but it is not a reported photo: refused without any fetch
    assert client.get("/api/photo", params={"u": PAGE}).status_code == 404
    for bad in ["https://img.example.invalid/other.jpg", "file:///etc/passwd", "ftp://x/y.jpg", ""]:
        assert client.get("/api/photo", params={"u": bad}).status_code == 404
    assert web == []


def test_reported_url_that_is_not_an_image_is_404(client, web):  # noqa: F811
    u = "https://img.example.invalid/not-an-image"
    _reported(u)
    assert client.get("/api/photo", params={"u": u}).status_code == 404
    assert not photos.disk_path(u).exists()


def test_photo_fetch_sends_no_key(client, web, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HAI_API_KEY", "hai-SENTINEL-photo-123456")
    seen_auth = []
    from httpx import _client
    real = _client.AsyncClient   # the unpatched class (the fixture already wrapped httpx.AsyncClient)

    def handler(req):
        seen_auth.append(req.headers.get("authorization"))
        return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    _reported(PHOTO)
    r = client.get("/api/photo", params={"u": PHOTO})
    assert r.status_code == 200 and seen_auth == [None] and b"SENTINEL" not in r.content
