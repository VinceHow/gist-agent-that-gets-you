"""Memory: only preferences go to Cognee, recall never blocks, and it's off without config."""
import asyncio, json, os
import pytest

from app import memory
from app.core.intent import Intent
from tests.test_api import client, journey  # noqa: F401

CONTACT = {"GIST_CONTACT_NAME": "Zed Sentinelson", "GIST_CONTACT_EMAIL": "zed.sentinel@example.invalid",
           "GIST_CONTACT_PHONE": "+44 7700 900123"}


def _form(req) -> tuple[dict, list]:
    """A multipart request's text fields and file parts, parsed the way a server would."""
    from email.parser import BytesParser
    from email.policy import HTTP
    msg = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + req.headers["content-type"].encode() + b"\r\n\r\n" + req.content)
    fields, files = {}, []
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        fname = part.get_param("filename", header="content-disposition")
        body = part.get_payload(decode=True).decode()
        if fname:
            files.append({"field": name, "filename": fname, "type": part.get_content_type(), "text": body})
        else:
            fields[name] = body
    return fields, files


class FakeClient:
    """Records what goes over the wire to Cognee (a real httpx client on a mock transport: no network)."""
    sent: list = []
    delay = 0.0
    search_body: object = []
    status: dict = {}           # path -> status code to answer with

    @staticmethod
    async def handle(req):
        import httpx
        path = req.url.path
        rec = {"path": path, "content_type": req.headers.get("content-type", ""),
               "key_ok": req.headers.get("x-api-key") == "ck_test_secret_value", "data": None, "files": [], "json": None}
        if rec["content_type"].startswith("multipart/form-data"):
            rec["data"], rec["files"] = _form(req)
        elif req.content:
            rec["json"] = json.loads(req.content)
        FakeClient.sent.append(rec)
        code = FakeClient.status.get(path, 200)
        if code != 200:
            return httpx.Response(code, json={"detail": "bad request shape"})
        if path.endswith("/search"):
            await asyncio.sleep(FakeClient.delay)
            return httpx.Response(200, json=FakeClient.search_body)
        return httpx.Response(200, json={})


@pytest.fixture
def real(monkeypatch):
    import httpx
    monkeypatch.delenv("GIST_FAKE", raising=False)
    monkeypatch.setenv("COGNEE_BASE_URL", "https://cognee.example.invalid")
    monkeypatch.setenv("COGNEE_API_KEY", "ck_test_secret_value")
    for k, v in CONTACT.items():
        monkeypatch.setenv(k, v)
    FakeClient.sent, FakeClient.delay, FakeClient.search_body, FakeClient.status = [], 0.0, [], {}
    monkeypatch.setattr(memory, "_TRANSPORT", httpx.MockTransport(FakeClient.handle))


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


def test_save_request_shape_is_what_cognee_reads(real):
    """add is multipart with the text as a file part `data` and `datasetName`; cognify follows for that dataset."""
    n = asyncio.run(memory.remember({"priorities": ["Quiet street"]}, Intent(pack="p"), "a calm flat"))
    assert n >= 2
    add, cog = FakeClient.sent
    assert add["path"] == "/api/v1/add" and add["content_type"].startswith("multipart/form-data")
    assert add["key_ok"]          # the X-Api-Key header carries the configured key (recorded as a yes/no only)
    assert add["data"] == {"datasetName": "gist_memory"}
    assert len(add["files"]) == 1
    f = add["files"][0]
    assert f["field"] == "data" and f["type"] == "text/plain" and f["filename"].endswith(".txt")
    assert f["text"].startswith(memory.MARK) and "Quiet street" in f["text"]
    assert cog["path"] == "/api/v1/cognify"
    assert cog["json"] == {"datasets": ["gist_memory"], "run_in_background": True}


def test_no_cognify_when_add_fails_and_failure_is_logged(real, caplog):
    import logging
    FakeClient.status = {"/api/v1/add": 422}
    with caplog.at_level(logging.WARNING, logger="gist.memory"):
        assert asyncio.run(memory.remember({"priorities": ["Quiet"]}, Intent(pack="p"), "g")) == 0
    assert [s["path"] for s in FakeClient.sent] == ["/api/v1/add"]
    assert "422" in caplog.text and "bad request shape" in caplog.text and "gist_memory" in caplog.text
    assert "ck_test_secret_value" not in caplog.text


def test_cognify_failure_is_logged(real, caplog):
    import logging
    FakeClient.status = {"/api/v1/cognify": 500}
    with caplog.at_level(logging.WARNING, logger="gist.memory"):
        assert asyncio.run(memory.remember({"priorities": ["Quiet"]}, Intent(pack="p"), "g")) == 0
    assert "500" in caplog.text and "ck_test_secret_value" not in caplog.text


def test_search_request_shape(real):
    asyncio.run(memory.recall("a new goal"))
    s = FakeClient.sent[-1]
    assert s["path"] == "/api/v1/search"
    assert s["json"]["search_type"] == "CHUNKS" and s["json"]["datasets"] == ["gist_memory"]
    assert "a new goal" in s["json"]["query"] and s["json"]["top_k"] == 10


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
