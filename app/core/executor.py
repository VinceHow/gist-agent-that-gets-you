"""Runs a pack's plan against the intent: stages in order, sources in a stage in parallel, then a synthesis.

Writes the events in the contract as it goes (run.started, stage.started, agent.*, synthesis, run.done).
Domain-free: every word, site and task comes from the pack.
"""
from __future__ import annotations
import asyncio, json, os, re, time
from urllib.parse import urlparse

from app.core import holo
from app.core.events import log_event, read_events, scrub
from app.core.guardrails import rules_for
from app.core.model import call_model

MAX_AGENTS = int(os.environ.get("GIST_MAX_AGENTS", "3"))   # the H account runs this many agents at once
AGENT_SECONDS = int(os.environ.get("GIST_AGENT_SECONDS", "300"))
CHECK_TOP = 2
MAX_CANDIDATES = 3
LATER_TOP = 2
SCOUT_SECONDS = int(os.environ.get("GIST_SCOUT_SECONDS", "75"))
STAGES = ["area", "listing", "check"]
CHECKIN_WAIT = 0.2 if os.environ.get("GIST_FAKE") == "1" else float(os.environ.get("GIST_CHECKIN_WAIT", "90"))
_sems: dict[int, asyncio.Semaphore] = {}
_last_scout: dict[str, dict] = {}              # pack name -> latest scout.done, for {candidates}


def _slots() -> asyncio.Semaphore:
    """One account-wide limit on live agents, shared by every run in this process (per event loop)."""
    loop = id(asyncio.get_running_loop())
    if loop not in _sems:
        _sems[loop] = asyncio.Semaphore(MAX_AGENTS)
    return _sems[loop]

_live: dict[tuple[str, str], object] = {}      # (run_id, source) -> AgentRun, for replies


class _Safe(dict):
    def __missing__(self, k):
        return "{" + k + "}"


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


def _plan(pack, cands: list[str]) -> list[dict]:
    plan = []
    for s in pack.sources:
        if s.get("stage") == "scout":
            continue
        base = {"lens": s.get("lens", ""), "name": s.get("name", ""), "stage": s.get("stage", "area")}
        if s.get("indicative"):
            base["indicative"] = True
        if s.get("per_candidate") and s.get("stage") != STAGES[0]:
            for i in range(LATER_TOP):     # later stages fan out over the best few found so far
                plan.append({**base, "source": f"{s['id']}-{i + 1}", "url": s.get("url")})
        elif s.get("per_candidate"):
            for c in cands:
                plan.append({**base, "source": f"{s['id']}-{c}", "url": s.get("url"), "candidate": c})
        elif "{listing_url}" in s.get("url", ""):
            for i in range(CHECK_TOP):
                plan.append({**base, "source": f"{s['id']}-{i + 1}", "url": None})
        else:
            plan.append({**base, "source": s["id"], "url": s.get("url")})
    return plan


async def _run_agent(run_id, pack, src_id, src, task, url, sem, stats, results, seconds=None):
    if sem.locked():
        log_event(run_id, "agent.step", {"source": src_id, "text": "Waiting for a free agent"})
    async with sem:
        agent = src.get("agent") or pack.agent
        try:
            run = await holo.start(src_id, agent, task, pack.result_schema,
                                   max_seconds=int(seconds or src.get("max_seconds") or AGENT_SECONDS),
                                   start_url=url, pack=pack)
        except Exception as exc:
            log_event(run_id, "agent.error", {"source": src_id, "error": scrub(str(exc))[:300]})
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
        try:
            async for ev in run.events():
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
                    data = ev.get("data") or {}
                    shots = list(getattr(run, "shots", []) or [])[-3:]
                    if shots:
                        for f in data.get("findings") or []:
                            if isinstance(f, dict):
                                f.setdefault("shots", shots)
                    results[src_id] = data
                    log_event(run_id, "agent.answer", {"source": src_id, "data": results[src_id],
                                                       "seconds": round(time.monotonic() - t0)})
                elif k == "error":
                    log_event(run_id, "agent.error", {"source": src_id, "error": ev.get("error", "")})
        except Exception as exc:
            log_event(run_id, "agent.error", {"source": src_id, "error": scrub(str(exc))[:300]})
        finally:
            _live.pop((run_id, src_id), None)
            real_steps = getattr(run, "steps", None)
            if real_steps is not None:
                stats["holo_steps"] += real_steps


_meta: dict[str, dict] = {}     # source id -> {lens, name}


async def _run_with_fallback(run_id, pack, src_id, src, task, url, sem, stats, results, seconds=None):
    await _run_agent(run_id, pack, src_id, src, task, url, sem, stats, results, seconds)
    fb = src.get("fallback")
    if src_id not in results and isinstance(fb, dict) and fb.get("url"):
        log_event(run_id, "agent.step", {"source": src_id, "text": f"Trying {fb.get('name') or fb['url']} instead"})
        t2 = task.replace(url, fb["url"]).replace(src.get("name", "\0"), fb.get("name", ""))
        await _run_agent(run_id, pack, src_id, {**src, "name": fb.get("name", src.get("name")), "fallback": None},
                         t2, fb["url"], sem, stats, results, seconds)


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
    """Key facts per pick, read from the findings; unknown facts stay None. Never fails the run."""
    if not getattr(pack, "glance", None):
        return synth
    try:
        from app.core.glance import glance
        found = _found(results)
        for t in synth.get("top") or []:
            if isinstance(t, dict):
                t["glance"] = glance(pack, t, found)
    except Exception:
        pass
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
    return out if isinstance(out, dict) and out.get("top") else None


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
                rows.append({"subject": str(k), "summary": f"{f.get('subject', '')}: {v}", "_lens": f.get("_lens", "")})
        else:
            rows.append(f)
    return rows


class _Waiter:
    """Stands in for an agent when the run itself asks the person something."""
    def __init__(self):
        self.q: asyncio.Queue = asyncio.Queue()

    async def reply(self, text: str) -> None:
        await self.q.put(text)


async def _check_in(run_id, pack, intent, ctx, results, ids, stage) -> None:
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
    log_event(run_id, "agent.ask", {"source": "gist", "question": out["question"], "options": opts})
    try:
        ans = await asyncio.wait_for(w.q.get(), CHECKIN_WAIT)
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


async def run_plan(run_id: str, pack, intent) -> None:
    t0 = time.monotonic()
    ctx = _context(pack, intent)
    seeds = _candidate_list(pack, intent)
    plan = _plan(pack, seeds)
    _meta.update({p["source"]: {"lens": p["lens"], "name": p["name"], "stage": p["stage"], "url": p.get("url")}
                  for p in plan})
    log_event(run_id, "run.started", {"plan": plan, "intent": intent.model_dump(mode="json")})
    sem = _slots()
    stats = {"agents": 0, "sites": set(), "steps": 0, "holo_steps": 0}
    results: dict[str, dict] = {}
    areas: list[dict] = []
    listings: list[dict] = []
    by_stage = {st: [s for s in pack.sources if s.get("stage") == st] for st in STAGES}

    for n, stage in enumerate(STAGES):
        srcs = by_stage.get(stage) or []
        if not srcs:
            continue
        if stage == "check":
            targets = [l for l in listings if (l.get("url") or "").startswith("http")][:CHECK_TOP]
            if not targets:
                continue
            jobs = []
            for s in srcs:
                for i, l in enumerate(targets):
                    sid, src, task, url = _jobs(pack, [s], {**ctx, "listing_url": l["url"]})[0]
                    jobs.append((f"{sid}-{i + 1}", src, task, url))
        else:
            if stage == STAGES[0]:
                jobs = _jobs(pack, srcs, ctx, cands=seeds)
            else:
                best = [a["name"] for a in areas[:LATER_TOP]] or seeds[:LATER_TOP]
                jobs = _jobs(pack, srcs, ctx, cands=best, numbered=True)
        log_event(run_id, "stage.started", {"stage": stage})
        await asyncio.gather(*[_run_with_fallback(run_id, pack, sid, s, task, url, sem, stats, results)
                               for sid, s, task, url in jobs])
        ids = [j[0] for j in jobs]
        if stage == "area":
            areas = await _score_areas(pack, ctx["intent"], results, ids, seeds)
            ctx["areas"] = ", ".join(a["name"] for a in areas[:3]) or ctx["candidates"]
        elif stage == "listing":
            listings = _listings(results, ids)
        if stage != STAGES[-1]:
            await _check_in(run_id, pack, intent, ctx, results, ids, stage)

    log_event(run_id, "agent.step", {"source": "gist", "text": "Comparing what we found against your brief…"})
    synth = _add_glance(pack, await _synthesise(pack, ctx["intent"], results, areas, listings, intent), results)
    log_event(run_id, "synthesis", synth)
    done = {"stats": {"agents": stats["agents"], "sites": len(stats["sites"]),
                      "steps": stats["holo_steps"] or stats["steps"], "seconds": round(time.monotonic() - t0)}}
    board = await _scoreboard(pack, intent, read_events(run_id), done)
    if board is not None:
        done["scoreboard"] = board
    log_event(run_id, "run.done", done)


async def _scoreboard(pack, intent, events: list[dict], done: dict):
    """The intent builder's scoreboard (this run against the baseline), when it is there; failures leave it out."""
    try:
        from app.core.scoreboard import scoreboard
    except ImportError:
        return None
    try:
        evs = [e for e in events if e.get("type") != "run.done"] + [{"type": "run.done", "data": done}]
        out = scoreboard(evs, intent, pack=pack)
        return await out if asyncio.iscoroutine(out) else out
    except Exception:
        return None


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
                "data": {"source": "gist", "question": c["question"], "options": opts, "recomputed": True}},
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
    synth = _add_glance(pack, await _synthesise(pack, intent_words(pack, intent), results, areas, listings, intent),
                        results)
    old = next((e["data"] for e in recorded if e["type"] == "run.done"), {"stats": {}})
    done = {"stats": old.get("stats", {})}
    evs = [{**e, "data": synth} if e["type"] == "synthesis" else e for e in recorded]
    board = await _scoreboard(pack, intent, evs, done)
    if board is not None:
        done["scoreboard"] = board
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


async def run_scout(run_id: str, pack, goal: str) -> None:
    """A fast look at the world before any question: a few quick agents, then one condensed picture."""
    srcs = [s for s in pack.sources if s.get("stage") == "scout"]
    _meta.update({s["id"]: {"lens": s.get("lens", ""), "name": s.get("name", "")} for s in srcs})
    ctx = {"goal": goal, "guardrails": "\n".join(f"- {r}" for r in rules_for(pack)),
           "candidates": ", ".join((pack.candidates or {}).get("seed", []))}
    stats = {"agents": 0, "sites": set(), "steps": 0, "holo_steps": 0}
    results: dict[str, dict] = {}
    await asyncio.gather(*[_run_agent(run_id, pack, sid, s, task, url, _slots(), stats, results,
                                      seconds=int(s.get("max_seconds") or SCOUT_SECONDS))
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
