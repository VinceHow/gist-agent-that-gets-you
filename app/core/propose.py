"""Choices with evidence: turn what the agents found into a ranked proposal, every reason backed by a real finding.

Domain-free. Hard rules are enforced here in code, not only in the prompt:
- a reason survives only if its evidence points at a real finding (by url or source);
- anything that breaks a deal-breaker or goes over a numeric limit goes to ruled_out, never top.
"""
from __future__ import annotations
import asyncio, json, re

from app.core.engine import _fmt, derive
from app.core.intent import Intent
from app.core.model import call_model

PROPOSE_TIMEOUT = 25
PROPOSE_MODEL = "sonnet"
MAX_CHARS = 30000
TOP_N = 3

SYSTEM = """You turn many research agents' findings into a short, honest decision for someone.
Rank the candidates against their brief: deal-breakers and limits first (anything that breaks one goes in
ruled_out with a one-line why), then their priority order. For each of the top candidates give 2-3 reasons in
their own words. Every reason must cite at least one finding by its index and quote the fact it relies on;
never state a fact no finding supports. brief_line must be the exact brief line the reason serves.
Also score each place/group the findings compare (0-10), overall and per priority.
For every candidate, report the numbers it has for each limit (limit_values) and any deal-breakers it breaks."""


def _num(x):
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x)
    m = re.search(r"-?\d[\d,]*\.?\d*", str(x or ""))
    if not m:
        return None
    s = m.group(0).replace(",", "")
    try:
        v = float(s)
    except ValueError:
        return None
    if re.search(r"\d\s*[kK]\b", str(x)):
        v *= 1000
    elif re.search(r"\d\s*(m|M)\b(?!in)", str(x)) and v < 100:
        v *= 1_000_000
    return v


def _brief_lines(pack, intent: Intent) -> list[str]:
    derive(pack, intent)
    lines = list(intent.priorities) + list(intent.deal_breakers) + list(intent.trade_offs)
    for d in pack.dimensions:
        if d.id in intent.values and d.kind not in ("rank",):
            lines.append(f"{d.label}: {_fmt(intent.values[d.id], d.unit)}")
    return list(dict.fromkeys(l for l in lines if l)) or [pack.goal]


def _limits(pack, intent: Intent) -> list[dict]:
    """Numeric answers are upper limits: {id, label, unit, value}."""
    out = []
    for d in pack.dimensions:
        v = intent.values.get(d.id)
        if d.kind == "number" and isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append({"id": d.id, "label": d.label, "unit": d.unit, "value": float(v)})
    return out


def _breaker_words(pack, intent: Intent) -> list[str]:
    out = []
    for d in pack.dimensions:
        if d.id == "deal_breakers" or (d.hint == "toggle_set" and d.kind == "text"):
            v = intent.values.get(d.id)
            out += [str(x) for x in (v if isinstance(v, list) else [v] if v else [])]
    return out


def _is_currency(unit: str) -> bool:
    return bool(unit) and len(unit) == 1 and not unit.isalpha()


def _text_breaks(text: str, words: list[str]) -> list[str]:
    t = text.lower()
    hits = []
    for w in words:
        wl = w.lower()
        for m in re.finditer(re.escape(wl), t):
            before = t[max(0, m.start() - 6):m.start()]
            if not re.search(r"\b(no|not|non)[ -]$", before) or wl.startswith(("no ", "not ")):
                hits.append(w)
                break
    return hits


def _rule_check(c: dict, limits: list[dict], words: list[str], model_vals: dict | None = None,
                model_breaks: list | None = None) -> tuple[str, str] | None:
    """(why, brief_line) if the candidate breaks a hard rule, else None."""
    model_vals = model_vals or {}
    for lim in limits:
        v = model_vals.get(lim["id"])
        if v is None and _is_currency(lim["unit"]):
            v = _num(c.get("price"))
        if v is None:
            facts = c.get("facts") or {}
            if isinstance(facts, dict):
                for k, fv in facts.items():
                    if lim["id"] in str(k).lower() or str(k).lower() in lim["id"]:
                        v = _num(fv)
                        break
        if v is not None and v > lim["value"]:
            return (f"{_fmt(v, lim['unit'])} is over your limit of {_fmt(lim['value'], lim['unit'])}",
                    f"{lim['label']}: no more than {_fmt(lim['value'], lim['unit'])}")
    breaks = [b for b in (model_breaks or []) if b in words]
    blob = json.dumps({k: c.get(k) for k in ("title", "facts")}, ensure_ascii=False, default=str)
    breaks = breaks or _text_breaks(blob, words)
    if breaks:
        return (f"Hard no: {breaks[0]}", f"No: {breaks[0]}")
    return None


def _items(findings: list) -> list[dict]:
    """Flatten every finding into indexable items: {i, source, lens, site, url, shot, subject, summary, ...}."""
    out = []
    for f in findings or []:
        if not isinstance(f, dict):
            continue
        data = f.get("data") or {}
        rows = data.get("findings") if isinstance(data, dict) else None
        rows = rows if isinstance(rows, list) and rows else [data if isinstance(data, dict) else {"summary": data}]
        shots = f.get("shots") or []
        for r in rows:
            r = r if isinstance(r, dict) else {"summary": str(r)}
            out.append({"i": len(out), "source": f.get("source", ""), "lens": f.get("lens", ""),
                        "site": f.get("site", ""), "stage": f.get("stage", ""),
                        "url": r.get("url") or f.get("url", ""), "page": f.get("url", ""),
                        "shot": shots[0] if shots else None, "subject": str(r.get("subject", "")),
                        "summary": str(r.get("summary", "")), "score": r.get("score"),
                        "facts": r.get("facts") if isinstance(r.get("facts"), dict) else {}})
    return out


def _evidence(item: dict, fact: str | None = None) -> dict:
    ev = {"lens": item["lens"], "fact": (fact or item["summary"] or item["subject"])[:300],
          "source": item["site"] or item["source"], "url": item["url"] or item["page"]}
    if item.get("shot"):
        ev["shot"] = item["shot"]
    return ev


def _stage_of(pack, item) -> str:
    if item.get("stage"):
        return item["stage"]
    s = next((s for s in pack.sources if s.get("id") == item["source"]), None)
    return (s or {}).get("stage", "")


# ---------- fallback: no model ----------

def fallback_propose(pack, intent: Intent, findings: list) -> dict:
    items = _items(findings)
    lines = _brief_lines(pack, intent)
    limits, words = _limits(pack, intent), _breaker_words(pack, intent)
    area_items = [it for it in items if _stage_of(pack, it) in ("area", "scout")]
    cand_items = [it for it in items if _stage_of(pack, it) not in ("area", "scout")] or items

    areas = {}
    for it in area_items:
        if not it["subject"]:
            continue
        a = areas.setdefault(it["subject"], {"name": it["subject"], "notes": [], "scores": [], "by": {}})
        a["notes"].append(f"{it['lens']}: {it['summary']}" if it["lens"] else it["summary"])
        sc = _num(it["score"])
        if sc is not None:
            a["scores"].append(sc)
    area_out = sorted(({"name": a["name"], "summary": "; ".join(n for n in a["notes"] if n)[:400],
                        "score": round(sum(a["scores"]) / len(a["scores"]), 1) if a["scores"] else len(a["notes"]),
                        "by_priority": {}} for a in areas.values()), key=lambda a: -a["score"])

    groups = {}
    for it in cand_items:
        key = it["subject"] or it["url"] or f"#{it['i']}"
        groups.setdefault(key, []).append(it)
    top, ruled = [], []
    for key, its in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        first = its[0]
        c = {"title": key, "price": first["facts"].get("price", ""), "area": first["facts"].get("area", ""),
             "url": first["url"], "facts": first["facts"]}
        bad = _rule_check(c, limits, words)
        if bad:
            ruled.append({"title": key, "why": bad[0], "brief_line": bad[1]})
            continue
        if len(top) >= TOP_N:
            continue
        c["reasons"] = [{"text": it["summary"] or it["subject"], "brief_line": lines[0], "evidence": [_evidence(it)]}
                        for it in its[:3] if it["summary"] or it["subject"]]
        if c["reasons"]:
            top.append(c)
    return {"top": top, "areas": area_out, "ruled_out": ruled,
            "note": "Ranked by how much the agents found; reasons are the agents' own summaries."}


# ---------- with the model ----------

async def propose(pack, intent: Intent, findings: list) -> dict:
    base = fallback_propose(pack, intent, findings)
    items = _items(findings)
    if not items:
        return base
    lines = _brief_lines(pack, intent)
    limits, words = _limits(pack, intent), _breaker_words(pack, intent)
    pri = list(intent.priorities)
    compact = [{k: it[k] for k in ("i", "lens", "site", "subject", "summary", "facts", "url") if it.get(k)}
               for it in items]
    blob = json.dumps(compact, ensure_ascii=False, default=str)[:MAX_CHARS]
    user = (f"Their brief (brief_line must be one of these exactly):\n" + "\n".join(f"- {l}" for l in lines)
            + f"\n\nLimits (ids): {json.dumps([{k: l[k] for k in ('id', 'label', 'value', 'unit')} for l in limits])}"
            + f"\nDeal-breakers: {json.dumps(words, ensure_ascii=False)}\n"
            + f"\nFindings (cite by i):\n{blob}")
    lim_ids = [l["id"] for l in limits] or ["none"]
    reason = {"type": "object", "properties": {
        "text": {"type": "string"}, "brief_line": {"type": "string", "enum": lines},
        "evidence": {"type": "array", "items": {"type": "object", "properties": {
            "i": {"type": "integer"}, "fact": {"type": "string"}}, "required": ["i", "fact"]}}},
        "required": ["text", "brief_line", "evidence"]}
    cand = {"type": "object", "properties": {
        "title": {"type": "string"}, "price": {"type": "string"}, "area": {"type": "string"},
        "url": {"type": "string"}, "facts": {"type": "object"},
        "limit_values": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string", "enum": lim_ids}, "value": {"type": "number"}}, "required": ["id", "value"]}},
        "breaks": {"type": "array", "items": {"type": "string"}},
        "reasons": {"type": "array", "items": reason}},
        "required": ["title", "reasons", "limit_values", "breaks"]}
    schema = {"type": "object", "properties": {
        "top": {"type": "array", "items": cand},
        "areas": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "summary": {"type": "string"}, "score": {"type": "number"},
            "by_priority": {"type": "array", "items": {"type": "object", "properties": {
                "priority": {"type": "string", "enum": pri or ["none"]}, "score": {"type": "number"}},
                "required": ["priority", "score"]}}}, "required": ["name", "summary", "score"]}},
        "ruled_out": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"}, "why": {"type": "string"},
            "brief_line": {"type": "string", "enum": lines}}, "required": ["title", "why", "brief_line"]}},
        "note": {"type": "string"}},
        "required": ["top", "areas", "ruled_out", "note"]}
    try:
        out = await asyncio.wait_for(call_model(SYSTEM, user, schema, model=PROPOSE_MODEL,
                                                timeout=PROPOSE_TIMEOUT), PROPOSE_TIMEOUT)
        return _validate(out, items, lines, limits, words, pri, base)
    except Exception:
        return base


def _validate(out, items, lines, limits, words, pri, base) -> dict:
    by_i = {it["i"]: it for it in items}
    top, ruled = [], []
    for r in out.get("ruled_out") or []:
        if isinstance(r, dict) and str(r.get("title", "")).strip():
            ruled.append({"title": str(r["title"]).strip(), "why": str(r.get("why", "")).strip(),
                          "brief_line": r.get("brief_line") if r.get("brief_line") in lines else lines[0]})
    for c in out.get("top") or []:
        if not isinstance(c, dict) or not str(c.get("title", "")).strip():
            continue
        tl = str(c["title"]).strip().lower()
        if not any(it["subject"] and (tl in it["subject"].lower() or it["subject"].lower() in tl) for it in items):
            continue                                    # never propose a candidate no agent found
        vals = {lv.get("id"): _num(lv.get("value")) for lv in c.get("limit_values") or [] if isinstance(lv, dict)}
        bad = _rule_check(c, limits, words, vals, c.get("breaks"))
        if bad:
            ruled.append({"title": c["title"], "why": bad[0], "brief_line": bad[1]})
            continue
        reasons = []
        for r in c.get("reasons") or []:
            ev = []
            for e in r.get("evidence") or []:
                it = by_i.get(e.get("i")) if isinstance(e, dict) else None
                if it and (it["url"] or it["page"] or it["source"]):
                    ev.append(_evidence(it, str(e.get("fact") or "").strip() or None))
            text = str(r.get("text", "")).strip()
            if ev and text:
                reasons.append({"text": text, "brief_line": r.get("brief_line") if r.get("brief_line") in lines
                                else lines[0], "evidence": ev})
        if not reasons:
            continue
        top.append({"title": str(c["title"]).strip(), "price": str(c.get("price") or ""),
                    "area": str(c.get("area") or ""), "url": str(c.get("url") or ""),
                    "facts": c.get("facts") if isinstance(c.get("facts"), dict) else {}, "reasons": reasons})
        if len(top) >= TOP_N:
            break
    if not top:
        return dict(base, ruled_out=base["ruled_out"] or ruled)
    areas = []
    for a in out.get("areas") or []:
        if isinstance(a, dict) and str(a.get("name", "")).strip():
            bp = a.get("by_priority")
            if isinstance(bp, list):
                bp = {x.get("priority"): x.get("score") for x in bp if isinstance(x, dict)}
            bp = bp if isinstance(bp, dict) else {}
            areas.append({"name": str(a["name"]).strip(), "summary": str(a.get("summary", "")).strip(),
                          "score": _num(a.get("score")) or 0,
                          "by_priority": {k: _num(v) or 0 for k, v in bp.items() if k in pri}})
    seen = set()
    ruled = [r for r in ruled if not (r["title"] in seen or seen.add(r["title"]))]
    return {"top": top, "areas": areas or base["areas"], "ruled_out": ruled,
            "note": str(out.get("note") or "").strip()}
