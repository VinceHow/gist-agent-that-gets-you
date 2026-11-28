"""Checkout on fakes: basket and delivery filled, stop at payment, pay only on Pay (and only with a card set), never
over the spend cap; the card goes to the agent only after Pay and never into any event, file or response."""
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
    for k in ("NAME", "NUMBER", "EXPIRY", "CVC"):
        monkeypatch.delenv(f"GIST_CARD_{k}", raising=False)


CARD = {"GIST_CARD_NAME": "Zed Q Cardholder", "GIST_CARD_NUMBER": "4000 0566 5566 5556", "GIST_CARD_EXPIRY": "09/29",
        "GIST_CARD_CVC": "737"}


@pytest.fixture
def card(monkeypatch, buyer):
    for k, v in CARD.items():
        monkeypatch.setenv(k, v)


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
    assert r.sent is False and "Size: UK 9" in r.task and "GUEST" in r.task and "do NOT click into or fill any card field" in r.task
    assert not act.purchases_file().exists()


def test_with_a_card_it_pays_only_on_pay(client, card):  # noqa: F811
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    ready = _wait(client, run, "act.ready", "buy-1")[0]["data"]
    a = act.ACTS[run].actions["buy-1"]
    assert ready["pay"] is True and a.run.sent is False and a.run.allow_irreversible is False
    assert "4000" not in a.run.task and "737" not in a.run.task and a.run.pay_message == ""   # not before Pay
    assert "do NOT click into or fill any card field" in a.run.task
    client.post(f"/api/run/{run}/act/buy-1/send")
    sent = _wait(client, run, "act.sent", "buy-1")[0]["data"]
    assert sent["paid"] is True and sent["order"] == "EX-12345" and a.run.sent is True
    assert "4000 0566 5566 5556" in a.run.pay_message and "737" in a.run.pay_message and "09/29" in a.run.pay_message
    lines = [json.loads(l) for l in act.purchases_file().read_text().splitlines()]
    assert lines[0]["paid"] is False and lines[-1]["paid"] is True and lines[-1]["order"] == "EX-12345"


def test_over_the_cap_never_asks_to_pay(client, card, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_MAX_SPEND", "50")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    err = _wait(client, run, "act.error", "buy-1")[0]["data"]["error"]
    assert "over your £50 limit" in err
    assert not any(e["type"] == "act.ready" for e in events.read_events(run))
    assert act.ACTS[run].actions["buy-1"].run.sent is False


def test_decline_at_payment_buys_nothing(client, card, monkeypatch):  # noqa: F811
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    _wait(client, run, "act.ready", "buy-1")
    client.post(f"/api/run/{run}/act/buy-1/decline")
    _wait(client, run, "act.declined", "buy-1")
    assert act.ACTS[run].actions["buy-1"].run.sent is False and not act.purchases_file().exists()


def test_bank_approval_asks_the_person(client, card, monkeypatch):  # noqa: F811
    run = _shop_run(" {bank}")
    client.post(f"/api/run/{run}/act/buy-1/approve")
    _wait(client, run, "act.ready", "buy-1")
    client.post(f"/api/run/{run}/act/buy-1/send")
    nu = _wait(client, run, "act.needs_you", "buy-1")[0]["data"]
    assert nu["message"] == "Approve the payment in your banking app"
    _wait(client, run, "act.sent", "buy-1")


def test_card_and_delivery_details_never_logged(client, card):  # noqa: F811
    run = _shop_run()
    bodies = [client.post(f"/api/run/{run}/act/buy-1/approve").text]
    _wait(client, run, "act.ready", "buy-1")
    bodies.append(client.post(f"/api/run/{run}/act/buy-1/send").text)
    _wait(client, run, "act.sent", "buy-1")
    events.log_event(run, "agent.step", {"source": "buy-1", "text": "Card 4000056655665556, 4111-1111-1111-1111 "
                                                                     "exp 09/29 CVV 737, Zed Q Cardholder, for Zed at "
                                                                     "zz9 9zz, 1 Sentinel Row, Testtown"})
    bodies += [client.get(f"/api/run/{run}").text, client.get("/api/health").text]
    with client.stream("GET", f"/api/run/{run}/stream") as r:
        for line in r.iter_lines():
            bodies.append(line)
            if '"act.closed"' in line or '"act.done"' in line:
                break
    # JSON numbers (timestamps, prices, ids) are left alone by design and may contain a code's digits by chance:
    # check every string in the logs, not the clock
    import re as _re
    files = [_re.sub(r'(?<=[:\[,]) ?-?\d+(?:\.\d+)?(?=[,}\]])', ' 0', f.read_text())
             for f in (events.RUNS / f"{run}.jsonl", act.purchases_file())]
    for secret in ("4000 0566", "4000056655665556", "5556", "4111", "09/29", "737", "Cardholder", "Zed",
                   "Sentinelson", "ZZ9", "zz9", "Sentinel Row"):
        for text in files + [_re.sub(r'(?<=[:\[,]) ?-?\d+(?:\.\d+)?(?=[,}\]])', ' 0', b) for b in bodies]:
            assert secret not in text, secret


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


def test_vault_option_wins_and_never_sends_the_card(client, card, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GIST_PAYMENT_VAULT", "vault-test")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    ready = _wait(client, run, "act.ready", "buy-1")[0]["data"]
    a = act.ACTS[run].actions["buy-1"]
    assert ready["pay"] is True and "fill_secret_at" in a.run.task
    client.post(f"/api/run/{run}/act/buy-1/send")
    _wait(client, run, "act.sent", "buy-1")
    assert "4000" not in a.run.pay_message and "737" not in a.run.pay_message   # the vault fills it, not us


def test_after_pay_only_that_card_may_be_typed(client, card):  # noqa: F811
    from app.core.holo import _types_card_digits
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    _wait(client, run, "act.ready", "buy-1")
    client.post(f"/api/run/{run}/act/buy-1/send")
    _wait(client, run, "act.sent", "buy-1")
    ok = act.ACTS[run].actions["buy-1"].run.card_digits_ok
    assert ok == "4000056655665556"
    typing = lambda t: {"tool_reqs": [{"tool_name": "type_web", "args": {"text": t}}]}  # noqa: E731
    assert not _types_card_digits(typing("4000 0566 5566 5556"), ok)
    assert _types_card_digits(typing("4111 1111 1111 1111"), ok)
    assert _types_card_digits(typing("4000 0566 5566 5556"), "")


def test_a_short_card_code_inside_a_number_never_breaks_an_event(card, tmp_path, monkeypatch):
    """The CVC (737) appearing inside a timestamp or price must not corrupt the event line (this was a flake:
    it failed whenever the wall clock contained 737)."""
    monkeypatch.setattr(events, "RUNS", tmp_path)
    monkeypatch.setattr(events.time, "time", lambda: 1764337371.737)
    run = events.new_run()
    ev = events.log_event(run, "act.ready", {"id": "buy-1", "summary": "Card cvv 737, total 1737 items",
                                             "price": 737, "n": [1737, "x737y"]})
    line = (tmp_path / f"{run}.jsonl").read_text().strip()
    assert json.loads(line)["t"] == 1764337371.737 and ev["data"]["price"] == 737
    assert "cvv [card]" in ev["data"]["summary"] and "1737" in ev["data"]["summary"]
    assert ev["run"] == run


def test_errors_are_plain_and_the_spend_cap_still_alerts(client, card, monkeypatch, caplog):  # noqa: F811
    from app import incidents
    monkeypatch.setenv("GIST_MAX_SPEND", "50")
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    err = _wait(client, run, "act.error", "buy-1")[0]
    text = err["data"]["error"]
    assert text.startswith("Nothing was bought: stopped before paying") and "over your £50 limit" in text
    assert "RuntimeError" not in text and "Traceback" not in text
    assert incidents.alert_for({**err, "run": run})["kind"] == "spend_cap"
    a = act.ACTS[run].actions["buy-1"]
    assert act.plain_act_error("the agent stopped before finishing", a) == \
        "Couldn't finish checking out on shop.example.invalid; nothing was bought."
    assert act.plain_act_error("the shop needs an account", a).endswith("nothing was bought.")
    assert incidents.alert_for({"run": run, "type": "act.error", "data": {
        "id": "x", "error": act.plain_act_error("boom", a)}})["kind"] == "action_failed"


@pytest.mark.parametrize("reason,shown", [
    ("Size 9 isn't offered here, only 5.5 and 6.", "Stopped: size 9 isn't offered here, only 5.5 and 6. Nothing was bought."),
    ("Out of stock for Zed Sentinelson at ZZ9 9ZZ", None),            # personal details never reach the card
    ("TimeoutError: 504 from https://x.example/api", None),           # a technical cause: the plain generic line
])
def test_a_stopped_checkout_says_why_in_plain_words(client, buyer, monkeypatch, reason, shown):  # noqa: F811
    async def stops(self):
        yield {"kind": "step", "text": "Choosing the size"}
        yield {"kind": "answer", "data": {"paid": False, "stopped_because": reason}}
    monkeypatch.setattr(act.FakeActRun, "_checkout_events", stops)
    run = _shop_run()
    client.post(f"/api/run/{run}/act/buy-1/approve")
    err = _wait(client, run, "act.error", "buy-1")[0]["data"]["error"]
    if shown:
        assert err == shown
    else:
        assert "nothing was bought" in err.lower() and "504" not in err and "http" not in err
    assert "Zed" not in err and "ZZ9" not in err


def test_a_stopped_request_says_nothing_was_sent():
    a = act.Action("book-1", "book", "Ask", pick={"url": "https://x.example/1"})
    assert act.stopped_line("The contact form needs a booking reference", a) == \
        "Stopped: the contact form needs a booking reference. Nothing was sent."
    assert act.stopped_line("", a) is None and act.stopped_line("Error: null", a) is None
