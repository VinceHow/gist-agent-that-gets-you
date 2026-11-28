"""Runs a pack's plan against the intent: stages in order, sources in a stage in parallel, then a synthesis.

Writes the events in the contract as it goes (run.started, stage.started, agent.*, synthesis, run.done).
Domain-free: every word, site and task comes from the pack.
"""
from __future__ import annotations
import asyncio, json, os, re, time
from urllib.parse import urlparse

from app.core import holo
from app.core.events import log_event, scrub
from app.core.guardrails import rules_for
from app.core.model import call_model

MAX_PARALLEL = 5
AGENT_SECONDS = int(os.environ.get("GIST_AGENT_SECONDS", "300"))
CHECK_TOP = 2
STAGES = ["area", "listing", "check"]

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
    ctx["candidates"] = ", ".join((pack.candidates or {}).get("seed", []))
    return ctx


def _plan(pack) -> list[dict]:
    plan = []
    for s in pack.sources:
        base = {"lens": s.get("lens", ""), "name": s.get("name", ""), "stage": s.get("stage", "area")}
        if "{listing_url}" in s.get("url", ""):
            for i in range(CHECK_TOP):
                plan.append({**base, "source": f"{s['id']}-{i + 1}", "url": None})
        else:
            plan.append({**base, "source": s["id"], "url": s.get("url")})
    return plan


async def _run_agent(run_id, pack, src_id, src, task, url, sem, stats, results):
    async with sem:
        agent = src.get("agent") or pack.agent
        try:
            run = await holo.start(src_id, agent, task, pack.result_schema,
                                   max_seconds=int(src.get("max_seconds") or AGENT_SECONDS),
                                   start_url=url, pack=pack)
        except Exception as exc:
            log_event(run_id, "agent.error", {"source": src_id, "error": scrub(str(exc))[:300]})
            return
        _live[(run_id, src_id)] = run
        stats["agents"] += 1
        if url:
            stats["sites"].add(urlparse(url).netloc.removeprefix("www."))
        log_event(run_id, "agent.started", {"source": src_id, "view_url": run.view_url, "url": url})
        t0 = time.monotonic()
        try:
            async for ev in run.events():
                k = ev.get("kind")
                if k == "step":
                    stats["steps"] += 1
                    log_event(run_id, "agent.step", {"source": src_id, "text": ev.get("text", "")})
                elif k == "ask":
                    log_event(run_id, "agent.ask", {"source": src_id, "question": ev.get("question", ""),
                                                    "options": ev.get("options", [])})
                elif k == "answer":
                    results[src_id] = ev.get("data") or {}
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


def _findings(results: dict, ids) -> list[dict]:
    out = []
    for i in ids:
        for f in (results.get(i) or {}).get("findings", []) or []:
            if isinstance(f, dict):
                out.append({**f, "_source": i})
    return out


AREA_SCHEMA = {"type": "object", "properties": {"areas": {"type": "array", "items": {
    "type": "object", "properties": {"name": {"type": "string"}, "summary": {"type": "string"},
                                     "score": {"type": "number"}}, "required": ["name", "summary", "score"]}}},
    "required": ["areas"]}

SYNTH_SCHEMA = {"type": "object", "properties": {
    "top": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "price": {"type": "string"}, "area": {"type": "string"},
        "url": {"type": "string"}, "facts": {"type": "object"},
        "reasons": {"type": "array", "items": {"type": "string"}}},
        "required": ["title", "price", "area", "url", "reasons"]}},
    "areas": AREA_SCHEMA["properties"]["areas"],
    "note": {"type": "string"}}, "required": ["top", "areas", "note"]}


async def _score_areas(pack, intent_txt, results, area_ids) -> list[dict]:
    seeds = (pack.candidates or {}).get("seed", [])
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


async def _synthesise(pack, intent_txt, results, areas, listings) -> dict:
    try:
        out = await call_model(
            "You turn many agents' findings into a short decision. " + pack.synthesis +
            " Use only the findings; never invent a price, link or fact. Reasons are short and in their words.",
            f"What they want:\n{intent_txt}\n\nRanked candidates:\n{json.dumps(areas, default=str)}\n\n"
            f"Options found:\n{json.dumps(listings, default=str)[:10000]}\n\nAll findings:\n"
            + json.dumps(_findings(results, results.keys()), default=str)[:14000],
            SYNTH_SCHEMA, model="sonnet", timeout=25)
        if out.get("top") is not None:
            out.setdefault("areas", areas)
            out["top"] = out["top"][:3]
            return out
    except Exception:
        pass
    top = []
    for f in listings[:3]:
        facts = f.get("facts") or {}
        top.append({"title": f.get("subject", ""), "price": str(facts.get("price", "")),
                    "area": str(facts.get("area", "")), "url": f.get("url", ""), "facts": facts,
                    "reasons": [f.get("summary", "")][:1]})
    return {"top": top, "areas": areas, "note": "Ranked without the summariser; reasons are the agents' own notes."}


async def run_plan(run_id: str, pack, intent) -> None:
    t0 = time.monotonic()
    ctx = _context(pack, intent)
    plan = _plan(pack)
    log_event(run_id, "run.started", {"plan": plan})
    sem = asyncio.Semaphore(MAX_PARALLEL)
    stats = {"agents": 0, "sites": set(), "steps": 0, "holo_steps": 0}
    results: dict[str, dict] = {}
    areas: list[dict] = []
    listings: list[dict] = []
    by_stage = {st: [s for s in pack.sources if s.get("stage") == st] for st in STAGES}

    for stage in STAGES:
        srcs = by_stage.get(stage) or []
        if not srcs:
            continue
        jobs = []
        if stage == "check":
            targets = [l for l in listings if (l.get("url") or "").startswith("http")][:CHECK_TOP]
            if not targets:
                continue
            log_event(run_id, "stage.started", {"stage": stage})
            for s in srcs:
                for i, l in enumerate(targets):
                    c = {**ctx, "listing_url": l["url"]}
                    url = _fill(s.get("url", ""), c)
                    task = _fill(pack.task_template, {**c, "task": _fill(s.get("task", ""), c), "url": url})
                    jobs.append((f"{s['id']}-{i + 1}", s, task, url))
        else:
            log_event(run_id, "stage.started", {"stage": stage})
            for s in srcs:
                url = _fill(s.get("url", ""), ctx)
                task = _fill(pack.task_template, {**ctx, "task": _fill(s.get("task", ""), ctx), "url": url})
                jobs.append((s["id"], s, task, url))
        await asyncio.gather(*[_run_agent(run_id, pack, sid, s, task, url, sem, stats, results)
                               for sid, s, task, url in jobs])
        ids = [j[0] for j in jobs]
        if stage == "area":
            areas = await _score_areas(pack, ctx["intent"], results, ids)
            ctx["areas"] = ", ".join(a["name"] for a in areas[:3]) or ctx["candidates"]
        elif stage == "listing":
            listings = _listings(results, ids)
    ctx.setdefault("areas", ctx["candidates"])

    synth = await _synthesise(pack, ctx["intent"], results, areas, listings)
    log_event(run_id, "synthesis", synth)
    log_event(run_id, "run.done", {"stats": {"agents": stats["agents"], "sites": len(stats["sites"]),
                                             "steps": stats["holo_steps"] or stats["steps"],
                                             "seconds": round(time.monotonic() - t0)}})


async def reply(run_id: str, source: str, text: str) -> None:
    run = _live.get((run_id, source))
    if run is not None:
        log_event(run_id, "agent.step", {"source": source, "text": f"You answered: {text}"[:90]})
        await run.reply(text)


async def replay(run_id: str, recorded_run_id: str, speed: float = 1.0) -> None:
    from app.core import replay as rp
    await rp.replay(run_id, recorded_run_id, speed)
