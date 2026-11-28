"""Runs a pack's plan against the intent: stages in order, sources in a stage in parallel, then a synthesis.

Writes the events in the contract as it goes (run.started, stage.started, agent.*, synthesis, run.done).
Domain-free: every word, site and task comes from the pack.
"""
from __future__ import annotations
import asyncio, json, logging, os, re, time, weakref
from urllib.parse import urlparse

from app.core import holo
from app.core.events import log_event, scrub
from app.core.guardrails import rules_for
from app.core.model import call_model

MAX_AGENTS = int(os.environ.get("GIST_MAX_AGENTS", "3"))   # the H account runs this many agents at once
AGENT_SECONDS = int(os.environ.get("GIST_AGENT_SECONDS", "300"))
CHECK_TOP = 2
MAX_CANDIDATES = 3
LATER_TOP = 2
SCOUT_SECONDS = int(os.environ.get("GIST_SCOUT_SECONDS", "75"))
STAGES = ["area", "listing", "check"]
MAX_PER_RUN = int(os.environ.get("GIST_MAX_AGENTS_PER_RUN", "6"))      # agents one run may start, fan-outs included
MAX_MINUTES = float(os.environ.get("GIST_MAX_MINUTES", "6"))           # wall clock for a run's agents
FIRST_SHARE = float(os.environ.get("GIST_FIRST_STAGE_SHARE", "0.55"))   # the first stage is cut at this share
SYNTH_RESERVE = 45 if os.environ.get("GIST_FAKE") != "1" else 0       # seconds kept back for the final ranking
FORCE_GRACE = 35.0


def _min_left() -> float:
    """Below this many seconds left, don't start another stage or agent (a tenth of the cap, at most 25 s)."""
    return min(25.0, MAX_MINUTES * 60 * 0.1)       # after the deadline, how long an agent may take to hand in what it has
CHECKIN_WAIT = 0.2 if os.environ.get("GIST_FAKE") == "1" else float(os.environ.get("GIST_CHECKIN_WAIT", "90"))
_sems: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_last_scout: dict[str, dict] = {}              # pack name -> latest scout.done, for {candidates}


def _slots() -> asyncio.Semaphore:
    """One account-wide limit on live agents, shared by every run in this process (per event loop). Keyed by the
    loop itself, weakly: a new loop never inherits a dead loop's semaphore (and its held slots) through id reuse."""
    loop = asyncio.get_running_loop()
    sem = _sems.get(loop)
    if sem is None:
        sem = _sems[loop] = asyncio.Semaphore(MAX_AGENTS)
    return sem

_live: dict[tuple[str, str], object] = {}      # (run_id, source) -> AgentRun, for replies


class _Safe(dict):
    def __missing__(self, k):      # a placeholder the answers don't fill reads as plain words, never "{x}"
        return "(not given)"


def _fill(text: str, ctx: dict) -> str:
    return text.format_map(_Safe(ctx))


def _fmt_value(v, unit: str = "") -> str:
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{k}: {x}" for k, x in v.items())
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        n = f"{v:,.0f}" if abs(v) >= 1000 else f"{v:g}"
        if unit and len(unit) == 1 and not unit.isalnum():
            return unit + n
        return f"{n} {unit}".strip()
    return str(v)


def intent_words(pack, intent) -> str:
    try:
        from app.core.engine import intent_text
        return intent_text(pack, intent)
    except Exception:
        pass
    lines = [f"Goal: {pack.goal}"]
    for d in pack.dimensions:
        if d.id in intent.values:
            lines.append(f"{d.label}: {_fmt_value(intent.values[d.id], d.unit)}")
    if intent.priorities:
        lines.append("What matters most, in order: " + "; ".join(intent.priorities))
    if intent.deal_breakers:
        lines.append("Deal-breakers: " + "; ".join(intent.deal_breakers))
    if intent.trade_offs:
        lines.append("Trade-offs: " + "; ".join(intent.trade_offs))
    if intent.notes:
        lines.append("Notes: " + intent.notes)
    return "\n".join(lines)


def _context(pack, intent) -> dict:
    ctx = {}
    for d in pack.dimensions:
        if d.id in intent.values:
            ctx[d.id] = _fmt_value(intent.values[d.id], d.unit)
    for k, v in intent.values.items():
        ctx.setdefault(k, _fmt_value(v))
    persona = pack.persona or {}
    for k, v in (persona.get("defaults") or {}).items():
        ctx.setdefault(k, _fmt_value(v))
    ctx.setdefault("city", str(persona.get("city") or ""))
    ctx["intent"] = intent_words(pack, intent)
    ctx["guardrails"] = "\n".join(f"- {r}" for r in rules_for(pack))
    ctx["candidates"] = ", ".join(_candidate_list(pack, intent))
    return ctx


def _candidate_list(pack, intent) -> list[str]:
    """What the first stage compares: the person's picks, else the scout's finds, else the pack's seed."""
    for d in pack.dimensions:
        if getattr(d, "from_scout", False) and isinstance(intent.values.get(d.id), list) and intent.values[d.id]:
            return [str(x) for x in intent.values[d.id]][:MAX_CANDIDATES]
    sc = (_last_scout.get(pack.name) or {}).get("candidates") or []
    return (list(sc) or list((pack.candidates or {}).get("seed", [])))[:MAX_CANDIDATES]


def _fan(s: dict, first: str) -> str:
    """How a source expands: 'cands' (one per candidate), 'later' (best few found), 'check' (top results), 'one'."""
    if "{listing_url}" in s.get("url", ""):
        return "check"
    if s.get("per_candidate"):
        return "cands" if s.get("stage") == first else "later"
    return "one"


def _stage_order(pack) -> list[str]:
    seen = [s.get("stage", "area") for s in pack.sources if s.get("stage") != "scout"]
    known = [st for st in STAGES if st in seen]
    return known + [st for st in dict.fromkeys(seen) if st not in known]


def fit_budget(pack, cands: list[str], limit: int | None = None) -> dict:
    """Trim the plan to at most `limit` agents: fewer candidates, then fewer later fan-outs and checks, then fewer
    sources in the first stage. Returns {cands, later, check, drop:set(source ids), agents}."""
    limit = MAX_PER_RUN if limit is None else limit
    stages = _stage_order(pack)
    first = stages[0] if stages else "area"
    srcs = [s for s in pack.sources if s.get("stage") != "scout"]
    b = {"cands": list(cands), "later": LATER_TOP, "check": CHECK_TOP, "drop": set()}

    def count():
        n = 0
        for s in srcs:
            if s["id"] in b["drop"]:
                continue
            f = _fan(s, first)
            n += {"cands": max(1, len(b["cands"])), "later": b["later"], "check": b["check"]}.get(f, 1)
        return n
    def drop_first_lens():   # keep at least one source in the first stage
        firsts = [x for x in srcs if x.get("stage") == first and x["id"] not in b["drop"]]
        if len(firsts) > 1:
            b["drop"].add(firsts[-1]["id"])
            return True
        return False

    def drop_later():        # a later stage's spare source, else whole later stages, last first
        live = [x for x in srcs if x["id"] not in b["drop"]]
        spare = [x for x in reversed(live) if x.get("stage") != first
                 and sum(1 for y in live if y.get("stage") == x.get("stage")) > 1]
        rest = spare or [x for x in reversed(live) if x.get("stage") != first]
        if rest:
            b["drop"].add(rest[0]["id"])
            return True
        return False
    steps = [lambda: len(b["cands"]) > 2 and b["cands"].pop() is not None,   # compare at least two if we can
             lambda: b["check"] > 1 and b.update(check=b["check"] - 1) is None,
             lambda: b["later"] > 1 and b.update(later=b["later"] - 1) is None,
             drop_first_lens,
             lambda: len(b["cands"]) > 1 and b["cands"].pop() is not None,
             lambda: b["check"] > 0 and b.update(check=0) is None,
             drop_later]
    while count() > limit:
        if not any(step() for step in steps):
            break
    b["agents"] = count()
    return b


def _plan(pack, cands: list[str], budget: dict | None = None) -> list[dict]:
    budget = budget or {"cands": cands, "later": LATER_TOP, "check": CHECK_TOP, "drop": set()}
    first = (_stage_order(pack) or ["area"])[0]
    plan = []
    for s in pack.sources:
        if s.get("stage") == "scout" or s["id"] in budget["drop"]:
            continue
        base = {"lens": s.get("lens", ""), "name": s.get("name", ""), "stage": s.get("stage", "area")}
        if s.get("indicative"):
            base["indicative"] = True
        f = _fan(s, first)
        if f == "later":
            for i in range(budget["later"]):     # later stages fan out over the best few found so far
                plan.append({**base, "source": f"{s['id']}-{i + 1}", "url": s.get("url")})
        elif f == "cands" and budget["cands"]:
            for c in budget["cands"]:
                plan.append({**base, "source": f"{s['id']}-{c}", "url": s.get("url"), "candidate": c})
        elif f == "check":
            for i in range(budget["check"]):
                plan.append({**base, "source": f"{s['id']}-{i + 1}", "url": None})
        else:
            plan.append({**base, "source": s["id"], "url": s.get("url")})
    return plan


async def _run_agent(run_id, pack, src_id, src, task, url, sem, stats, results, seconds=None, deadline=None,
                     floor: float | None = None):
    if sem.locked():
        log_event(run_id, "agent.step", {"source": src_id, "text": "Waiting for a free agent"})
    async with sem:
        agent = src.get("agent") or pack.agent
        own = int(seconds or src.get("max_seconds") or AGENT_SECONDS)
        if deadline is not None:
            left = deadline - time.monotonic()
            if left < (_min_left() if floor is None else floor):   # a short, deliberate cap still starts
                _agent_error(run_id, src_id, "skipped: the run's time is used up")
                return
            own = int(min(own, left))
        try:
            run = await holo.start(src_id, agent, task, pack.result_schema, max_seconds=own,
                                   start_url=url, pack=pack)
        except Exception as exc:
            _agent_error(run_id, src_id, f"{type(exc).__name__}: {exc}")
            return
        _live[(run_id, src_id)] = run
        if src.get("_candidate"):
            _meta.setdefault(src_id, {})["candidate"] = src["_candidate"]
        stats["agents"] += 1
        if url:
            stats["sites"].add(urlparse(url).netloc.removeprefix("www."))
        log_event(run_id, "agent.started", {"source": src_id, "view_url": run.view_url, "url": url,
                                             "lens": src.get("lens", ""), "name": src.get("name", ""),
                                             **({"indicative": True} if src.get("indicative") else {}),
                                             **({"candidate": src["_candidate"]} if src.get("_candidate") else {})})
        t0 = time.monotonic()
        if deadline is not None and hasattr(run, "deadline"):
            run.deadline = deadline          # the agent hands in what it has at the run's deadline
        it = run.events().__aiter__()
        try:
            while True:
                wait = None if deadline is None else max(1.0, deadline + FORCE_GRACE - time.monotonic())
                try:
                    ev = await asyncio.wait_for(it.__anext__(), wait)
                except StopAsyncIteration:
                    break
                except asyncio.TimeoutError:    # past the deadline and the grace: stop it, keep the run going
                    await run.cancel()
                    _agent_error(run_id, src_id, "stopped: the run's time is up")
                    break
                k = ev.get("kind")
                if k == "step":
                    stats["steps"] += 1
                    step = {"source": src_id, "text": ev.get("text", "")}
                    shots = getattr(run, "shots", None)
                    if shots:
                        step["shot"] = shots[-1]
                    log_event(run_id, "agent.step", step)
                elif k == "ask":
                    log_event(run_id, "agent.ask", {"source": src_id, "question": ev.get("question", ""),
                                                    "options": ev.get("options", [])})
                elif k == "answer":
                    data = clean_answer(ev.get("data"))
                    shots = list(getattr(run, "shots", []) or [])[-3:]
                    if shots:
                        for f in data.get("findings") or []:
                            if isinstance(f, dict):
                                f.setdefault("shots", shots)
                    results[src_id] = data
                    log_event(run_id, "agent.answer", {"source": src_id, "data": results[src_id],
                                                       "seconds": round(time.monotonic() - t0)})
                elif k == "error":
                    _agent_error(run_id, src_id, ev.get("error", ""))
        except Exception as exc:
            _agent_error(run_id, src_id, f"{type(exc).__name__}: {exc}")
        finally:
            _live.pop((run_id, src_id), None)
            real_steps = getattr(run, "steps", None)
            if real_steps is not None:
                stats["holo_steps"] += real_steps


def _plain(v):
    """A fact value as something a card can show: scalars stay, lists and objects become short text, None goes."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, dict):
        parts = [str(_plain(x)) for x in v.values() if _plain(x) not in (None, "")]
        return " ".join(parts) or None
    if isinstance(v, (list, tuple)):
        parts = [str(_plain(x)) for x in v if _plain(x) not in (None, "")]
        return ", ".join(parts) or None
    return str(v)


def clean_answer(data) -> dict:
    """Whatever an agent handed in, as {findings: [dict, ...], ...}: prose, a bare list, null fields, facts that
    aren't an object. One odd answer must never stop the run or show 'None' on a card."""
    if isinstance(data, str):
        data = holo.parse_answer(data)
    elif isinstance(data, list):
        data = {"findings": data}
    elif not isinstance(data, dict):
        data = {}
    data = {k: v for k, v in data.items() if v is not None}
    rows = data.get("findings")
    if isinstance(rows, (str, dict)):
        rows = [rows]
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, str) and r.strip():
            r = {"subject": "", "summary": r.strip()}
        if not isinstance(r, dict):
            continue
        r = {k: v for k, v in r.items() if v is not None}
        for k in ("subject", "summary", "url"):
            if k in r and not isinstance(r[k], str):
                r[k] = str(_plain(r[k]) or "")
        facts = r.get("facts")
        if isinstance(facts, dict):
            r["facts"] = {str(k): _plain(v) for k, v in facts.items() if _plain(v) is not None}
        elif "facts" in r:
            extra = str(_plain(facts) or "").strip()
            r.pop("facts")
            if extra:
                r["summary"] = (r.get("summary", "") + " " + extra).strip()
        if r.get("subject") or r.get("summary") or r.get("facts"):
            out.append(r)
    data["findings"] = out
    return data


_meta: dict[str, dict] = {}     # source id -> {lens, name}
_log = logging.getLogger("gist.executor")

# What a person sees when an agent stops: one plain line. The technical cause goes to the server log only.
_PLAIN = [
    (re.compile(r"irreversible", re.I), "Stopped before a step that can't be undone, as it should; carrying on."),
    (re.compile(r"card digits|vault", re.I), "Stopped before typing card details; carrying on."),
    (re.compile(r"time is used up|skipped", re.I), "Skipped: the search ran out of time before this one could start."),
    (re.compile(r"time is up|ran out of time", re.I), "Ran out of time on {site}; using what the others found."),
    (re.compile(r"no free agent", re.I), "No agent was free in time for {site}; carrying on with the other sites."),
    (re.compile(r"without an answer", re.I), "{site} didn't give a clear answer; carrying on with the other sites."),
    (re.compile(r"\blog ?in\b|\bsign ?in\b|\b401\b|unauthori[sz]ed|account required", re.I),
     "{site} wants a login, so we left it; carrying on with the other sites."),
    (re.compile(r"\b403\b|\b429\b|\bblocked\b|captcha|cloudflare|access denied|forbidden|\bbots?\b", re.I),
     "{site} turned our agent away; carrying on with the other sites."),
]


def _plain_error(raw: str, src_id: str) -> str:
    """One friendly line for an agent's failure; never a stack trace, exception name or status code."""
    site = (_meta.get(src_id) or {}).get("name") or "this site"
    for pat, line in _PLAIN:
        if pat.search(raw or ""):
            return line.format(site=site)
    return f"Couldn't finish reading {site}; carrying on with the other sites."


def _agent_error(run_id: str, src_id: str, raw) -> None:
    raw = scrub(str(raw or ""))[:500]
    _log.warning("agent %s in run %s stopped: %s", src_id, run_id, raw)    # detail for us, not the page
    log_event(run_id, "agent.error", {"source": src_id, "error": _plain_error(raw, src_id)})


async def _run_with_fallback(run_id, pack, src_id, src, task, url, sem, stats, results, seconds=None, deadline=None):
    await _run_agent(run_id, pack, src_id, src, task, url, sem, stats, results, seconds, deadline)
    fb = src.get("fallback")
    if src_id not in results and isinstance(fb, dict) and fb.get("url"):
        log_event(run_id, "agent.step", {"source": src_id, "text": f"Trying {fb.get('name') or fb['url']} instead"})
        t2 = task.replace(url, fb["url"]).replace(src.get("name", "\0"), fb.get("name", ""))
        if stats.get("agents", 0) >= stats.get("limit", 10 ** 6):
            return      # the fallback would go over the run's agent budget
        await _run_agent(run_id, pack, src_id, {**src, "name": fb.get("name", src.get("name")), "fallback": None},
                         t2, fb["url"], sem, stats, results, seconds, deadline)


def _findings(results: dict, ids) -> list[dict]:
    out = []
    for i in list(ids):
        m = _meta.get(i, {})
        for f in (results.get(i) or {}).get("findings", []) or []:
            if isinstance(f, dict):
                out.append({**f, "_source": i, "_lens": m.get("lens", ""), "_site": m.get("name", "")})
    return out


AREA_SCHEMA = {"type": "object", "properties": {"areas": {"type": "array", "items": {
    "type": "object", "properties": {"name": {"type": "string"}, "summary": {"type": "string"},
                                     "score": {"type": "number"}}, "required": ["name", "summary", "score"]}}},
    "required": ["areas"]}

async def _score_areas(pack, intent_txt, results, area_ids, seeds) -> list[dict]:
    label = (pack.candidates or {}).get("label", "candidate")
    found = _findings(results, area_ids)
    try:
        out = await call_model(
            f"You compare each {label} against what a person wants, using only the findings given. Score 0-10. "
            f"Return the {label}s best first, one-line summary each quoting the findings.",
            f"What they want:\n{intent_txt}\n\nCandidates: {', '.join(seeds)}\n\nFindings by lens:\n"
            + json.dumps(found, default=str)[:12000], AREA_SCHEMA, timeout=25)
        areas = [a for a in out.get("areas", []) if a.get("name")]
        if areas:
            return sorted(areas, key=lambda a: -float(a.get("score") or 0))
    except Exception:
        pass
    areas = []
    for s in seeds:
        hits = [f.get("summary", "") for f in found if s.lower() in json.dumps(f, default=str).lower()]
        areas.append({"name": s, "summary": "; ".join(hits)[:200] or "No findings yet.", "score": len(hits)})
    return sorted(areas, key=lambda a: -a["score"]) if found else areas


def _listings(results, ids) -> list[dict]:
    seen, out = set(), []
    for f in _findings(results, ids):
        url = f.get("url") or (f.get("facts") or {}).get("url") or ""
        key = url or f.get("subject")
        if key and key not in seen:
            seen.add(key)
            out.append(f)
    return out


EVIDENCE = {"type": "array", "items": {"type": "object", "properties": {
    "lens": {"type": "string"}, "fact": {"type": "string"}, "source": {"type": "string"}, "url": {"type": "string"}},
    "required": ["lens", "fact", "source"]}}

SYNTH_SCHEMA = {"type": "object", "properties": {
    "top": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "price": {"type": "string"}, "area": {"type": "string"},
        "url": {"type": "string"}, "facts": {"type": "object"},
        "reasons": {"type": "array", "items": {"type": "string"}},
        "evidence": EVIDENCE},
        "required": ["title", "price", "area", "url", "reasons", "evidence"]}},
    "areas": AREA_SCHEMA["properties"]["areas"],
    "note": {"type": "string"}}, "required": ["top", "areas", "note"]}

CHECKIN_SCHEMA = {"type": "object", "properties": {
    "conflict": {"type": "boolean"}, "question": {"type": "string"},
    "options": {"type": "array", "items": {"type": "string"}}}, "required": ["conflict", "question", "options"]}


def _evidence_pool(results) -> list[dict]:
    pool = []
    for f in _findings(results, results.keys()):
        fact = f.get("summary") or ""
        if fact:
            pool.append({"lens": f["_lens"], "fact": fact[:240], "source": f["_site"] or f["_source"],
                         "url": f.get("url") or "", "subject": f.get("subject", "")})
    return pool


def _real_evidence(item: dict, pool: list[dict]) -> list[dict]:
    """Keep only evidence that matches a real finding; top up from findings that mention the option or its place."""
    keep = []
    facts = {p["fact"]: p for p in pool}
    for e in item.get("evidence") or []:
        hit = facts.get(e.get("fact", "")) or next(
            (p for p in pool if e.get("fact") and (e["fact"][:60] in p["fact"] or p["fact"][:60] in e["fact"])), None)
        if hit:
            keep.append({k: hit[k] for k in ("lens", "fact", "source", "url")})
    if len(keep) < 2:
        keys = [k.lower() for k in (item.get("area", ""), item.get("title", "")) if k and len(k) > 2]
        for p in pool:
            blob = (p["subject"] + " " + p["fact"]).lower()
            if any(k in blob for k in keys) or (item.get("url") and p["url"] == item.get("url")):
                e = {k: p[k] for k in ("lens", "fact", "source", "url")}
                if e not in keep:
                    keep.append(e)
            if len(keep) >= 4:
                break
    return keep[:5]


def _found(results: dict) -> list[dict]:
    """Agent answers as {source, lens, site, url, stage, candidate, shots, data}, for ranking and glance."""
    found = []
    for sid, data in results.items():
        m = _meta.get(sid, {})
        shots = [x for f in (data.get("findings") or []) if isinstance(f, dict) for x in (f.get("shots") or [])]
        found.append({"source": sid, "lens": m.get("lens", ""), "site": m.get("name", ""), "url": m.get("url") or "",
                      "stage": m.get("stage", ""), "candidate": m.get("candidate"),
                      "shots": list(dict.fromkeys(shots))[:3], "data": data})
    return found


def _add_glance(pack, synth: dict, results: dict) -> dict:
    """Key facts (when the pack lists any) and the photo an agent saw, per pick. Never fails the run."""
    try:
        from app.core.glance import glance, photo
        found = _found(results)
        for t in synth.get("top") or []:
            if not isinstance(t, dict):
                continue
            if getattr(pack, "glance", None):
                t["glance"] = glance(pack, t, found)
            p = photo(t, found)
            if p:
                t["photo"] = p
    except Exception:
        pass
    return synth


_REQ_STOP = {"your", "the", "and", "for", "with", "available", "have", "has", "yes", "not", "any", "its", "this",
             "that", "what", "fits", "fit", "need", "needs", "must"}


def _req_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", str(text).lower()) if w not in _REQ_STOP}


def enforce_brief(pack, intent, synth: dict) -> dict:
    """A pick whose own key facts say it misses something they asked for exactly (a size, a fit, a must-have)
    leaves the shortlist and is listed with the reason. With fewer than three left, the headline says so."""
    try:
        from app.core.engine import requirements, derive
        derive(pack, intent)
        reqs = [f"{label} {value}" for label, value in requirements(pack, intent)]
    except Exception:
        reqs = []
    for d in pack.dimensions:
        reqs += [str(m) for m in intent.values.get(f"{d.id}_musts") or []]
    words = [_req_words(r) for r in reqs]
    top, failed = [], []
    for t in synth.get("top") or []:
        miss = None
        for g in (t.get("glance") or []) if isinstance(t, dict) else []:
            v = g.get("value")
            no = v is False or (isinstance(v, str) and v.strip().lower() in ("no", "false", "not available"))
            if g.get("kind") == "yesno" and no and any(w & _req_words(f"{g.get('label', '')} {g.get('key', '')}")
                                                       for w in words if w):
                miss = f"{g.get('label') or g.get('key')}: No"
                break
        if miss:
            failed.append({"title": t.get("title", ""), "url": t.get("url", ""), "why": miss, "close": True})
        else:
            top.append(t)
    if failed:
        synth["top"] = top
        synth["ruled_out"] = failed + [r for r in synth.get("ruled_out") or [] if isinstance(r, dict)]
    others = [r for r in synth.get("ruled_out") or [] if isinstance(r, dict)]
    n = len(synth.get("top") or [])
    if others and n == 0:
        synth["headline"] = "Nothing fits everything you asked for yet; the closest ones are below, with what each misses."
    elif others and n < 3:
        synth["headline"] = (f"Only {'one fits' if n == 1 else 'two fit'} everything you asked for; "
                             f"here's why the others didn't.")
    return synth


PHOTO_CHECK_SECONDS = 6
CHECK_PHOTOS = os.environ.get("GIST_FAKE") != "1"      # fakes never touch the network


async def check_photos(synth: dict) -> dict:
    """Keep a pick's photo only if it loads as an image; otherwise the card falls back to the agent's own
    screenshot of that page, else the no-photo card. Never an image nobody checked."""
    picks = [t for t in synth.get("top") or [] if isinstance(t, dict)]
    urls = {u for t in picks for u in (t.get("photo"), (t.get("facts") or {}).get("photo")) if isinstance(u, str) and u}
    if not urls or not CHECK_PHOTOS:
        return synth
    try:
        from app import photos
        ok = await asyncio.wait_for(asyncio.gather(*[photos.verify(u) for u in urls], return_exceptions=True),
                                    PHOTO_CHECK_SECONDS + 1)
        good = {u for u, r in zip(urls, ok) if r is True}
    except Exception:
        good = set()
    for t in picks:
        if t.get("photo") not in good:
            t.pop("photo", None)
        facts = t.get("facts")
        if isinstance(facts, dict) and facts.get("photo") and facts["photo"] not in good:
            facts.pop("photo", None)
    return synth


async def _propose(pack, intent, results) -> dict | None:
    """The shared synthesis helper, when present: evidence-checked picks with reasons tied to the brief."""
    try:
        from app.core.propose import propose
    except ImportError:
        return None
    found = _found(results)
    try:
        out = await propose(pack, intent, found)
    except Exception:
        return None
    if not isinstance(out, dict) or not isinstance(out.get("top"), list):
        return None
    # An empty shortlist from the checked ranking is the honest answer when the plan searched a marketplace
    # (nothing found there, or nothing passed the brief). A research-only plan (a route, advice) ranks its research
    # instead, in the summariser, which never runs on an empty pool.
    if not out["top"] and not any(s.get("stage") == "listing" for s in pack.sources):
        return None
    return out


async def _synthesise(pack, intent_txt, results, areas, listings, intent=None) -> dict:
    if intent is not None:
        out = await _propose(pack, intent, results)
        if out is not None:
            if not out.get("areas"):
                out["areas"] = areas
            for t in out["top"]:   # flatten evidence for readers that expect it on the pick itself
                if "evidence" not in t:
                    t["evidence"] = [e for r in t.get("reasons") or [] if isinstance(r, dict)
                                     for e in r.get("evidence") or []][:5]
            return out
    pool = _evidence_pool(results)
    if not pool and not listings:          # nothing came back: no picks, never invented ones
        return {"top": [], "areas": areas, "note": "",
                "headline": "The sites didn't give us anything we could use this time, so there are no picks yet."}
    try:
        out = await call_model(
            "You turn many agents' findings into a short decision. " + pack.synthesis +
            " Use only the findings; never invent a price, link or fact. Reasons are short and in their words. "
            "For each pick, evidence lists findings copied word for word from the pool, with their lens, source and url.",
            f"What they want:\n{intent_txt}\n\nRanked candidates:\n{json.dumps(areas, default=str)}\n\n"
            f"Options found:\n{json.dumps(listings, default=str)[:10000]}\n\nEvidence pool:\n"
            + json.dumps(pool, default=str)[:14000],
            SYNTH_SCHEMA, model="sonnet", timeout=25)
        if out.get("top") is not None:
            out.setdefault("areas", areas)
            out["top"] = out["top"][:3]
            for t in out["top"]:
                t["evidence"] = _real_evidence(t, pool)
            return out
    except Exception:
        pass
    top = []
    for f in listings[:3]:
        facts = f.get("facts") or {}
        t = {"title": f.get("subject", ""), "price": str(facts.get("price", "")),
             "area": str(facts.get("area", "")), "url": f.get("url", ""), "facts": facts,
             "reasons": [f.get("summary", "")][:1]}
        t["evidence"] = _real_evidence(t, pool)
        top.append(t)
    return {"top": top, "areas": areas, "note": "Ranked without the summariser; reasons are the agents' own notes."}


def _rows_for_check(found: list[dict]) -> list[dict]:
    """Findings as rows for the check-in; a fact table keyed by candidate becomes one row per candidate."""
    rows = []
    for f in found:
        f = {k: v for k, v in f.items() if k != "shots"}
        facts = f.get("facts")
        if isinstance(facts, dict) and len(facts) > 1 and all(isinstance(v, (str, int, float)) for v in facts.values()):
            for k, v in facts.items():
                rows.append({"subject": str(k), "summary": f"{f.get('subject', '')}: {v}", "_lens": f.get("_lens", ""),
                             **{m: f[m] for m in ("_source", "_site", "url") if f.get(m)}})
        else:
            rows.append(f)
    return rows


def _ask_extras(c: dict, opts: list[str]) -> dict:
    """The check-in as the screen shows it: question, options (first is recommended), and when known what each
    option does, the finding behind it and the limit against what was found."""
    out = {"question": c["question"], "options": opts, "recommended": 0}
    cons = c.get("consequences") or []
    if len(cons) >= len(opts):
        out["consequences"] = cons[:len(opts)]
    for k in ("evidence", "clash"):
        if isinstance(c.get(k), dict) and c[k]:
            out[k] = c[k]
    return out


class _Waiter:
    """Stands in for an agent when the run itself asks the person something."""
    def __init__(self):
        self.q: asyncio.Queue = asyncio.Queue()

    async def reply(self, text: str) -> None:
        await self.q.put(text)


async def _check_in(run_id, pack, intent, ctx, results, ids, stage, wait: float | None = None) -> None:
    """Between stages: does anything found so far clash with the brief? If so, ask once and fold the answer in."""
    found = _findings(results, ids)
    if not found:
        return
    try:
        from app.core.checkin import find_conflict
    except ImportError:
        find_conflict = None
    if find_conflict is not None:
        c = await find_conflict(pack, intent, _rows_for_check(found))
        out = {"conflict": bool(c), **(c or {})}
    else:
        try:
            out = await call_model(
                "You check agents' findings against a person's brief. Only flag a real clash with a deal-breaker or "
                "a hard limit (for example nothing meets two limits together). If there is one, write one short "
                "question with two or three concrete options, the most sensible first. Otherwise conflict is false.",
                f"Brief:\n{ctx['intent']}\n\nFindings after the {stage} stage:\n"
                + json.dumps(found, default=str)[:12000], CHECKIN_SCHEMA, timeout=20)
        except Exception:
            return
    if not out.get("conflict") or not out.get("question"):
        return
    opts = [o for o in out.get("options") or [] if o][:3] or ["Carry on as planned"]
    w = _Waiter()
    _live[(run_id, "gist")] = w
    limit = CHECKIN_WAIT if wait is None else wait
    log_event(run_id, "agent.ask", {"source": "gist", **_ask_extras(out, opts), "wait": round(limit)})
    try:
        ans = await asyncio.wait_for(w.q.get(), limit)
    except asyncio.TimeoutError:
        ans = opts[0]
        log_event(run_id, "agent.step", {"source": "gist", "text": f"No answer, going with: {ans}"[:90]})
    finally:
        _live.pop((run_id, "gist"), None)
    intent.notes = (intent.notes + "\n" if intent.notes else "") + f"Asked mid-search: {out['question']} They said: {ans}"
    ctx["intent"] = intent_words(pack, intent)


def _jobs(pack, srcs, ctx, template=None, cands=None, numbered=False):
    jobs = []
    for s in srcs:
        if s.get("per_candidate") and cands:
            for i, c in enumerate(cands):
                c2 = {**ctx, "candidate": c}
                sid, src, task, url = _jobs(pack, [{**s, "per_candidate": False}], c2, template)[0]
                jobs.append((f"{s['id']}-{i + 1}" if numbered else f"{s['id']}-{c}", {**s, "_candidate": c}, task, url))
            continue
        url = _fill(s.get("url", ""), ctx)
        task = _fill(template or pack.task_template, {**ctx, "task": _fill(s.get("task", ""), ctx), "url": url})
        jobs.append((s["id"], s, task, url))
    return jobs


_recipe_tasks: set = set()


def _bg_recipe(pack, run_id: str) -> None:
    """Remember this journey's shape (never the person's answers) for planning the next one. Never blocks."""
    try:
        from app import memory
        from app.core.events import read_events
        t = asyncio.create_task(memory.remember_recipe(pack, read_events(run_id)))
        _recipe_tasks.add(t)
        t.add_done_callback(_recipe_tasks.discard)
    except Exception:
        pass


async def run_plan(run_id: str, pack, intent) -> None:
    t0 = time.monotonic()
    ctx = _context(pack, intent)
    budget = fit_budget(pack, _candidate_list(pack, intent))
    end = t0 + MAX_MINUTES * 60
    checks = [s for s in pack.sources if s.get("stage") != "scout" and s["id"] not in budget["drop"]
              and _fan(s, (_stage_order(pack) or ["area"])[0]) == "check"] if budget["check"] else []
    check_reserve = min(45.0, MAX_MINUTES * 60 * 0.1) if checks else 0.0   # checks also use whatever is left
    deadline = end - SYNTH_RESERVE - check_reserve   # all research ends here; ranking, then checks on the picks
    first_cut = min(deadline, t0 + MAX_MINUTES * 60 * FIRST_SHARE)   # the first stage hands in by here, so the
                                                                     # next stage (e.g. the listings) always runs
    seeds = budget["cands"]
    ctx["candidates"] = ", ".join(seeds) or ctx.get("candidates", "")
    plan = _plan(pack, seeds, budget)
    _meta.update({p["source"]: {"lens": p["lens"], "name": p["name"], "stage": p["stage"], "url": p.get("url")}
                  for p in plan})
    log_event(run_id, "run.started", {"plan": plan, "intent": intent.model_dump(mode="json"),
                                      "budget": {"agents": MAX_PER_RUN, "minutes": MAX_MINUTES}})
    sem = _slots()
    stats = {"agents": 0, "sites": set(), "steps": 0, "holo_steps": 0, "limit": MAX_PER_RUN}
    results: dict[str, dict] = {}
    areas: list[dict] = []
    listings: list[dict] = []
    stages = _stage_order(pack)
    first = stages[0] if stages else None
    by_stage = {st: [s for s in pack.sources if s.get("stage") == st and s["id"] not in budget["drop"]]
                for st in stages}

    later_planned = sum(1 for p in plan if p["stage"] != first and p["stage"] not in
                        {c.get("stage") for c in checks})

    for stage in stages:
        srcs = by_stage.get(stage) or []
        if not srcs:
            continue
        is_first = stage == first
        stage_end = first_cut if is_first and len(stages) > 1 else deadline
        if not is_first:      # a later stage is never skipped while the run has any time before the ranking
            stage_end = max(stage_end, min(end - SYNTH_RESERVE, time.monotonic() + 2 * _min_left()))
        if stage_end - time.monotonic() < (_min_left() if is_first else _min_left() / 5):
            log_event(run_id, "agent.step", {"source": "gist", "text": f"Out of time, skipping the {stage} stage"})
            continue
        jobs = []
        for s in srcs:
            f = _fan(s, first)
            if f == "check":
                continue                  # checks run on the final picks, after the ranking
            elif f == "later":
                best = ([a["name"] for a in areas] or seeds)[:budget["later"]]
                jobs += _jobs(pack, [s], ctx, cands=best, numbered=True)
            else:
                jobs += _jobs(pack, [s], ctx, cands=seeds)
        jobs = jobs[:max(0, MAX_PER_RUN - stats["agents"])]
        if not jobs:
            continue
        # keep the later stages' agent slots: a first-stage fallback never takes them
        stats["limit"] = MAX_PER_RUN - (later_planned if is_first else 0)
        log_event(run_id, "stage.started", {"stage": stage})
        await asyncio.gather(*[_run_with_fallback(run_id, pack, sid, s, task, url, sem, stats, results,
                                                  deadline=stage_end)
                               for sid, s, task, url in jobs])
        stats["limit"] = MAX_PER_RUN
        ids = [j[0] for j in jobs]
        if stage == first:
            try:          # short: the next stage is waiting
                areas = await asyncio.wait_for(_score_areas(pack, ctx["intent"], results, ids, seeds), 15)
            except asyncio.TimeoutError:
                areas = []
            ctx["areas"] = ", ".join(a["name"] for a in areas[:3]) or ctx["candidates"]
        elif any(_fan(s, first) != "check" for s in srcs):
            listings = _listings(results, ids) or listings
        if stage != stages[-1] and deadline - time.monotonic() > 2 * _min_left():
            await _check_in(run_id, pack, intent, ctx, results, ids, stage,      # a question may not eat the
                            wait=min(CHECKIN_WAIT, max(5.0, (deadline - time.monotonic()) * 0.25)))   # next stage

    log_event(run_id, "agent.step", {"source": "gist", "text": "Comparing what we found against your brief…"})
    synth = await check_photos(enforce_brief(pack, intent, _add_glance(
        pack, await _synthesise(pack, ctx["intent"], results, areas, listings, intent), results)))
    log_event(run_id, "synthesis", synth)
    picks = [t for t in synth.get("top") or [] if isinstance(t, dict) and str(t.get("url", "")).startswith("http")]
    picks = picks[:min(budget["check"], max(0, MAX_PER_RUN - stats["agents"]))]
    if checks and picks and end - time.monotonic() > _min_left():
        jobs = []
        for i, t in enumerate(picks):
            sid, src, task, url = _jobs(pack, [checks[0]], {**ctx, "listing_url": t["url"], "title": t.get("title", "")})[0]
            jobs.append((f"{sid}-{i + 1}", src, task, url))
            _meta.setdefault(f"{sid}-{i + 1}", {}).update(url=t["url"], stage=checks[0].get("stage", "check"))
        log_event(run_id, "stage.started", {"stage": checks[0].get("stage", "check")})
        await asyncio.gather(*[_run_agent(run_id, pack, sid, s, task, url, sem, stats, results, deadline=end)
                               for sid, s, task, url in jobs])
        if any(j[0] in results for j in jobs):     # the same picks, now with what their own pages say
            synth = await check_photos(enforce_brief(pack, intent, _add_glance(pack, synth, results)))
            synth["checked"] = [j[0] for j in jobs if j[0] in results]
            log_event(run_id, "synthesis", synth)
    done = {"stats": {"agents": stats["agents"], "sites": len(stats["sites"]),
                      "steps": stats["holo_steps"] or stats["steps"], "seconds": round(time.monotonic() - t0)}}
    log_event(run_id, "run.done", done)
    _bg_recipe(pack, run_id)


async def recompute_checkins(pack, intent, recorded: list[dict], reply: str | None = None) -> list[dict]:
    """Re-run the between-stage check-in on a recording's findings and insert any question (and an answer) after
    the stage it belongs to. Inserted events carry recomputed: true. The answer is folded into the intent."""
    try:
        from app.core.checkin import find_conflict
    except ImportError:
        return recorded
    plan = next((e["data"].get("plan") or [] for e in recorded if e["type"] == "run.started"), [])
    stage_of = {p["source"]: p.get("stage", "") for p in plan}
    _meta.update({p["source"]: {"lens": p.get("lens", ""), "name": p.get("name", ""), "stage": p.get("stage", ""),
                                "url": p.get("url")} for p in plan})
    evs = [e for e in recorded if not (e["data"].get("recomputed"))]
    for stage in STAGES[:-1]:
        answers = [(i, e) for i, e in enumerate(evs) if e["type"] == "agent.answer"
                   and stage_of.get(e["data"].get("source")) == stage]
        if not answers:
            continue
        results = {e["data"]["source"]: e["data"].get("data") or {} for _, e in answers}
        c = await find_conflict(pack, intent, _rows_for_check(_findings(results, results.keys())))
        if not c:
            continue
        opts = c.get("options") or ["Carry on as planned"]
        ans = reply if reply in opts else next((o for o in opts if reply and reply.lower() in o.lower()), opts[0])
        last_i, last = answers[-1]
        t = last["t"]
        run = last.get("run")
        ins = [{"t": t + 0.5, "run": run, "type": "agent.ask",
                "data": {"source": "gist", **_ask_extras(c, opts), "recomputed": True}},
               {"t": t + 6.0, "run": run, "type": "agent.step",
                "data": {"source": "gist", "text": f"You answered: {ans}"[:90], "recomputed": True}}]
        nxt = next((i for i in range(last_i + 1, len(evs)) if evs[i]["type"] in ("stage.started", "synthesis")), len(evs))
        evs = evs[:nxt] + ins + evs[nxt:]
        intent.notes = (intent.notes + "\n" if intent.notes else "") + f"Asked mid-search: {c['question']} They said: {ans}"
    return evs


async def resynthesise(pack, intent, recorded: list[dict]) -> tuple[dict, dict]:
    """Rebuild the synthesis (and run.done) from a recording's agent answers, with no agents run."""
    results, plan = {}, []
    for ev in recorded:
        if ev["type"] == "run.started":
            plan = ev["data"].get("plan") or []
        elif ev["type"] == "agent.answer":
            results[ev["data"]["source"]] = ev["data"].get("data") or {}
    _meta.update({p["source"]: {"lens": p.get("lens", ""), "name": p.get("name", ""), "stage": p.get("stage", ""),
                                "url": p.get("url")} for p in plan})
    by = lambda st: [p["source"] for p in plan if p.get("stage") == st and p["source"] in results]
    areas = await _score_areas(pack, intent_words(pack, intent), results, by(STAGES[0]), _candidate_list(pack, intent))
    listings = _listings(results, by("listing"))
    for ev in recorded:
        if ev["type"] == "agent.started" and ev["data"].get("candidate"):
            _meta.setdefault(ev["data"]["source"], {})["candidate"] = ev["data"]["candidate"]
    synth = await check_photos(enforce_brief(pack, intent, _add_glance(
        pack, await _synthesise(pack, intent_words(pack, intent), results, areas, listings, intent), results)))
    old = next((e["data"] for e in recorded if e["type"] == "run.done"), {"stats": {}})
    done = {"stats": old.get("stats", {})}   # no scoreboard: the side-by-side was dropped
    return synth, done


SCOUT_TEMPLATE = """{task}
Start at {url}. Be fast: skip cookie banners, read only what you need, finish within a minute.
Rules you must follow:
{guardrails}
Answer in the JSON shape you were given: one finding per fact, with the page url where you saw it."""


def _scout_schema(pack) -> dict:
    nums = [d.id for d in pack.dimensions if d.kind == "number"]
    return {"type": "object", "properties": {
        "facts": {"type": "array", "items": {"type": "object", "properties": {
            "fact": {"type": "string"}, "source": {"type": "string"}, "url": {"type": "string"}},
            "required": ["fact", "source"]}},
        "candidates": {"type": "array", "items": {"type": "string"}},
        "ranges": {"type": "array", "items": {"type": "object", "properties": {
            "dimension": {"type": "string", "enum": nums or ["none"]}, "min": {"type": "number"},
            "max": {"type": "number"}, "typical": {"type": "number"}},
            "required": ["dimension", "min", "max", "typical"]}}},
        "required": ["facts", "candidates", "ranges"]}


async def run_scout(run_id: str, pack, goal: str, cap: float | None = None) -> None:
    """A fast look at the world before any question: a few quick agents, then one condensed picture.
    With cap, every scout agent hands in what it has after that many seconds (a past journey covers the rest)."""
    srcs = [s for s in pack.sources if s.get("stage") == "scout"]
    _meta.update({s["id"]: {"lens": s.get("lens", ""), "name": s.get("name", "")} for s in srcs})
    ctx = {"goal": goal, "city": str((pack.persona or {}).get("city") or ""), "guardrails": "\n".join(f"- {r}" for r in rules_for(pack)),
           "candidates": ", ".join((pack.candidates or {}).get("seed", []))}
    stats = {"agents": 0, "sites": set(), "steps": 0, "holo_steps": 0}
    results: dict[str, dict] = {}
    deadline = time.monotonic() + cap if cap else None
    await asyncio.gather(*[_run_agent(run_id, pack, sid, s, task, url, _slots(), stats, results,
                                      seconds=int(min(cap or 10 ** 6, s.get("max_seconds") or SCOUT_SECONDS)),
                                      deadline=deadline, floor=1.0 if cap else None)
                           for sid, s, task, url in _jobs(pack, srcs, ctx, SCOUT_TEMPLATE)])
    found = _findings(results, results.keys())
    seed = list((pack.candidates or {}).get("seed", []))
    label = (pack.candidates or {}).get("label", "candidate")
    data = None
    if found:
        try:
            nums = [f"{d.id} ({d.label}, {d.unit})" for d in pack.dimensions if d.kind == "number"]
            out = await call_model(
                f"Condense quick web findings into a picture of the world for someone with this goal. facts: 4-6 "
                f"short, concrete facts, each with the site it came from and its url. candidates: 5-8 {label} names "
                f"found. ranges: realistic min/max/typical for these numbers where the findings support it: "
                f"{', '.join(nums)}. Use only the findings.",
                f"Goal: {goal}\n\nFindings:\n" + json.dumps(found, default=str)[:12000],
                _scout_schema(pack), timeout=15)
            data = {"facts": out.get("facts") or [], "candidates": out.get("candidates") or seed,
                    "ranges": {r["dimension"]: {k: r[k] for k in ("min", "max", "typical")}
                               for r in out.get("ranges") or [] if r.get("dimension") and pack.dimension(r["dimension"])}}
        except Exception:
            data = None
    if data is None:
        data = {"facts": [{"fact": (f.get("summary") or "")[:200], "source": f["_site"] or f["_source"],
                           "url": f.get("url") or ""} for f in found[:6] if f.get("summary")],
                "candidates": seed, "ranges": {}}
    _last_scout[pack.name] = data
    log_event(run_id, "scout.done", data)


async def reply(run_id: str, source: str, text: str) -> None:
    run = _live.get((run_id, source))
    if run is not None:
        log_event(run_id, "agent.step", {"source": source, "text": f"You answered: {text}"[:90]})
        await run.reply(text)


async def replay(run_id: str, recorded_run_id: str, speed: float = 1.0) -> None:
    from app.core import replay as rp
    await rp.replay(run_id, recorded_run_id, speed)
