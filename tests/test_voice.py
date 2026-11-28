"""Voice routes: off without a key, the key only ever goes to the voice service, personal details are never spoken."""
from pathlib import Path

import httpx

from app.core import events
from tests.test_api import client  # noqa: F401

SENTINEL = "xi-SENTINEL-do-not-leak-4b7e21"
ROOT = Path(__file__).resolve().parents[1]


def _fake_upstream(monkeypatch, status=200, body=None, ctype="audio/mpeg"):
    """A fake voice service that records what it was sent and echoes the key back, to prove we never pass it on."""
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        key = req.headers.get("xi-api-key", "")
        if req.url.path.endswith("/speech-to-text"):
            return httpx.Response(status, json=body if body is not None else {"text": "  find me a quiet week away  "})
        if status != 200:
            return httpx.Response(status, content=f"bad key {key}".encode(), headers={"content-type": ctype})
        return httpx.Response(status, content=b"ID3 fake mp3", headers={"content-type": ctype})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return seen


def test_no_key_means_voice_off(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    seen = _fake_upstream(monkeypatch)
    assert client.get("/api/health").json()["voice"] == "off"
    assert client.post("/api/voice/stt", content=b"x" * 2000, headers={"content-type": "audio/webm"}).status_code == 503
    assert client.post("/api/voice/tts", json={"text": "Hello"}).status_code == 503
    assert seen == []


def test_stt_sends_audio_and_key_upstream_but_never_back(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ELEVENLABS_API_KEY", SENTINEL)
    seen = _fake_upstream(monkeypatch)
    assert client.get("/api/health").json()["voice"] == "on"
    r = client.post("/api/voice/stt", content=b"\x1aE\xdf\xa3 fake webm" * 200, headers={"content-type": "audio/webm;codecs=opus"})
    assert r.status_code == 200 and r.json() == {"text": "find me a quiet week away"}
    assert SENTINEL not in r.text
    req = seen[0]
    assert req.headers["xi-api-key"] == SENTINEL and str(req.url).startswith("https://api.elevenlabs.io/v1/speech-to-text")
    sent = req.content
    assert b'name="model_id"' in sent and b"scribe_v1" in sent and b'name="file"; filename="goal.webm"' in sent


def test_tts_returns_audio_without_the_key(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ELEVENLABS_API_KEY", SENTINEL)
    seen = _fake_upstream(monkeypatch)
    r = client.post("/api/voice/tts", json={"text": "A calm week somewhere warm, under budget."})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and SENTINEL.encode() not in r.content
    assert r.content == b"ID3 fake mp3"
    req = seen[0]
    assert req.headers["xi-api-key"] == SENTINEL and "/v1/text-to-speech/" in req.url.path
    r = client.post("/api/voice/tts", json={"text": "x" * 2000})
    assert r.status_code == 200 and len(seen[-1].read()) < 700      # capped at 500 characters


def test_upstream_errors_never_echo_the_key(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ELEVENLABS_API_KEY", SENTINEL)
    _fake_upstream(monkeypatch, status=401, body={"detail": f"bad key {SENTINEL}"}, ctype="application/json")
    for r in (client.post("/api/voice/stt", content=b"x" * 2000, headers={"content-type": "audio/webm"}),
              client.post("/api/voice/tts", json={"text": "Hello there"})):
        assert r.status_code == 502 and SENTINEL not in r.text


def test_tts_refuses_personal_details(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ELEVENLABS_API_KEY", SENTINEL)
    monkeypatch.setenv("GIST_CONTACT_EMAIL", "pat.example@example.org")
    monkeypatch.setenv("GIST_CONTACT_NAME", "Pat Quinlan")
    seen = _fake_upstream(monkeypatch)
    for text in ("Write to pat.example@example.org today", "A plan for Quinlan", "Booked for [you]", "Paid with [card]"):
        assert client.post("/api/voice/tts", json={"text": text}).status_code == 422, text
    assert seen == []


def test_scrub_hides_the_voice_key(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", SENTINEL)
    assert SENTINEL not in events.scrub(f"error {SENTINEL}")


def test_voice_key_not_in_web_files():
    for p in (ROOT / "web").rglob("*"):
        if p.is_file():
            assert "ELEVENLABS" not in p.read_text(errors="ignore")


def test_tts_falls_back_to_a_voice_on_the_account(client, monkeypatch):  # noqa: F811
    """The stock voice isn't on every account: on 404, use the account's own first voice."""
    from app import voice
    monkeypatch.setattr(voice, "_voice", "missing-voice")
    monkeypatch.setenv("ELEVENLABS_API_KEY", SENTINEL)
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url.path)
        if req.url.path == "/v1/voices":
            return httpx.Response(200, json={"voices": [{"voice_id": "mine-1"}]})
        if req.url.path.endswith("/missing-voice"):
            return httpx.Response(404, json={"detail": "voice_not_found"})
        return httpx.Response(200, content=b"ID3 fake mp3", headers={"content-type": "audio/mpeg"})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    r = client.post("/api/voice/tts", json={"text": "A calm week somewhere warm."})
    assert r.status_code == 200 and r.content == b"ID3 fake mp3"
    assert seen == ["/v1/text-to-speech/missing-voice", "/v1/voices", "/v1/text-to-speech/mine-1"]
    assert voice._voice == "mine-1"
