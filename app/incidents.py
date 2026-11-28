"""Gist's agents are on call: when something needs a person, an alert goes to incident.io.

Alerts (one per run + source + kind):
- guardrail: a research agent was stopped before an irreversible step (or tried to type card digits);
- action_failed: an act-stage action failed (act.error);
- spend_cap: a checkout stopped before paying because the total was over the person's limit;
- run_failed: a run ended with every agent failing.
Sent to incident.io's HTTP alert source: POST https://api.incident.io/v2/alert_events/http/{GIST_INCIDENT_SOURCE_ID}
with Authorization: Bearer GIST_INCIDENT_TOKEN. Off unless both are set. Fire-and-forget in the background with a 3 s
timeout: it never blocks or breaks a run. Alerts are built from already-scrubbed events, scrubbed again, and carry
no URLs, screenshots, contact, card, delivery or calendar details.
"""
from __future__ import annotations
import asyncio, os, re, threading

from app.core import events

API = "https://api.incident.io/v2/alert_events/http/{source}"
TIMEOUT = 3.0
_sent: set[str] = set()
_runs: dict[str, dict] = {}       # run -> {"started": set, "failed": set, "answered": set}
TASKS: set = set()


def enabled() -> bool:
    return bool(os.environ.get("GIST_INCIDENT_SOURCE_ID", "").strip() and os.environ.get("GIST_INCIDENT_TOKEN", "").strip())


def _clean(text: str, limit: int = 300) -> str:
    t = events.scrub(str(text or ""), name_parts=True)
    t = re.sub(r"https?://\S+", "[link]", t)          # no screenshots or pages in an alert
    t = " ".join(t.split())
    return t[:limit]


TITLES = {"guardrail": "Gist stopped an agent before an irreversible step",
          "action_failed": "A Gist action failed and needs a person",
          "spend_cap": "A Gist checkout stopped at the spend limit",
          "run_failed": "Every Gist agent in a run failed"}


def alert_for(ev: dict) -> dict | None:
    """The alert an event raises, or None. Keeps a little per-run state to spot a run where every agent failed."""
    run, typ, d = ev.get("run", ""), ev.get("type", ""), ev.get("data") or {}
    st = _runs.setdefault(run, {"started": set(), "failed": set(), "answered": set()})
    src = str(d.get("source") or d.get("id") or "")
    if typ == "agent.started":
        st["started"].add(src)
    elif typ == "agent.answer":
        st["answered"].add(src)
    elif typ == "agent.error":
        st["failed"].add(src)
        err = str(d.get("error") or "")
        low = err.lower()
        if low.startswith(("stopped before an irreversible step", "stopped: tried to type card digits",
                           "stopped before a step that can't be undone", "stopped before typing card details")):
            return {"kind": "guardrail", "source": src, "detail": err}
    elif typ == "act.error":
        err = str(d.get("error") or "")
        kind = "spend_cap" if "limit" in err and "stopped before paying" in err else "action_failed"
        return {"kind": kind, "source": src, "detail": err}
    elif typ == "run.done":
        started = st["started"]
        _runs.pop(run, None)
        if started and not st["answered"] and started <= st["failed"]:
            return {"kind": "run_failed", "source": "run", "detail": f"{len(started)} agents started, all failed"}
    return None


def body(run: str, a: dict) -> dict:
    return {"title": TITLES[a["kind"]],
            "description": _clean(f"{a['detail']} (agent: {a['source']}, run: {run})"),
            "deduplication_key": f"gist-{run}-{a['source']}-{a['kind']}",
            "status": "firing",
            "metadata": {"run": run, "source": a["source"], "kind": a["kind"]}}


async def send(payload: dict) -> int | None:
    """POST one alert. Returns the status code, or None on any error (including the 3 s timeout)."""
    try:
        import httpx
        url = API.format(source=os.environ["GIST_INCIDENT_SOURCE_ID"].strip())
        headers = {"Authorization": f"Bearer {os.environ['GIST_INCIDENT_TOKEN'].strip()}"}
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await asyncio.wait_for(c.post(url, json=payload, headers=headers), TIMEOUT + 0.5)
        return r.status_code
    except Exception:
        return None


def _fire(payload: dict) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        t = loop.create_task(send(payload))
        TASKS.add(t)
        t.add_done_callback(TASKS.discard)
    else:   # called from plain code: a short-lived thread, never blocking the caller
        threading.Thread(target=lambda: asyncio.run(send(payload)), daemon=True).start()


def on_event(ev: dict) -> None:
    a = alert_for(ev)
    if not a or not enabled():
        return
    payload = body(ev.get("run", ""), a)
    if payload["deduplication_key"] in _sent:
        return
    _sent.add(payload["deduplication_key"])
    _fire(payload)


def install() -> None:
    if on_event not in events.LISTENERS:
        events.LISTENERS.append(on_event)
