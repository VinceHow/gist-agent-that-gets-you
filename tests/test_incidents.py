"""Alerts to incident.io on fakes: off unless configured, one per event, no secrets or personal details, never blocks."""
import asyncio, json, os, time

import httpx
import pytest

os.environ["GIST_FAKE"] = "1"
from app import incidents  # noqa: E402
from app.core import events  # noqa: E402
from tests.test_api import client  # noqa: E402,F401

TOKEN = "inc-SENTINEL-token-98765"


@pytest.fixture
def inbox(monkeypatch):
    """A fake incident.io: records each request; can be made slow."""
    got, state = [], {"delay": 0.0}

    async def handler(req):
        if state["delay"]:
            await asyncio.sleep(state["delay"])
        got.append({"url": str(req.url), "auth": req.headers.get("authorization"), "body": json.loads(req.content)})
        return httpx.Response(202, json={"status": "success"})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setenv("GIST_INCIDENT_SOURCE_ID", "src-123")
    monkeypatch.setenv("GIST_INCIDENT_TOKEN", TOKEN)
    monkeypatch.setenv("GIST_CONTACT_NAME", "Zed Sentinelson")
    monkeypatch.setenv("GIST_CONTACT_EMAIL", "zed@example.invalid")
    incidents._sent.clear()
    incidents.install()
    return got, state


def _settle(got, n, wait=10.0):
    t0 = time.time()
    while len(got) < n and time.time() - t0 < wait:
        time.sleep(0.02)


def test_off_when_unset(monkeypatch):
    monkeypatch.delenv("GIST_INCIDENT_SOURCE_ID", raising=False)
    monkeypatch.delenv("GIST_INCIDENT_TOKEN", raising=False)
    assert incidents.enabled() is False
    sent = []
    monkeypatch.setattr(incidents, "_fire", lambda p: sent.append(p))
    run = events.new_run()
    events.log_event(run, "act.error", {"id": "book-1", "error": "boom"})
    assert sent == []


def test_each_kind_alerts_once_with_clean_body(client, inbox):  # noqa: F811
    got, _ = inbox
    run = events.new_run()
    events.log_event(run, "agent.started", {"source": "a1"})
    events.log_event(run, "agent.error", {"source": "a1", "error": "stopped before an irreversible step: Send enquiry"})
    events.log_event(run, "agent.error", {"source": "a1", "error": "stopped before an irreversible step: Send enquiry"})
    events.log_event(run, "act.error", {"id": "book-1", "error": "contact details for Zed Sentinelson zed@example.invalid "
                                                                  "see https://agp.hcompany.ai/x/shot.png"})
    events.log_event(run, "act.error", {"id": "buy-1", "error": "stopped before paying: the total £180 is over your £150 limit"})
    events.log_event(run, "run.done", {"stats": {}})
    _settle(got, 4)
    kinds = sorted(g["body"]["metadata"]["kind"] for g in got)
    assert kinds == ["action_failed", "guardrail", "run_failed", "spend_cap"]   # the duplicate guardrail is dropped
    for g in got:
        assert g["url"] == "https://api.incident.io/v2/alert_events/http/src-123" and g["auth"] == f"Bearer {TOKEN}"
        b = g["body"]
        assert b["status"] == "firing" and b["title"] and b["deduplication_key"].startswith(f"gist-{run}-")
        text = json.dumps(b)
        for secret in ("Zed", "Sentinelson", "zed@example.invalid", "https://", TOKEN):
            assert secret not in text, secret


def test_run_failed_only_when_every_agent_failed(client, inbox):  # noqa: F811
    got, _ = inbox
    ok = events.new_run()
    for e in [("agent.started", {"source": "a"}), ("agent.started", {"source": "b"}),
              ("agent.error", {"source": "a", "error": "timeout"}), ("agent.answer", {"source": "b", "data": {}}),
              ("run.done", {})]:
        events.log_event(ok, *e)
    bad = events.new_run()
    for e in [("agent.started", {"source": "a"}), ("agent.error", {"source": "a", "error": "timeout"}), ("run.done", {})]:
        events.log_event(bad, *e)
    _settle(got, 1)
    assert [g["body"]["metadata"] for g in got] == [{"run": bad, "source": "run", "kind": "run_failed"}]


def test_token_never_in_events_or_responses(client, inbox):  # noqa: F811
    run = events.new_run()
    events.log_event(run, "agent.step", {"source": "x", "text": f"saw {TOKEN}"})
    assert TOKEN not in (events.RUNS / f"{run}.jsonl").read_text()
    h = client.get("/api/health")
    assert h.json()["incidents"] == "on" and TOKEN not in h.text


def test_slow_incident_io_never_blocks_a_run(client, inbox, monkeypatch):  # noqa: F811
    got, state = inbox
    state["delay"] = 10
    monkeypatch.setattr(incidents, "TIMEOUT", 0.2)
    run = events.new_run()
    t0 = time.time()
    events.log_event(run, "act.error", {"id": "book-9", "error": "boom"})
    assert time.time() - t0 < 1.0     # logging returns at once (the fake incident.io takes 10 s)
    assert asyncio.run(incidents.send(incidents.body(run, {"kind": "action_failed", "source": "x", "detail": "d"}))) is None


def test_guardrail_alert_matches_the_friendly_wording():
    from app import incidents
    for i, text in enumerate(("Stopped before a step that can't be undone, as it should; carrying on.",
                              "Stopped before typing card details; carrying on.")):
        a = incidents.alert_for({"run": f"r9{i}", "type": "agent.error", "data": {"source": "s", "error": text}})
        assert a and a["kind"] == "guardrail"
