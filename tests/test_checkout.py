"""Checkout on fakes: basket and delivery filled, stop at payment, pay only on Pay (and only with a card vault),
never over the spend cap, card details never in any event."""
import json, os
from dataclasses import replace

import pytest

os.environ["GIST_FAKE"] = "1"
from app.core import act, events  # noqa: E402
from app.core.intent import Intent  # noqa: E402
from app.core.packs import load_pack  # noqa: E402
from tests.test_act import _wait  # noqa: E402
from tests.test_api import client  # noqa: E402,F401


@pytest.fixture
def buyer(monkeypatch):
    for k, v in {"GIST_DELIVERY_NAME": "Zed Sentinelson", "GIST_DELIVERY_ADDRESS": "1 Sentinel Row, Testtown",
                 "GIST_DELIVERY_POSTCODE": "ZZ9 9ZZ", "GIST_CONTACT_EMAIL": "zed@example.invalid",
                 "GIST_CONTACT_PHONE": "07700 900123", "GIST_MAX_SPEND": "150"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GIST_PAYMENT_VAULT", raising=False)


def _shop_run(extra_task: str = "") -> str:
    pack = replace(load_pack("house"), act={"actions": [{
        "id": "buy", "kind": "checkout", "per_pick": True, "title": "Buy {title}",
        "variant": {"Size": "{size}"}, **({"task": act.CHECKOUT_TASK + extra_task} if extra_task else {})}]})
    run = events.new_run()
    assert act.prepare(run, pack, Intent(pack=pack.name, values={"size": "UK 9"}))
    events.log_event(run, "synthesis", {"top": [{"title": "Trainer", "price": "£89.99",
                                                 "url": "https://shop.example.invalid/p/1"}], "areas": [], "note": ""})
    events.log_event(run, "run.done", {"stats": {}})
    act.propose(run)
    return run


def test_without_a_card_it_stops_at_payment_and_hands_off(client, buyer):  # noqa: F811
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    ready = _wait(client, run, "act.ready", "buy-1")[0]["data"]
    assert ready["kind"] == "checkout" and ready["pay"] is False and ready["total"] == "£89.99"
    assert ready["handoff_url"] == "https://shop.example.invalid/p/1" and ready["shop"] == "Example Sports"
    _wait(client, run, "act.done", "buy-1")
    r = act.ACTS[run].actions["buy-1"].run
    assert r.sent is False and "Size: UK 9" in r.task and "GUEST" in r.task and "do not fill any card" in r.task
    assert not act.purchases_file().exists()


def test_with_a_card_it_pays_only_on_pay(client, buyer, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_PAYMENT_VAULT", "vault-test")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    ready = _wait(client, run, "act.ready", "buy-1")[0]["data"]
    a = act.ACTS[run].actions["buy-1"]
    assert ready["pay"] is True and a.run.sent is False and a.run.allow_irreversible is False
    assert "fill_secret_at" in a.run.task and "Never type card digits" in a.run.task
    client.post(f"/api/run/{run}/act/buy-1/send")
    sent = _wait(client, run, "act.sent", "buy-1")[0]["data"]
    assert sent["paid"] is True and sent["order"] == "EX-12345" and a.run.sent is True
    lines = [json.loads(l) for l in act.purchases_file().read_text().splitlines()]
    assert lines[0]["paid"] is False and lines[-1]["paid"] is True and lines[-1]["order"] == "EX-12345"


def test_over_the_cap_never_asks_to_pay(client, buyer, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_PAYMENT_VAULT", "vault-test")
    monkeypatch.setenv("GIST_MAX_SPEND", "50")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    err = _wait(client, run, "act.error", "buy-1")[0]["data"]["error"]
    assert "over your £50 limit" in err
    assert not any(e["type"] == "act.ready" for e in events.read_events(run))
    assert act.ACTS[run].actions["buy-1"].run.sent is False


def test_decline_at_payment_buys_nothing(client, buyer, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_PAYMENT_VAULT", "vault-test")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    _wait(client, run, "act.ready", "buy-1")
    client.post(f"/api/run/{run}/act/buy-1/decline")
    _wait(client, run, "act.declined", "buy-1")
    assert act.ACTS[run].actions["buy-1"].run.sent is False and not act.purchases_file().exists()


def test_bank_approval_asks_the_person(client, buyer, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_PAYMENT_VAULT", "vault-test")
    run = _shop_run(" {bank}")
    client.post(f"/api/run/{run}/act/buy-1/approve")
    _wait(client, run, "act.ready", "buy-1")
    client.post(f"/api/run/{run}/act/buy-1/send")
    nu = _wait(client, run, "act.needs_you", "buy-1")[0]["data"]
    assert nu["message"] == "Approve the payment in your banking app"
    _wait(client, run, "act.sent", "buy-1")


def test_card_and_delivery_details_never_logged(client, buyer, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_PAYMENT_VAULT", "vault-test")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    _wait(client, run, "act.ready", "buy-1")
    events.log_event(run, "agent.step", {"source": "buy-1", "text": "Card 4111-1111-1111-1111 exp 09/27 CVV 123, "
                                                                     "for Zed at zz9 9zz, 1 Sentinel Row, Testtown"})
    text = (events.RUNS / f"{run}.jsonl").read_text()
    for secret in ("4111", "09/27", "CVV 123", "Zed", "Sentinelson", "ZZ9", "zz9", "Sentinel Row"):
        assert secret not in text, secret
    client.post(f"/api/run/{run}/act/buy-1/decline")


def test_missing_delivery_details_stop_it(client, buyer, monkeypatch):  # noqa: F811
    monkeypatch.delenv("GIST_DELIVERY_ADDRESS")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    assert "delivery details" in _wait(client, run, "act.error", "buy-1")[0]["data"]["error"]


def test_typing_card_digits_by_hand_is_caught_and_luhn_keeps_ids():
    from app.core.holo import _types_card_digits
    assert _types_card_digits({"tool_reqs": [{"tool_name": "type_web", "args": {"text": "4111 1111 1111 1111"}}]})
    assert not _types_card_digits({"tool_reqs": [{"tool_name": "type_web", "args": {"text": "SW1A 1AA"}}]})
    assert events.scrub("order 1234567890123 / t=1732800000000 / id 91991991") == \
        "order 1234567890123 / t=1732800000000 / id 91991991"
