"""Gist remembers you: preferences and situation, in words, kept in Cognee between journeys.

remember(brief, intent, goal) after the person confirms the brief; recall(goal) -> [str] before planning and the
survey. Cognee's REST API (as served by the cognee package and Cognee Cloud): X-Api-Key header,
POST /api/v1/add (form: raw_data, datasetName), POST /api/v1/cognify ({datasets, run_in_background}),
POST /api/v1/search ({query, search_type, datasets, top_k}).

Config: COGNEE_BASE_URL and COGNEE_API_KEY (secrets like HAI_API_KEY: never logged or sent to the browser).
Off when either is unset. Any error, or recall slower than RECALL_TIMEOUT, gives an empty recall: memory never
blocks a journey. Only preferences and situation are stored, never contact details, payment, delivery, calendar
or anything from the act stage. GIST_FAKE=1 keeps memory in this process instead.
"""
from __future__ import annotations
import asyncio, os, re

from app.core.events import scrub

RECALL_TIMEOUT = 4.0
REMEMBER_TIMEOUT = 20.0
DATASET = os.environ.get("COGNEE_DATASET", "gist_memory")
MARK = "Gist remembers:"            # every stored fact line starts with this, so recall can find ours
MAX_FACTS = 8
# never stored: anything that looks like a way to reach, pay or find the person
PRIVATE = re.compile(r"\[(you|card|redacted)\]|@|\+?\d[\d \-]{8,}\d|\b(card|cvv|iban|sort code|postcode|"
                     r"delivery address|phone|email|calendar|ical|password)\b", re.I)
_fake: list[str] = []               # GIST_FAKE store


def enabled() -> bool:
    return os.environ.get("GIST_FAKE") == "1" or bool(os.environ.get("COGNEE_BASE_URL")
                                                      and os.environ.get("COGNEE_API_KEY"))


def _client():
    import httpx
    return httpx.AsyncClient(base_url=os.environ["COGNEE_BASE_URL"].rstrip("/"),
                             headers={"X-Api-Key": os.environ["COGNEE_API_KEY"]}, timeout=REMEMBER_TIMEOUT)


def _clean(line: str) -> str | None:
    line = " ".join(scrub(str(line), name_parts=True).split())
    if not line or len(line) > 240 or PRIVATE.search(line):
        return None
    return line


def facts_from(brief: dict | None, intent, goal: str = "") -> list[str]:
    """What is worth remembering, as short sentences: situation, priorities, deal-breakers, trade-offs.
    The confirmed intent wins over the brief, so anything the person removed before Go is not kept."""
    b = brief or {}
    out = []
    city = (getattr(intent, "values", {}) or {}).get("city")
    if city:
        out.append(f"Lives or is moving to {city}.")
    if goal:   # their own words; the brief's summary repeats the rest and can carry names
        out.append(f"They were looking for: {goal.strip().rstrip('.')}.")
    pr = [c for c in (_clean(p) for p in (getattr(intent, "priorities", None) or b.get("priorities") or [])) if c]
    if pr:
        out.append("What matters most to them, in order: " + "; ".join(pr[:5]) + ".")
    for d in getattr(intent, "deal_breakers", None) or b.get("deal_breakers") or []:
        d = re.sub(r"^\s*(no|not|never)\s*:\s*", "", str(d), flags=re.I).strip().rstrip(".")
        if d:
            out.append(f"A hard no: {d}.")
    for t in getattr(intent, "trade_offs", None) or b.get("trade_offs") or []:
        out.append(f"Trade-off they make: {str(t).strip().rstrip('.')}.")
    seen, kept = set(), []
    for f in out:
        c = _clean(f)
        if c and c.lower() not in seen:
            seen.add(c.lower())
            kept.append(c)
    return kept[:12]


async def remember(brief: dict | None, intent, goal: str = "") -> int:
    """Store this journey's preferences. Returns how many facts were sent (0 when off or on any error)."""
    if not enabled():
        return 0
    facts = facts_from(brief, intent, goal)
    if not facts:
        return 0
    if os.environ.get("GIST_FAKE") == "1":
        _fake.extend(facts)
        return len(facts)
    text = "\n".join(f"{MARK} {f}" for f in facts)
    try:
        async with _client() as c:
            r = await c.post("/api/v1/add", data={"raw_data": [text], "datasetName": DATASET})
            r.raise_for_status()
            r = await c.post("/api/v1/cognify", json={"datasets": [DATASET], "run_in_background": True})
            r.raise_for_status()
        return len(facts)
    except Exception:
        return 0


def _texts(x) -> list[str]:
    """Every string inside a search response, whatever its nesting."""
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [t for v in x.values() for t in _texts(v)]
    if isinstance(x, list):
        return [t for v in x for t in _texts(v)]
    return []


def _parse(texts: list[str]) -> list[str]:
    out, seen = [], set()
    for t in texts:
        for line in str(t).splitlines():
            if MARK not in line:
                continue
            f = _clean(line.split(MARK, 1)[1])
            if f and f.lower() not in seen:
                seen.add(f.lower())
                out.append(f)
    return out[:MAX_FACTS]


async def _recall(goal: str) -> list[str]:
    if os.environ.get("GIST_FAKE") == "1":
        return list(dict.fromkeys(_fake))[-MAX_FACTS:]
    async with _client() as c:
        r = await c.post("/api/v1/search", json={"query": f"What do we know about this person? {goal}",
                                                 "search_type": "CHUNKS", "datasets": [DATASET], "top_k": 10})
        r.raise_for_status()
        return _parse(_texts(r.json()))


async def recall(goal: str) -> list[str]:
    """What we remember about this person, as short sentences. Empty when off, slow or failing."""
    if not enabled():
        return []
    try:
        return await asyncio.wait_for(_recall(goal), RECALL_TIMEOUT)
    except Exception:
        return []


def forget_fake() -> None:
    _fake.clear()
