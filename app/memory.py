"""Gist remembers you: preferences and situation, in words, kept in Cognee between journeys.

remember(brief, intent, goal) after the person confirms the brief; recall(goal) -> [str] before planning and the
survey. Cognee's REST API (as served by the cognee package and Cognee Cloud): X-Api-Key header,
POST /api/v1/add (multipart: the text as a file part `data`, plus `datasetName`; every server version takes a file,
only newer ones a `raw_data` text field), then POST /api/v1/cognify ({datasets, run_in_background}) so the text
becomes searchable, POST /api/v1/search ({query, search_type, datasets, top_k}).

Config: COGNEE_BASE_URL and COGNEE_API_KEY (secrets like HAI_API_KEY: never logged or sent to the browser).
Off when either is unset. Any error, or recall slower than RECALL_TIMEOUT, gives an empty recall: memory never
blocks a journey. Only preferences and situation are stored, never contact details, payment, delivery, calendar
or anything from the act stage. GIST_FAKE=1 keeps memory in this process instead.
"""
from __future__ import annotations
import asyncio, hashlib, json, logging, os, re, time

from app.core.events import scrub

_log = logging.getLogger("gist.memory")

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


_TRANSPORT = None                   # tests put an httpx.MockTransport here: no real Cognee calls


def _client():
    import httpx
    extra = {"transport": _TRANSPORT} if _TRANSPORT is not None else {}
    return httpx.AsyncClient(base_url=os.environ["COGNEE_BASE_URL"].rstrip("/"), **extra,
                             headers={"X-Api-Key": os.environ["COGNEE_API_KEY"]}, timeout=REMEMBER_TIMEOUT)


def _why(exc: Exception) -> str:
    """A save failure in words we can log: status and Cognee's own message, never the key."""
    resp = getattr(exc, "response", None)
    text = f"{type(exc).__name__}: {exc}"
    if resp is not None:
        try:
            text = f"HTTP {resp.status_code}: {resp.text[:300]}"
        except Exception:
            pass
    key = os.environ.get("COGNEE_API_KEY", "")
    if key:
        text = text.replace(key, "[key]")
    return scrub(text, name_parts=True)[:400]


async def _save(dataset: str, text: str, what: str) -> bool:
    """Add one text to a dataset, then cognify it (search finds nothing until cognify has run). Logs failures."""
    name = f"gist-{what}-{int(time.time())}-{hashlib.sha1(text.encode()).hexdigest()[:8]}.txt"
    try:
        async with _client() as c:
            r = await c.post("/api/v1/add", data={"datasetName": dataset},
                             files=[("data", (name, text.encode("utf-8"), "text/plain"))])
            r.raise_for_status()
            r = await c.post("/api/v1/cognify", json={"datasets": [dataset], "run_in_background": True})
            r.raise_for_status()
        _log.info("memory: saved %s to Cognee dataset %s and started cognify", what, dataset)
        return True
    except Exception as exc:
        _log.warning("memory: saving %s to Cognee dataset %s failed: %s", what, dataset, _why(exc))
        return False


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
        out.append(f"You were looking for: {goal.strip().rstrip('.')}.")
    pr = [c for c in (_clean(p) for p in (getattr(intent, "priorities", None) or b.get("priorities") or [])) if c]
    if pr:
        out.append("What matters most to them, in order: " + "; ".join(pr[:5]) + ".")
    for d in getattr(intent, "deal_breakers", None) or b.get("deal_breakers") or []:
        d = re.sub(r"^\s*(no|not|never)\s*:\s*", "", str(d), flags=re.I).strip().rstrip(".")
        if d:
            out.append(f"A hard no: {d}.")
    for t in getattr(intent, "trade_offs", None) or b.get("trade_offs") or []:
        out.append(f"A trade-off you make: {str(t).strip().rstrip('.')}.")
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
    return len(facts) if await _save(DATASET, text, "memory") else 0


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


# ---------- journey recipes: the shape of a past plan, never the person's answers ----------
RECIPE_DATASET = os.environ.get("COGNEE_RECIPE_DATASET", "gist_recipes")
RECIPE_MARK = "Gist recipe:"
RECIPE_MAX = 3000
_fake_recipes: list[dict] = []


def _safe(x) -> str:
    """A plan's own words, cleaned; anything that looks personal is dropped."""
    s = _clean(str(x or ""))
    return s or ""


def recipe_from(pack, events: list[dict]) -> dict:
    """Plan shape only: title, the questions it asked, its research sites (and whether each agent answered),
    and which key facts actually filled. Built from the pack and the run's events, never from the intent."""
    answered, failed = set(), set()
    for e in events:
        src = str((e.get("data") or {}).get("source") or "")
        if e.get("type") == "agent.answer":
            answered.add(src)
        elif e.get("type") == "agent.error":
            failed.add(src)

    def did(sid: str):
        hits = [s for s in answered | failed if s == sid or s.startswith(sid + "-")]
        if not hits:
            return None                      # never started (cut for budget or time)
        return any(h in answered for h in hits)
    defaults = {inv.get("dimension"): inv.get("default") for inv in getattr(pack, "scripted", None) or []
                if isinstance(inv, dict) and isinstance(inv.get("default"), (int, float, str)) and
                not isinstance(inv.get("default"), bool)}
    fields = []
    for d in getattr(pack, "dimensions", None) or []:
        f = {"id": d.id, "label": _safe(d.label), "widget": d.hint or d.kind}
        if d.unit:
            f["unit"] = _safe(d.unit)
        if d.options:
            f["options"] = [o for o in (_safe(o) for o in list(d.options)[:8]) if o]
        if d.id in defaults:
            f["default"] = _safe(defaults[d.id]) if isinstance(defaults[d.id], str) else defaults[d.id]
        fields.append(f)
    lenses = [{"lens": _safe(s.get("lens")), "site": _safe(s.get("name")), "url": str(s.get("url") or "")[:120],
               "stage": s.get("stage", ""), "answered": did(s["id"])}
              for s in getattr(pack, "sources", None) or [] if s.get("stage") != "scout"]
    synth = next((e["data"] for e in reversed(events) if e.get("type") == "synthesis"), {}) or {}
    filled = sorted({g.get("key") for t in synth.get("top") or [] if isinstance(t, dict)
                     for g in t.get("glance") or [] if isinstance(g, dict) and g.get("value") not in (None, "")})
    r = {"title": _safe(getattr(pack, "title", "")) or "A past journey", "fields": fields, "lenses": lenses,
         "glance_filled": filled}
    while len(json.dumps(r)) > RECIPE_MAX and (r["fields"] or r["lenses"]):   # keep it compact
        (r["fields"] if len(r["fields"]) >= len(r["lenses"]) else r["lenses"]).pop()
    return r


async def remember_recipe(pack, events: list[dict], recipe: dict | None = None) -> bool:
    if not enabled():
        return False
    try:
        r = recipe or recipe_from(pack, events)
    except Exception:
        return False
    if os.environ.get("GIST_FAKE") == "1":
        _fake_recipes.append(r)
        return True
    return await _save(RECIPE_DATASET, f"{RECIPE_MARK} {json.dumps(r)}", "recipe")


def _parse_recipes(texts: list[str]) -> list[dict]:
    out, seen = [], set()
    for t in texts:
        for line in str(t).splitlines():
            if RECIPE_MARK not in line:
                continue
            raw = line.split(RECIPE_MARK, 1)[1].strip()
            try:
                r = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
            except (ValueError, json.JSONDecodeError):
                continue
            if isinstance(r, dict) and r.get("title") and r["title"] not in seen:
                seen.add(r["title"])
                out.append(r)
    return out


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", s.lower())}


async def _recall_recipes(goal: str, n: int) -> list[dict]:
    if os.environ.get("GIST_FAKE") == "1":
        pool = list(_fake_recipes)
    else:
        async with _client() as c:
            res = await c.post("/api/v1/search", json={"query": f"A journey like: {goal}", "search_type": "CHUNKS",
                                                       "datasets": [RECIPE_DATASET], "top_k": 6})
            res.raise_for_status()
            pool = _parse_recipes(_texts(res.json()))
    g = _words(goal)
    pool.sort(key=lambda r: -len(g & _words(r.get("title", "") + " " + " ".join(
        f.get("label", "") for f in r.get("fields") or []))))
    return pool[:n]


SEEDED = __import__("pathlib").Path(__file__).resolve().parents[1] / "docs" / "recipes"


def _seeded(goal: str, n: int) -> list[dict]:
    """Recipes seeded from real runs (docs/recipes), for when Cognee is off, slow or empty."""
    pool = []
    for p in sorted(SEEDED.glob("*.json")) if SEEDED.is_dir() else []:
        try:
            r = json.loads(p.read_text())
        except Exception:
            continue
        if isinstance(r, dict) and r.get("title"):
            pool.append(r)
    g = _words(goal)
    # score on the recipe's title (filler words aside); real-run recipes win over plan-only ones at a tie
    scored = sorted(((len((g - _FILLER) & (_words(r["title"]) - _FILLER)), r) for r in pool),
                    key=lambda x: (-x[0], r_rank(x[1])))
    return [r for sc, r in scored if sc > 0][:n]


_FILLER = {"the", "and", "for", "find", "buy", "get", "need", "near", "around", "under", "with", "our", "new",
           "search", "first", "want", "looking"}


def r_rank(r: dict) -> int:
    return 0 if r.get("source", "real run") == "real run" else 1


def close_match(goal: str, recipe: dict | None) -> bool:
    """Conservative: most of the recipe title's words (at least two) appear in the goal."""
    if not recipe:
        return False
    t = _words(recipe.get("title", "")) - {"the", "and", "for", "find", "buy", "get"}
    hit = t & _words(goal)
    return len(hit) >= 2 and len(hit) >= 0.67 * len(t)


async def recall_recipes(goal: str, n: int = 2) -> list[dict]:
    """The closest past journey recipes (shape only): Cognee first, else the seeded ones. Never blocks."""
    got = []
    if enabled():
        try:
            got = await asyncio.wait_for(_recall_recipes(goal, n), RECALL_TIMEOUT)
        except Exception:
            got = []
    return got or _seeded(goal, n)


def forget_fake_recipes() -> None:
    _fake_recipes.clear()
