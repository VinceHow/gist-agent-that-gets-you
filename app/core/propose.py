"""Choices with evidence: turn what the agents found into a ranked proposal, every reason backed by a real finding.

Domain-free. Hard rules are enforced here in code, not only in the prompt:
- a reason survives only if its evidence points at a real finding (by url or source);
- anything that breaks a deal-breaker or goes over a numeric limit goes to ruled_out, never top.
"""
from __future__ import annotations
import asyncio, json, re

from app.core.engine import FLEX_KEY, FLEX_STRETCH, NICE_KEY, _fmt, derive, number_role
from app.core.intent import Intent
from app.core.model import call_model

PROPOSE_TIMEOUT = 40
PROPOSE_MODEL = "sonnet"
MAX_CHARS = 30000
TOP_N = 3

SYSTEM = """You turn many research agents' findings into a short, honest decision for someone.
Rank the candidates against their brief: deal-breakers and limits first (anything that breaks one goes in
ruled_out with a one-line why), then their priority order. For each candidate that passes the rules (up to 6, best first) give 2 short reasons in
their own words. Every reason must cite at least one finding by its index and quote the fact it relies on;
never state a fact no finding supports. brief_line must be the exact brief line the reason serves.
Also score each place/group the findings compare (0-10), overall and per priority.
caveats: 2-4 things to check before a viewing, each under 18 words, from real gaps in the findings
(facts not stated, "offers over" prices, area-level figures that are not per address, anything unconfirmed).
For every candidate, report the numbers it has for each limit (limit_values) and any deal-breakers it breaks.
Treat "unknown" facts as unknown: never claim them, and say so if they matter. "Offers over X" means more than X. A candidate listed on several sites (also_listed_on) is one candidate."""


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
    lines += [f"Nice to have: {x}" for x in intent.values.get(NICE_KEY) or []]      # likes rank, never filter
    for d in pack.dimensions:
        if d.id in intent.values and d.kind not in ("rank",):
            lines.append(f"{d.label}: {_fmt(intent.values[d.id], d.unit)}")
    return list(dict.fromkeys(l for l in lines if l)) or [pack.goal]


def _limits(pack, intent: Intent) -> list[dict]:
    """Numeric answers that are ceilings (money, time, distance): {id, label, unit, value, stated}. A size is not
    one. A limit they said can bend lets a candidate pass up to FLEX_STRETCH over what they stated (value); stated
    is what they said."""
    out = []
    flex = intent.values.get(FLEX_KEY) or {}
    for d in pack.dimensions:
        v = intent.values.get(d.id)
        if d.kind == "number" and isinstance(v, (int, float)) and not isinstance(v, bool) and number_role(d) == "max":
            bend = flex.get(d.id) == "flexible"
            out.append({"id": d.id, "label": d.label, "unit": d.unit, "stated": float(v),
                        "value": float(v) * (1 + FLEX_STRETCH) if bend else float(v)})
    return out


def _breaker_words(pack, intent: Intent) -> list[str]:
    out = []
    flex = intent.values.get(FLEX_KEY) or {}
    for d in pack.dimensions:
        if flex.get(d.id) == "flexible":                 # they said these can bend: ranked down, never dropped
            continue
        if d.id == "deal_breakers" or (d.hint in ("toggle_set", "tristate") and d.kind == "text"):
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


AT_LEAST = re.compile(r"\b(offers?\s+(over|in excess of|above)|o\.?i\.?e\.?o|o\.?i\.?r\.?o|from|starting at|guide\s+price\s+from|in excess of)\b", re.I)
UNKNOWN = {"", "unknown", "not stated", "not specified", "n/a", "na", "none given", "?", "tbc", "unclear", "-"}
CODE = re.compile(r"\b([A-Z]{1,2}\d{1,2}[A-Z]?)\b")
ABBR = {"avenue": "ave", "road": "rd", "street": "st", "crescent": "cres", "close": "cl", "drive": "dr",
        "lane": "ln", "grove": "gr", "place": "pl", "terrace": "ter", "court": "ct"}


EURO_NUM = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+)(?:,(\d{1,2}))?(?![\d])(?=(\s*(?:€|EUR\b))?)")


def _euro_style(text: str) -> str:
    """'1.299,00 €' -> '1299.00 €': dots as thousands, a comma for decimals. Only when it can't be anything else:
    there are cents after a comma, several dot groups, or a euro sign right after."""
    def fix(m):
        if not (m.group(2) or m.group(1).count(".") > 1 or m.group(3)):
            return m.group(0)
        return m.group(1).replace(".", "") + (f".{m.group(2)}" if m.group(2) else "")
    text = re.sub(r"([€£$]\s?)(\d{1,3}(?:\.\d{3})+)(?![\d.,])",           # "€1.299": no price has 3 decimals
                  lambda m: m.group(1) + m.group(2).replace(".", ""), text)
    return EURO_NUM.sub(fix, text)


def _amounts(x) -> list[float]:
    out = []
    for m in re.finditer(r"(\d[\d,]*\.?\d*)\s*([kKmM](?![a-zA-Z]))?", _euro_style(str(x or ""))):
        raw = m.group(1)
        if re.fullmatch(r"\d{1,3},\d{2}", raw):          # "89,95": a decimal comma (euro style)
            raw = raw.replace(",", ".")
        try:
            v = float(raw.replace(",", ""))
        except ValueError:
            continue
        suf = (m.group(2) or "").lower()
        v *= 1000 if suf == "k" else 1_000_000 if suf == "m" else 1
        out.append(v)
    return out


def _price(x) -> tuple[float | None, bool]:
    """'Offers over £425,000' -> (425000, True). Ranges take the top. at_least means the real figure is higher."""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x), False
    vals = _amounts(x)
    return (max(vals) if vals else None), bool(AT_LEAST.search(str(x or "")))


def _text_price(text: str) -> str:
    """The first price the text states, in the currency it states it ("89,95€" stays euros)."""
    m = re.search(r"([£$€]\s?\d[\d,]*(?:\.\d+)?\s*[kKmM]?(?![a-zA-Z]))", text)
    t = re.search(r"(\d[\d.,]*)\s?(€|EUR\b|USD\b)", text)    # symbol after the number: "89,95€", "89.95 EUR"
    if t and (not m or t.start() < m.start()):
        sym = {"EUR": "€", "USD": "$"}.get(t.group(2), t.group(2))
        return f"{sym}{t.group(1).replace(',', '.') if re.fullmatch(r'\d{1,3},\d{2}', t.group(1)) else t.group(1)}"
    if not m:
        return ""
    around = text[max(0, m.start() - 25):m.end() + 25]
    hit = AT_LEAST.search(around)
    return m.group(1).strip().rstrip(",") + (f" ({hit.group(0)})" if hit and not hit.group(0).lower().startswith("from") else "")


def _place_names(pack, intent) -> list[str]:
    names = list((pack.candidates or {}).get("seed") or [])
    for d in pack.dimensions:
        v = intent.values.get(d.id)
        if getattr(d, "from_scout", False) and isinstance(v, list):
            names += [str(x) for x in v]
    return list(dict.fromkeys(n for n in names if n))


def _fill_area(items: list[dict], names: list[str]) -> None:
    """Give each candidate the place it is in: a known place named in its text, else its address's locality."""
    for it in items:
        if it["facts"].get("area"):
            continue
        text = (it["subject"] + " " + it["summary"]).lower()
        hit = next((n for n in sorted(names, key=len, reverse=True) if n.lower() in text), None)
        if not hit and "," in it["subject"]:
            hit = re.sub(r"\b[A-Z]{1,2}\d{1,2}[A-Z]?( \d[A-Z]{2})?\b", "", it["subject"].split(",")[-1]).strip()
        if hit:
            it["area"] = hit


def _known(v) -> bool:
    return not (v is None or (isinstance(v, str) and v.strip().lower() in UNKNOWN))


def _codes(text: str) -> set[str]:
    return set(CODE.findall(str(text or "")))


def _norm_addr(text: str) -> str:
    """The street part of an address, normalised: 'Penroy Avenue, Didsbury, M20' -> 'penroy ave'."""
    segs = []
    for seg in re.split(r",|\s[-–:]\s", str(text or "")):
        t = re.sub(r"[^a-z0-9 ]", " ", seg.lower())
        t = re.sub(r"\b[a-z]{1,2}\d{1,2}[a-z]?( \d[a-z]{2})?\b", "", t)
        t = " ".join(ABBR.get(w, w) for w in t.split() if not w.isdigit())
        if t:
            segs.append(t)
    street = next((t for t in segs if t.split()[-1] in ABBR.values()), None)
    return street or (segs[0] if segs else "")


def _location_text(c: dict) -> str:
    facts = c.get("facts") or {}
    loc = [v for k, v in facts.items() if re.search(r"addr|post|zip|code|area|locat|town|district", str(k), re.I)]
    return " ".join(str(x) for x in [c.get("title", ""), c.get("area", ""), *loc])


def _place_codes(items: list[dict], pack) -> dict[str, set[str]]:
    """Location codes each compared place is known by, from the area/scout findings about it."""
    out: dict[str, set[str]] = {}
    for it in items:
        if _stage_of(pack, it) in ("area", "scout") and it["subject"]:
            blob = it["summary"] + " " + json.dumps(it["facts"], default=str)
            out.setdefault(it["subject"].lower(), set()).update(_codes(blob))
    return {k: v for k, v in out.items() if v}


def _out_of_place(c: dict, places: dict[str, set[str]]) -> tuple[str, str] | None:
    if not places:
        return None
    loc = _location_text(c)
    claimed = [p for p in places if p in loc.lower()]
    codes = _codes(loc)
    for p in claimed:
        if codes and not codes & places[p]:
            return p, sorted(codes)[0]
    return None


def _rule_check(c: dict, limits: list[dict], words: list[str], model_vals: dict | None = None,
                model_breaks: list | None = None, places: dict | None = None) -> tuple[str, str] | None:
    """(why, brief_line) if the candidate breaks a hard rule, else None."""
    model_vals = model_vals or {}
    for lim in limits:
        v, at_least = model_vals.get(lim["id"]), False
        if _is_currency(lim["unit"]):
            shown = str(c.get("price") or (c.get("facts") or {}).get("price") or "")
            other = re.search(r"[£$€]", shown)
            if other and other.group(0) != lim["unit"]:
                continue                               # a price in another currency: not comparable as is
            pv, at_least = _price(shown)
            if pv is not None:
                v = max(v or 0, pv)
        if v is None:
            facts = c.get("facts") or {}
            if isinstance(facts, dict):
                for k, fv in facts.items():
                    if (lim["id"] in str(k).lower() or str(k).lower() in lim["id"]) and _known(fv):
                        v, at_least = _price(fv)
                        break
        if v is not None and (v > lim["value"] or (at_least and v >= lim["value"])):
            shown = ("offers over " if at_least else "") + _fmt(v, lim["unit"])
            said = lim.get("stated", lim["value"])
            if said != lim["value"]:                   # a limit that can bend: over even the stretch
                return (f"{shown[0].upper() + shown[1:]} is too far over your {_fmt(said, lim['unit'])}, even with "
                        f"the give you allowed",
                        f"{lim['label']}: about {_fmt(said, lim['unit'])}, can go a little over for the right one")
            return (f"{shown[0].upper() + shown[1:]} is over your limit of {_fmt(lim['value'], lim['unit'])}",
                    f"{lim['label']}: no more than {_fmt(lim['value'], lim['unit'])}")
    breaks = [b for b in (model_breaks or []) if b in words]
    blob = json.dumps({k: c.get(k) for k in ("title", "facts")}, ensure_ascii=False, default=str)
    breaks = breaks or _text_breaks(blob, words)
    if breaks:
        return (f"Hard no: {breaks[0]}", f"No: {breaks[0]}")
    off = _out_of_place(c, places or {})
    if off:
        return (f"{off[1]} is outside {off[0].title()}", f"Where: {off[0].title()}")
    return None


def _rows(data) -> list:
    if isinstance(data, str):
        return [{"summary": data.strip()}] if data.strip() else []
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return [{"summary": str(data)}] if data is not None else []
    if isinstance(data.get("findings"), list) and data["findings"]:
        return data["findings"]
    lists = [v for v in data.values() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)]
    if lists:
        return max(lists, key=len)
    return [data]


def _pick(r: dict, *keys):
    for k in keys:
        if _known(r.get(k)):
            return r[k]
    return ""


def _items(findings: list) -> list[dict]:
    """Flatten every finding into indexable items: {i, source, lens, site, url, shot, subject, summary, key, ...}."""
    out = []
    for f in findings or []:
        if not isinstance(f, dict):
            continue
        shots = f.get("shots") or []
        for r in _rows(f.get("data")):
            r = r if isinstance(r, dict) else {"summary": str(r)}
            facts = dict(r.get("facts")) if isinstance(r.get("facts"), dict) else {}
            for k, v in r.items():          # flat answers: lift scalar fields into facts
                if k not in ("subject", "summary", "facts", "url", "score", "title", "name") and \
                        isinstance(v, (str, int, float, bool)) and k not in facts:
                    facts[k] = v
            unknown = sorted(k for k, v in facts.items() if not _known(v))
            facts = {k: v for k, v in facts.items() if _known(v)}
            if unknown:
                facts["unknown"] = ", ".join(unknown)
            subject = str(_pick(r, "subject", "title", "name", "address") or "")
            subject = re.sub(r"^[A-Za-z]+ \d+\s+[-–:]\s+", "", subject).strip()   # "Item 1 - X" -> "X"
            summary = str(_pick(r, "summary", "description", "text", "answer", "note") or "")
            if "price" not in facts:              # real agents often only say the price in prose
                tp = _text_price(subject + " " + summary)
                if tp:
                    facts["price"] = tp
            price = facts.get("price", "")
            pv, _ = _price(price) if price != "" else (None, False)
            out.append({"i": len(out), "source": f.get("source", ""), "lens": f.get("lens", ""),
                        "candidate": str(f.get("candidate") or ""),
                        "site": f.get("site", ""), "stage": f.get("stage", ""),
                        "url": _pick(r, "url", "link", "href") or f.get("url", ""), "page": f.get("url", ""),
                        "shot": ((r.get("shots") or [None])[0] if isinstance(r.get("shots"), list) else None)
                        or (shots[0] if shots else None), "subject": subject, "summary": summary,
                        "score": r.get("score"), "facts": facts,
                        "key": (_norm_addr(facts.get("address") or subject), round(pv) if pv else None)})
    return out


def _dedupe(items: list[dict]) -> tuple[list[dict], dict[int, list[dict]]]:
    """Same normalised address and price = the same candidate, wherever it was found. Returns canonical + dupes."""
    canon, dupes, seen = [], {}, {}
    for it in items:
        k = it["key"]
        if k[0] and k in seen:
            dupes.setdefault(seen[k]["i"], []).append(it)
            continue
        if k[0]:
            seen[k] = it
        canon.append(it)
    return canon, dupes


def _evidence(item: dict, fact: str | None = None) -> dict:
    ev = {"lens": item["lens"], "fact": (fact or item["summary"] or item["subject"])[:300],
          "source": item["site"] or item["source"], "url": item["url"] or item["page"]}
    if item.get("shot"):
        ev["shot"] = item["shot"]
    return ev


def _cand(it: dict) -> dict:
    title = it["subject"] or it["url"] or f"#{it['i']}"
    return {"title": title, "price": str(it["facts"].get("price", "")),
            "area": str(it["facts"].get("area") or it.get("area") or ""),
            "url": it["url"], "facts": it["facts"]}


NOT_FOUND = re.compile(r"\b(not found|not located|no results|could ?n[o']?t (find|locate)|unable to (find|locate|"
                       r"complete)|wasn'?t found|no listings?|nothing found|not available|unavailable)\b", re.I)


def _as_pick(it: dict) -> dict:
    """Name a listing finding after what it is. A heading ("Price and availability") or a status suffix
    ("X - Found in stock") gives way to the candidate the agent was searching for."""
    c = it.get("candidate") or ""
    subj = it["subject"]
    if c and subj.lower().startswith(c.lower()):        # "X - Found in stock", "X Search on Shop": it is X
        it["subject"] = c
    elif c and not re.search(r"\d|,", subj):           # a heading, not a named item (addresses have commas/digits)
        it["subject"] = c
    if c and it["subject"].lower() == c.lower():        # the candidate itself is what's on offer: one pick for it
        it["key"] = (c.lower(), None)
    else:
        it["key"] = (_norm_addr(it["facts"].get("address") or it["subject"]), it["key"][1])
    return it


def _candidates(pack, items: list[dict]) -> list[dict]:
    """What can be proposed: named findings from the candidate stages. Verification (check) findings are
    evidence, not new candidates; a search that found nothing is not a pick."""
    for it in items:
        if _stage_of(pack, it) == "listing":
            _as_pick(it)
    named = [it for it in items if it["subject"] and _stage_of(pack, it) not in ("area", "scout", "check")
             and not (NOT_FOUND.search(it["summary"]) and not it["facts"].get("price"))]
    if any(s.get("stage") == "listing" for s in pack.sources):
        # the plan searches a marketplace: only what that search found can be a pick, never a research finding
        named = [it for it in named if _stage_of(pack, it) == "listing"]
        named.sort(key=lambda it: not (it["url"] and it["url"] != it["page"]))
        return named
    named.sort(key=lambda it: not (it["url"] and it["url"] != it["page"]))   # the item's own page first
    return named or [it for it in items if it["subject"] and _stage_of(pack, it) not in ("area", "scout")]


def _stage_of(pack, item) -> str:
    if item.get("stage"):
        return item["stage"]
    src = str(item.get("source") or "")
    s = next((s for s in pack.sources if s.get("id") == src), None) or next(   # fan-outs: "<id>-<candidate>"
        (s for s in sorted(pack.sources, key=lambda s: -len(str(s.get("id") or "")))
         if s.get("id") and src.startswith(f"{s['id']}-")), None)
    return (s or {}).get("stage", "")


STOP = {"a", "an", "the", "good", "more", "nearby", "short", "local", "near", "with", "and", "of", "to", "in",
        "for", "real", "big", "nice"}


def _tokens(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", str(text).lower()) if len(w) > 2 and w not in STOP}


def _matched(it: dict, pri: list[str]) -> list[str]:
    own = _tokens(it["subject"] + " " + it["summary"] + " " + json.dumps(it["facts"], default=str))
    return [p for p in pri if _tokens(p) and _tokens(p) <= own]


def _det_score(it: dict, pri: list[str], dupes: dict) -> float:
    """Priority-weighted evidence in the agent's own words, plus a little for being found on several sites."""
    n = len(pri)
    score = sum(n - pri.index(p) for p in _matched(it, pri))
    sites = {it["site"] or it["source"]} | {d["site"] or d["source"] for d in dupes.get(it["i"], [])}
    return score + 0.5 * (len(sites) - 1)


def _det_rank(cands: list[dict], pri: list[str], dupes: dict) -> list[dict]:
    """Same input, same order: score high to low, then cheaper first, then by name."""
    def key(it):
        pv, _ = _price(it["facts"].get("price"))
        return (-_det_score(it, pri, dupes), pv if pv is not None else float("inf"), it["subject"].lower())
    return sorted(cands, key=key)


def _plain_reason(it: dict, pri: list[str], lines: list[str], dupes: dict) -> dict:
    m = _matched(it, pri)
    return {"text": it["summary"] or it["subject"], "brief_line": m[0] if m and m[0] in lines else lines[0],
            "evidence": [_evidence(x) for x in [it] + dupes.get(it["i"], [])][:3]}


# ---------- fallback: no model ----------

def _compared(pack, intent: Intent, items: list[dict]) -> list[str]:
    """What the first stage compared: the person's picks, else what the agents were sent to, else the seed."""
    for d in pack.dimensions:
        v = intent.values.get(d.id)
        if getattr(d, "from_scout", False) and isinstance(v, list) and v:
            return [str(x) for x in v]
    sent = list(dict.fromkeys(it["candidate"] for it in items if it.get("candidate")))
    if sent:
        return sent
    seed = [str(x) for x in (pack.candidates or {}).get("seed") or []]
    blob = " ".join(it["source"] + " " + it["subject"] + " " + it["summary"] + " " + json.dumps(it["facts"])
                    for it in items if _stage_of(pack, it) in ("area", "scout")).lower()
    return [n for n in seed if n.lower() in blob] or seed


def _owner(it: dict, names: list[str]) -> str | None:
    """Which compared candidate a research finding is about: its agent's candidate, else one it names."""
    if it.get("candidate") in names:
        return it["candidate"]
    for text in (it["source"], it["subject"], it["summary"]):
        hit = next((n for n in sorted(names, key=len, reverse=True) if n.lower() in str(text).lower()), None)
        if hit:
            return hit
    return None


def _areas(pack, intent: Intent, items: list[dict]) -> list[dict]:
    """One entry per compared candidate, with each lens's findings about it; never a finding's own heading."""
    names = _compared(pack, intent, items)
    acc = {n: {"notes": [], "scores": []} for n in names}
    for it in items:
        if _stage_of(pack, it) not in ("area", "scout"):
            continue
        keyed = {str(k): v for k, v in it["facts"].items() if str(k) in acc}
        if keyed:                                   # one finding about several candidates: {"<name>": "..."}
            for k, v in keyed.items():
                acc[k]["notes"].append(f"{it['lens']}: {v}" if it["lens"] else str(v))
            continue
        n = _owner(it, names)
        if not n:
            continue
        acc[n]["notes"].append(f"{it['lens']}: {it['summary']}" if it["lens"] else it["summary"])
        sc = _num(it["score"])
        if sc is not None:
            acc[n]["scores"].append(sc)
    out = [{"name": n, "summary": "; ".join(x for x in a["notes"] if x)[:400] or "No findings yet.",
            "score": len(a["notes"]), "by_priority": {}} for n, a in acc.items()]   # how much we know about it
    return sorted(out, key=lambda a: -a["score"])


def fallback_propose(pack, intent: Intent, findings: list) -> dict:
    items = _items(findings)
    _fill_area(items, _place_names(pack, intent))
    lines = _brief_lines(pack, intent)
    limits, words = _limits(pack, intent), _breaker_words(pack, intent)
    area_items = [it for it in items if _stage_of(pack, it) in ("area", "scout")]
    cand_items = _candidates(pack, items)

    area_out = _areas(pack, intent, items)

    places = _place_codes(items, pack)
    canon, dupes = _dedupe(cand_items)
    top, ruled = [], []
    pri = list(intent.priorities)
    for it in _det_rank(canon, pri, dupes):
        c = _cand(it)
        bad = _rule_check(c, limits, words, places=places)
        if bad:
            ruled.append({"title": c["title"], "why": bad[0], "brief_line": bad[1]})
            continue
        if len(top) >= TOP_N or not (it["summary"] or it["subject"]):
            continue
        c["reasons"] = [_plain_reason(it, pri, lines, dupes)]
        top.append(c)
    return {"top": top, "areas": area_out, "ruled_out": ruled,
            "note": "Ranked by your priorities in the agents' own words; reasons are their summaries."}


# ---------- with the model ----------

async def propose(pack, intent: Intent, findings: list) -> dict:
    base = fallback_propose(pack, intent, findings)
    items = _items(findings)
    _fill_area(items, _place_names(pack, intent))
    if not items:
        return await _finish(pack, intent, items, base, [])
    lines = _brief_lines(pack, intent)
    limits, words = _limits(pack, intent), _breaker_words(pack, intent)
    pri = list(intent.priorities)
    stages = {it["i"]: _stage_of(pack, it) for it in items}
    canon, dupes = _dedupe(_candidates(pack, items))
    places = _place_codes(items, pack)
    shown = [it for it in items if stages[it["i"]] in ("area", "scout")] + canon
    compact = []
    for it in shown:
        row = {k: it[k] for k in ("i", "lens", "site", "subject", "summary", "facts", "url") if it.get(k)}
        if dupes.get(it["i"]):
            row["also_listed_on"] = sorted({d["site"] or d["source"] for d in dupes[it["i"]]})
        compact.append(row)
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
        "title": {"type": "string"}, "url": {"type": "string"},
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
        "note": {"type": "string"},
        "caveats": {"type": "array", "items": {"type": "string"}}},
        "required": ["top", "areas", "ruled_out", "note", "caveats"]}
    try:
        out = await asyncio.wait_for(call_model(SYSTEM, user, schema, model=PROPOSE_MODEL,
                                                timeout=PROPOSE_TIMEOUT), PROPOSE_TIMEOUT)
        res = _validate(out, items, lines, limits, words, pri, base, dupes, places, _candidates(pack, items))
        hints = [str(c) for c in out.get("caveats") or []] if res is not base else []
    except Exception:
        res, hints = base, []
    return await _finish(pack, intent, items, res, hints)


def _validate(out, items, lines, limits, words, pri, base, dupes=None, places=None, cand_items=None) -> dict:
    dupes = dupes or {}
    by_i = {it["i"]: it for it in items}
    top, ruled, seen_keys, bad_keys, worded = [], [], set(), set(), {}
    for r in out.get("ruled_out") or []:
        if isinstance(r, dict) and str(r.get("title", "")).strip():
            ruled.append({"title": str(r["title"]).strip(), "why": str(r.get("why", "")).strip(),
                          "brief_line": r.get("brief_line") if r.get("brief_line") in lines else lines[0]})
    for c in out.get("top") or []:
        if not isinstance(c, dict) or not str(c.get("title", "")).strip():
            continue
        tl = str(c["title"]).strip().lower()
        pool = items if cand_items is None else cand_items
        real = next((it for it in pool if c.get("url") and it["url"] == c.get("url")), None) or max(
            (it for it in pool if it["subject"] and (tl in it["subject"].lower() or it["subject"].lower() in tl)),
            key=lambda it: (it["subject"].lower() == tl, len(it["subject"])), default=None)
        if not real:
            continue                                    # never propose a candidate no agent found
        if real["key"][0] and real["key"] in seen_keys:
            continue                                    # the same candidate twice
        seen_keys.add(real["key"])
        vals = {lv.get("id"): _num(lv.get("value")) for lv in c.get("limit_values") or [] if isinstance(lv, dict)}
        bad = _rule_check(c, limits, words, vals, c.get("breaks"), places) or \
            _rule_check(_cand(real), limits, words, places=places)     # judge the agent's data, not just the model's
        if bad:
            ruled.append({"title": c["title"], "why": bad[0], "brief_line": bad[1]})
            bad_keys.add(real["key"] if real["key"][0] else ("#", real["i"]))
            continue
        reasons = []
        for r in c.get("reasons") or []:
            ev = []
            for e in r.get("evidence") or []:
                it = by_i.get(e.get("i")) if isinstance(e, dict) else None
                if it and (it["url"] or it["page"] or it["source"]):
                    ev.append(_evidence(it, str(e.get("fact") or "").strip() or None))
                    ev += [_evidence(d, str(e.get("fact") or "").strip() or None)
                           for d in dupes.get(it["i"], [])[:2]]
            text = str(r.get("text", "")).strip()
            ev = list({(e["url"], e["source"]): e for e in ev}.values())
            if ev and text:
                reasons.append({"text": text, "brief_line": r.get("brief_line") if r.get("brief_line") in lines
                                else lines[0], "evidence": ev})
        if not reasons:
            continue
        worded[real["key"] if real["key"][0] else ("#", real["i"])] = (str(c["title"]).strip(), reasons)
    if not worded:
        return dict(base, ruled_out=base["ruled_out"] or ruled)
    # Which candidates make the top, and in what order, is decided here in code, so the same findings always
    # give the same shortlist; the model only supplies the wording and the cited evidence.
    canon, _ = _dedupe(items if cand_items is None else cand_items)
    for it in _det_rank(canon, pri, dupes):
        if len(top) >= TOP_N:
            break
        k = it["key"] if it["key"][0] else ("#", it["i"])
        if k in bad_keys or _rule_check(_cand(it), limits, words, places=places):
            continue
        rc = _cand(it)                                   # price, area, url and facts come from the agent's data
        reasons = worded.get(k, (None, [_plain_reason(it, pri, lines, dupes)]))[1]
        title = rc["title"]                              # the agent's own name for it, so it reads the same each run
        top.append({"title": title, "price": rc["price"], "area": rc["area"], "url": rc["url"],
                    "facts": rc["facts"], "reasons": reasons})
    areas = []
    for a in out.get("areas") or []:
        if isinstance(a, dict) and str(a.get("name", "")).strip():
            bp = a.get("by_priority")
            if isinstance(bp, list):
                bp = {x.get("priority"): x.get("score") for x in bp if isinstance(x, dict)}
            bp = bp if isinstance(bp, dict) else {}
            name = str(a["name"]).strip()
            known = [b["name"] for b in base["areas"]]
            match = next((k for k in known if k.lower() == name.lower() or k.lower() in name.lower()), None)
            if known and not match:
                continue                               # not one of the compared candidates
            areas.append({"name": match or name, "summary": str(a.get("summary", "")).strip(),
                          "score": _num(a.get("score")) or 0,
                          "by_priority": {k: _num(v) or 0 for k, v in bp.items() if k in pri}})
    ruled += base["ruled_out"]                         # everything the code rules caught, too
    seen = set()
    ruled = [r for r in ruled if not (_norm_addr(r["title"]) in seen or seen.add(_norm_addr(r["title"])))]
    top_keys = {_norm_addr(t["title"]) for t in top}
    ruled = [r for r in ruled if _norm_addr(r["title"]) not in top_keys]
    return {"top": top, "areas": areas or base["areas"], "ruled_out": ruled,
            "note": str(out.get("note") or "").strip()}


# ---------- the shortlist screen: one honest headline and a few things to check ----------

HEADLINE_TIMEOUT = 8
MAX_CAVEAT_WORDS = 18


def _short(title: str) -> str:
    return re.split(r",| [-–] ", str(title))[0].strip() or str(title)


def _words_ok(text: str) -> bool:
    return 3 <= len(text.split()) <= MAX_CAVEAT_WORDS


def _caveats(pack, items: list[dict], res: dict, hints: list[str]) -> list[str]:
    """Things to check before a viewing, from real gaps: price floors, unstated facts, area-level figures."""
    out = []
    for c in res.get("top") or []:
        _, at_least = _price(c.get("price"))
        if at_least:
            out.append(f"{_short(c['title'])} is {c['price']}: the final price could be higher.")
    money = [d.unit for d in pack.dimensions if d.kind == "number" and d.unit and len(d.unit) == 1
             and not d.unit.isalpha()]
    for c in res.get("top") or []:
        sym = re.search(r"[£$€]", str(c.get("price") or ""))
        if money and sym and sym.group(0) not in money:
            out.append(f"{_short(c['title'])} is priced in {sym.group(0)} ({c['price']}): check the cost in "
                       f"{money[0]}, delivery and returns.")
    for c in res.get("top") or []:
        unknown = (c.get("facts") or {}).get("unknown")
        if unknown:
            out.append(f"{_short(c['title'])}: {unknown} not stated in the listing, so check before viewing.")
    lenses = list(dict.fromkeys(it["lens"] for it in items if it["lens"] and _stage_of(pack, it) == "area"))
    if lenses and res.get("top"):
        noun = str((pack.candidates or {}).get("label") or "option")
        out.append(f"{', '.join(lenses[:3])} describe each {noun} in general, not this exact one. Confirm for each pick.")
    on_list = {_short(c["title"]).lower() for c in res.get("top") or []}
    others = {_short(it["subject"]).lower() for it in items if it["subject"]} - on_list
    for h in hints:
        h = " ".join(str(h).split())
        hl = h.lower()
        if not _words_ok(h) or any(o and o in hl for o in others):
            continue                                   # about something that is not on the shortlist
        if any(len(_tokens(h) & _tokens(o)) >= 0.25 * max(1, len(_tokens(h))) for o in out):
            continue                                   # says what an earlier caveat already says
        if lenses and _tokens(" ".join(lenses)) & _tokens(h) and re.search(
                r"\b(area|town|centre|center|level|whole|average)", hl):
            continue                                   # the area-level line above already covers it
        out.append(h)
    out = [o for o in dict.fromkeys(out) if len(o.split()) <= MAX_CAVEAT_WORDS + 4][:5]
    return out


def _claims(pack, intent: Intent, top: list[dict]) -> list[str]:
    """What holds for every pick on the shortlist, checked in code."""
    if not top:
        return []
    claims = []
    for lim in _limits(pack, intent):
        if _is_currency(lim["unit"]):
            vals = [_price(c.get("price")) for c in top]
            same = all(not re.search(r"[£$€]", str(c.get("price") or "")) or lim["unit"] in str(c.get("price"))
                       for c in top)
            top_ok = lim.get("stated", lim["value"])
            if same and all(v is not None and not al and v <= top_ok for v, al in vals):
                claims.append(f"all at or under {_fmt(top_ok, lim['unit'])}")
    pri = list(intent.priorities)
    for p in pri:
        toks = _tokens(p)
        if toks and all(toks <= _tokens(c["title"] + " " + json.dumps(c.get("facts"), default=str) + " " +
                                         " ".join(r["text"] for r in c.get("reasons") or [])) for c in top):
            claims.append(f"each offers {p[:1].lower() + p[1:]}")
    return claims


HEADLINE_SYSTEM = """Write ONE friendly, plain line (under 16 words) introducing someone's shortlist, e.g.
"Three picks that each offer what you put first, all inside your limits." Don't say "warm", "here's" or "shortlist".
Use ONLY the verified claims given; never add a number, place or feature that is not in them."""


def _nums(text: str) -> set[float]:
    return set(_amounts(text))


async def _headline(pack, intent: Intent, top: list[dict]) -> str:
    n = len(top)
    if not n:
        return "Nothing found fits every one of your hard limits yet."
    claims = _claims(pack, intent, top)
    count = {1: "One pick", 2: "Two picks", 3: "Three picks"}.get(n, f"{n} picks")
    plain = f"{count} that {'passes' if n == 1 else 'pass'} every hard limit you set" + (f", {claims[0]}." if claims else ".")
    try:
        out = await asyncio.wait_for(call_model(
            HEADLINE_SYSTEM, f"Number of picks: {n}\nVerified claims: {json.dumps(claims)}\n"
            f"They want: {pack.goal}", {"type": "object", "properties": {"headline": {"type": "string"}},
                                        "required": ["headline"]}, model="haiku", timeout=HEADLINE_TIMEOUT),
            HEADLINE_TIMEOUT)
        h = " ".join(str(out.get("headline") or "").split())
    except Exception:
        return plain
    allowed = _nums(" ".join(claims)) | {float(n)}
    if not (4 <= len(h.split()) <= 20) or not _nums(h) <= allowed:
        return plain                                   # a number we can't stand behind: use the plain line
    return h


async def _finish(pack, intent: Intent, items: list[dict], res: dict, hints: list[str]) -> dict:
    res = dict(res)
    res["caveats"] = _caveats(pack, items, res, hints)
    res["headline"] = await _headline(pack, intent, res.get("top") or [])
    if not res.get("top"):            # say why there's nothing, honestly: no answers, nothing on offer, or all ruled out
        if not any(it["subject"] or it["summary"] or it["facts"] for it in items):
            res["headline"] = "The sites didn't give us anything we could use this time, so there are no picks yet."
        elif not res.get("ruled_out") or not _candidates(pack, items):
            res["headline"] = "The agents didn't find anything on offer that we could stand behind yet."
    return res
