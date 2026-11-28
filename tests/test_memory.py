"""Memory: only preferences go to Cognee, recall never blocks, and it's off without config."""
import asyncio, json, os
import pytest

from app import memory
from app.core.intent import Intent
from tests.test_api import client, journey  # noqa: F401

CONTACT = {"GIST_CONTACT_NAME": "Zed Sentinelson", "GIST_CONTACT_EMAIL": "zed.sentinel@example.invalid",
           "GIST_CONTACT_PHONE": "+44 7700 900123"}


class FakeResp:
    def __init__(self, body=None):
        self._body = body if body is not None else {}

    def raise_for_status(self):
        pass

    def json(self):
        return self._body


class FakeClient:
    sent: list = []
    delay = 0.0
    search_body: object = []

    def __init__(self, *a, **k):
        self.headers = k.get("headers", {})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, path, data=None, json=None):
        FakeClient.sent.append({"path": path, "data": data, "json": json})
        if path.endswith("/search"):
            await asyncio.sleep(FakeClient.delay)
            return FakeResp(FakeClient.search_body)
        return FakeResp({})


@pytest.fixture
def real(monkeypatch):
    monkeypatch.delenv("GIST_FAKE", raising=False)
    monkeypatch.setenv("COGNEE_BASE_URL", "https://cognee.example.invalid")
    monkeypatch.setenv("COGNEE_API_KEY", "ck_test_secret_value")
    for k, v in CONTACT.items():
        monkeypatch.setenv(k, v)
    FakeClient.sent, FakeClient.delay, FakeClient.search_body = [], 0.0, []
    monkeypatch.setattr(memory, "_client", lambda: FakeClient())


def leaky_intent():
    return Intent(pack="p", values={"city": "Manchester"},
                  priorities=["Short commute", "Email me at zed.sentinel@example.invalid"],
                  deal_breakers=["On a main road", "Call +44 7700 900123 first"],
                  trade_offs=["Quality over price unless it's 20% cheaper"],
                  notes="Zed Sentinelson, card 4111 1111 1111 1111")


def test_remember_sends_only_preferences(real):
    brief = {"summary": "Zed Sentinelson wants a quiet place; pay with card 4111 1111 1111 1111",
             "priorities": [], "deal_breakers": []}
    n = asyncio.run(memory.remember(brief, leaky_intent(), "Find a place for Zed Sentinelson"))
    assert n >= 3
    blob = json.dumps(FakeClient.sent)
    for v in list(CONTACT.values()) + ["4111", "ck_test_secret_value", "[you]", "@"]:
        assert v not in blob
    assert "Short commute" in blob and "On a main road" in blob and "Manchester" in blob
    assert [s["path"] for s in FakeClient.sent] == ["/api/v1/add", "/api/v1/cognify"]


def test_recall_reads_our_lines(real):
    FakeClient.search_body = [{"search_result": [f"{memory.MARK} Lives or is moving to Manchester.\n"
                                                 f"{memory.MARK} A hard no for them: On a main road.\nother text"],
                               "dataset_name": "gist_memory"}]
    assert asyncio.run(memory.recall("a new goal")) == ["Lives or is moving to Manchester.",
                                                       "A hard no for them: On a main road."]


def test_recall_times_out_to_empty(real, monkeypatch):
    monkeypatch.setattr(memory, "RECALL_TIMEOUT", 0.1)
    FakeClient.delay = 1.0
    assert asyncio.run(memory.recall("goal")) == []


def test_recall_error_is_empty(real, monkeypatch):
    def boom():
        raise RuntimeError("down")
    monkeypatch.setattr(memory, "_client", boom)
    assert asyncio.run(memory.recall("goal")) == []
    assert asyncio.run(memory.remember(None, leaky_intent(), "g")) == 0


def test_off_without_config(monkeypatch):
    monkeypatch.delenv("GIST_FAKE", raising=False)
    monkeypatch.delenv("COGNEE_BASE_URL", raising=False)
    monkeypatch.delenv("COGNEE_API_KEY", raising=False)
    monkeypatch.setattr(memory, "_client", lambda: (_ for _ in ()).throw(AssertionError("no network when off")))
    assert not memory.enabled()
    assert asyncio.run(memory.recall("goal")) == []
    assert asyncio.run(memory.remember(None, leaky_intent(), "g")) == 0


def test_key_is_scrubbed(monkeypatch):
    from app.core.events import scrub
    monkeypatch.setenv("COGNEE_API_KEY", "ck_test_secret_value")
    assert "ck_test_secret_value" not in scrub("key=ck_test_secret_value")


def test_fake_round_trip(monkeypatch):
    monkeypatch.setenv("GIST_FAKE", "1")
    memory.forget_fake()
    asyncio.run(memory.remember({"priorities": ["Quiet"]}, Intent(pack="p"), "g"))
    assert any("Quiet" in f for f in asyncio.run(memory.recall("next")))
    memory.forget_fake()


def test_second_journey_recalls_the_first(client, monkeypatch):   # noqa: F811
    import time
    monkeypatch.setenv("GIST_FAKE", "1")
    memory.forget_fake()
    journey(client, "We need a family car")                      # Go -> remember (fake store)
    for _ in range(200):
        if memory._fake:
            break
        time.sleep(0.05)
    assert memory._fake
    s = client.post("/api/session", json={"goal": "Now we need a pram"}).json()
    for _ in range(400):
        evs = client.get(f"/api/run/{s['scout_run']}").json()["events"]
        if any(e["type"] == "memory.recalled" for e in evs):
            break
        time.sleep(0.05)
    rec = [e["data"] for e in evs if e["type"] == "memory.recalled"]
    assert rec and rec[0]["facts"]
    memory.forget_fake()
