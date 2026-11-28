"""Check-ins: between stages, test what the agents found against the brief and ask one sharp question if they clash.

Domain-free: the pack and the intent carry every domain word. Any model failure or timeout means no check-in.
"""
from __future__ import annotations
import asyncio, json, re

from app.core.engine import intent_text
from app.core.intent import Intent
from app.core.model import call_model

CHECKIN_TIMEOUT = 10
CHECKIN_MODEL = "sonnet"
MAX_FINDINGS_CHARS = 12000

SYSTEM = """You check what research agents found against what someone asked for, before the next stage starts.
Only flag a real conflict: their hard limits or deal-breakers cannot all be met by what was found
(for example nothing meets two limits together), or their top priority is not available at all.
Small gaps, missing data or things that are merely less than ideal are NOT conflicts.
If there is a conflict, ask ONE short, plain question (under 25 words) that names the clash with a real number or
name from the findings, and give 2 or 3 concrete options (each under 10 words) they can tap, e.g. relax one limit,
relax the other, or keep looking. Otherwise set conflict to false.
Also give, for each option in the same order, one short consequence (under 12 words) saying what happens next if they
pick it, e.g. "We stop looking there". And give evidence: the one finding that shows the clash, with the site it came
from, e.g. "Google Maps: Macclesfield to Piccadilly, 45 min"."""

SCHEMA = {"type": "object", "properties": {
    "conflict": {"type": "boolean"},
    "question": {"type": "string"},
    "options": {"type": "array", "items": {"type": "string"}},
    "consequences": {"type": "array", "items": {"type": "string"}},
    "evidence": {"type": "string"}},
    "required": ["conflict", "question", "options"]}


# ---------- deterministic pre-check: a found number over a hard limit always triggers a check-in ----------

def _rows(data) -> list[dict]:
    if isinstance(data, dict):
        if isinstance(data.get("findings"), list):
            return [r for r in data["findings"] if isinstance(r, dict)]
        if isinstance(data.get("data"), (dict, list)):
            return _rows(data["data"])
        lists = [v for v in data.values() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)]
        return max(lists, key=len) if lists else [data]
    if isinstance(data, list):
        out = []
        for x in data:
            out += _rows(x) if isinstance(x, dict) and ("findings" in x or "data" in x) else \
                ([x] if isinstance(x, dict) else [])
        return out
    return []


def _n(s: str) -> float | None:
    m = re.match(r"(\d[\d,]*\.?\d*)\s*([kKmM](?![a-zA-Z]))?", s.strip())
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * {"k": 1e3, "m": 1e6}.get((m.group(2) or "").lower(), 1)


def _values_for(row: dict, dim) -> list[float]:
    """Numbers in this row carrying the dimension's unit, or in facts named after the dimension or unit."""
    unit = dim.unit
    vals = []
    facts = row.get("facts") if isinstance(row.get("facts"), dict) else {}
    for k, v in {**{k: v for k, v in row.items() if k != "facts"}, **facts}.items():
        kl = str(k).lower()
        money = bool(unit) and not unit.isalpha() and str(v).strip().startswith(unit)
        if money:
            n = _n(str(v).strip()[len(unit):])
            if n is not None:
                vals.append(n)
        elif (unit.isalpha() and unit.lower() in kl) or dim.id in kl or kl in dim.id:
            n = v if isinstance(v, (int, float)) and not isinstance(v, bool) else _n(str(v)) if v else None
            if n is not None:
                vals.append(float(n))
    text = " ".join(str(row.get(k, "")) for k in ("summary", "subject", "text", "description"))
    if unit.isalpha():
        pat = r"(\d[\d,]*\.?\d*)\s*" + re.escape(unit) + r"[a-z]*\b"
        vals += [float(m.replace(",", "")) for m in re.findall(pat, text, re.I)]
    elif unit:
        pat = re.escape(unit) + r"\s*(\d[\d,]*\.?\d*\s*[kKmM]?)"
        vals += [v for v in (_n(m) for m in re.findall(pat, text)) if v is not None]
    return vals


def _keyed_values(row: dict, dim) -> list[tuple[str, float]]:
    """Facts whose keys are candidate names and whose values carry the unit: [(name, value, text)]."""
    facts = row.get("facts") if isinstance(row.get("facts"), dict) else {}
    out = []
    for k, v in facts.items():
        kl = str(k).lower()
        if (dim.unit.isalpha() and dim.unit.lower() in kl) or dim.id in kl or kl in dim.id or not str(k)[:1].isupper():
            continue                          # field names (price, minutes) are not candidate names
        vals = _values_for({"summary": str(v)}, dim)
        if vals:
            out.append((str(k).strip(), max(vals), f"{str(k).strip()}: {v}"))
    return out


def _fmtn(v: float, unit: str) -> str:
    n = int(v) if float(v).is_integer() else v
    s = f"{n:,}" if isinstance(n, int) and abs(n) >= 10000 else str(n)
    return f"{unit}{s}" if unit and not unit.isalpha() else f"{s} {unit}".strip()


def limit_conflict(pack, intent: Intent, findings) -> dict | None:
    """A candidate over a numeric limit. Money-like units fire only when nothing found fits (the shortlist already
    drops single over-limit picks); other units fire on the worst offender."""
    rows = [r for r in _rows(findings) if str(r.get("subject") or r.get("title") or r.get("name") or "").strip()
            or isinstance(r.get("facts"), dict)]
    for dim in pack.dimensions:
        lim = intent.values.get(dim.id)
        if dim.kind != "number" or not dim.unit or not isinstance(lim, (int, float)) or isinstance(lim, bool):
            continue
        seen = []                             # (candidate, value, text, row)
        for r in rows:
            keyed = _keyed_values(r, dim)
            if keyed:                         # facts like {"<candidate>": "45 min - Train"}
                seen += [(c, v, t, r) for c, v, t in keyed]
                continue
            vals = _values_for(r, dim)
            if vals:
                seen.append((str(r.get("subject") or r.get("title") or r.get("name")).strip(), max(vals),
                             str(r.get("summary") or r.get("text") or ""), r))
        over = [s for s in seen if s[1] > lim]
        if not over or (not dim.unit.isalpha() and len(over) < len(seen)):
            continue
        cand, v, text, row = max(over, key=lambda s: s[1])
        n, l = _fmtn(v, dim.unit), _fmtn(lim, dim.unit)
        return {"question": f"{cand} is {n}, over your {l} limit. Drop it, or stretch?",
                "options": [f"Drop {cand}", f"Stretch to {n}", "Keep it but rank it lower"],
                "consequences": [f"We stop looking at {cand}.", f"We keep {cand} and widen your limit to {n}.",
                                 f"{cand} stays in, but it won't top your shortlist."],
                "clash": {"label": dim.label, "limit": l, "found": n, "candidate": cand},
                "evidence": _evidence(row, text if cand.lower() in text.lower() else f"{cand}: {text}")}
    return None


def _evidence(row: dict, text: str) -> dict:
    """Where a finding came from: the agent (source id), its site or lens, the line itself and a link if any."""
    ev = {"source": str(row.get("_source") or ""), "site": str(row.get("_site") or row.get("_lens") or ""),
          "lens": str(row.get("_lens") or ""), "text": " ".join(str(text).split())[:140],
          "url": str(row.get("url") or "")}
    return {k: v for k, v in ev.items() if v}


async def find_conflict(pack, intent: Intent, findings) -> dict | None:
    """findings: whatever the agents returned so far (list or dict of JSON). Returns {question, options} or None,
    plus, when known, consequences (one per option), evidence {source, site, lens, text, url} and
    clash {label, limit, found, candidate}. Options are ordered most sensible first.
    A found number over a hard limit always asks (no model needed); softer clashes go to the model."""
    try:
        hard = limit_conflict(pack, intent, findings)
    except Exception:
        hard = None
    if hard:
        return hard
    try:
        blob = json.dumps(findings, ensure_ascii=False, default=str)[:MAX_FINDINGS_CHARS]
        user = f"What they want:\n{intent_text(pack, intent)}\n\nWhat the agents found so far:\n{blob}"
        out = await asyncio.wait_for(call_model(SYSTEM, user, SCHEMA, model=CHECKIN_MODEL,
                                                timeout=CHECKIN_TIMEOUT), CHECKIN_TIMEOUT)
    except Exception:
        return None
    if out.get("conflict") is not True:
        return None
    q = str(out.get("question", "")).strip()
    opts = [str(o).strip() for o in out.get("options") or [] if str(o).strip()]
    opts = list(dict.fromkeys(opts))[:3]
    if len(q) < 10 or len(opts) < 2:
        return None
    out_ = {"question": q, "options": opts}
    raw = [str(c).strip() for c in out.get("consequences") or []]
    if len(raw) >= len(opts) and all(raw[:len(opts)]) and len(out.get("options") or []) == len(opts):
        out_["consequences"] = [c[:120] for c in raw[:len(opts)]]
    ev = " ".join(str(out.get("evidence") or "").split())
    if ev:
        out_["evidence"] = {"text": ev[:140]}
    return out_
