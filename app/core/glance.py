"""Key facts at a glance for each pick, read from what the agents actually found. Never a guess.

The pack's `glance:` list says which facts to show and how to read them:
  {key, label, from: listing|area, lens?, kind: money|count|yesno|minutes|rating|text, words?, options?}
- from listing: the pick's own finding (matched by url, else by title), plus any later finding that names it.
- from area: findings of the given lens for the pick's place (the candidate its listing agent searched, else its area).
- kinds: money (first currency amount, with any "offers over" note), count (a number before one of `words`),
  yesno (one of `words` present, or negated), minutes (a number before "min"), rating (the best of `options`, which
  are listed best first), text (the first of `options` mentioned).
Unknown values are None, so the page can say "Not found".
"""
from __future__ import annotations
import json, re

MONEY = re.compile(r"([£$€])\s?(\d[\d,]*(?:\.\d+)?)\s*(k\b)?(\s*\((?:offers|guide|oiro|oieo)[^)]*\)|\s+(?:offers over|offers in excess of|guide price))?",
                   re.I)
MINUTES = re.compile(r"(\d{1,3})\s*(?:-\s*)?(?:min|mins|minutes)\b", re.I)
NEG = re.compile(r"\b(no|without|not)\s+(?:\w+\s+){0,2}$", re.I)


def _blob(x) -> str:
    if isinstance(x, str):
        return x
    try:
        return json.dumps(x, ensure_ascii=False, default=str)
    except Exception:
        return str(x)


def _rows(f: dict) -> list[dict]:
    d = f.get("data")
    if isinstance(d, dict):
        rows = [r for r in d.get("findings") or [] if isinstance(r, dict)]
        if d.get("note"):
            rows.append({"subject": "", "summary": _blob(d["note"])})
        return rows
    if isinstance(d, str):
        return [{"subject": "", "summary": d}]
    return []


def _text(row: dict) -> str:
    facts = row.get("facts")
    parts = [str(row.get("subject") or ""), str(row.get("summary") or "")]
    if isinstance(facts, dict):
        parts += [f"{k}: {v}" for k, v in facts.items()]
    elif facts:
        parts.append(_blob(facts))
    return ". ".join(p for p in parts if p)


def _key(title: str) -> str:
    """The distinctive part of a pick's title: its first clause, without list numbering."""
    t = re.sub(r"^\s*(?:\w+\s+)?\d+\s*[-–:.]\s*", "", title or "")
    return t.split(",")[0].strip().lower()


def _listing_rows(pick: dict, findings: list[dict]) -> list[tuple[dict, dict]]:
    url, key = (pick.get("url") or "").split("#")[0], _key(pick.get("title", ""))
    own, named, checked = [], [], []
    for f in findings:
        if f.get("stage") not in ("listing", "check"):
            continue
        if f.get("stage") == "check" and url and str(f.get("url") or "").split("#")[0] == url:
            checked += [(f, r) for r in _rows(f)]      # an agent that opened this very page
            continue
        for r in _rows(f):
            ru = str(r.get("url") or "").split("#")[0]
            if url and ru and ru == url:
                own.append((f, r))
            elif key and len(key) > 3 and key in _text(r).lower():
                (own if f.get("stage") == "listing" and not own else named).append((f, r))
    if len(own) > 1:
        # several results share one address (a search-results page): the pick's own row is the one named like it
        title = (pick.get("title") or "").strip().lower()
        same = [x for x in own if str(x[1].get("subject") or "").strip().lower() == title] or \
               [x for x in own if key and len(key) > 3 and key in str(x[1].get("subject") or "").lower()]
        own = same[:1] or []
    return checked + own[:1] + named


def _place(pick: dict, findings: list[dict]) -> list[str]:
    """Places to look the pick up under: its listing agent's candidate first, then its stated area."""
    out = []
    for f, _ in _listing_rows(pick, findings)[:1]:
        if f.get("candidate"):
            out.append(str(f["candidate"]))
    if pick.get("area"):
        out.append(str(pick["area"]))
    return [p for i, p in enumerate(out) if p and p.lower() not in [q.lower() for q in out[:i]]]


def _area_texts(spec: dict, pick: dict, findings: list[dict]) -> list[tuple[dict, str]]:
    lens = (spec.get("lens") or "").lower()
    places = _place(pick, findings)
    out = []
    for place in places:
        p = place.lower()
        for f in findings:
            if f.get("stage") != "area" or (lens and str(f.get("lens") or "").lower() != lens):
                continue
            whole = f.get("candidate") and str(f["candidate"]).lower() == p
            for r in _rows(f):
                facts = r.get("facts")
                if isinstance(facts, dict):
                    for k, v in facts.items():
                        if str(k).lower() == p:
                            out.append((f, f"{k}: {v}"))
                if whole:
                    out.append((f, _text(r)))
                else:   # a table of places in prose: keep only the clause about this place
                    for part in re.split(r"[;\n]|(?<=\d)\s*,\s*(?=[A-Z])", _text(r)):
                        if re.search(r"\b" + re.escape(p) + r"\b", part.lower()):
                            out.append((f, part))
        if out:
            break
    return out


def _read(spec: dict, text: str):
    kind = spec.get("kind", "text")
    low = text.lower()
    if kind == "money":
        m = MONEY.search(text)
        if not m:
            return None
        n = float(m.group(2).replace(",", "")) * (1000 if m.group(3) else 1)
        note = (m.group(4) or "").strip().strip("()")
        s = f"{m.group(1)}{n:,.0f}"
        return f"{s} ({note[0].upper() + note[1:].lower()})" if note else s
    if kind == "count":
        for w in spec.get("words") or []:
            m = re.search(r"(\d{1,2})\s*-?\s*" + re.escape(w.lower()) + r"s?\b", low)
            if m:
                return int(m.group(1))
        return None
    if kind == "yesno":
        for w in spec.get("words") or []:
            for m in re.finditer(r"\b" + re.escape(w.lower()) + r"s?\b", low):
                after = low[m.end():m.end() + 12]
                if NEG.search(low[max(0, m.start() - 20):m.start()]) or re.match(r"\s*[:=-]?\s*(no|none|unknown)\b", after):
                    return "Unknown" if "unknown" in after else "No"
                return "Yes"
        return None
    if kind == "minutes":
        m = MINUTES.search(text)
        return int(m.group(1)) if m else None
    for opt in spec.get("options") or []:          # rating: listed best first; text: first one mentioned
        if _mentions(low, opt.lower()):
            return opt
    if not spec.get("options"):                    # free text: the value given under the fact's own key
        m = re.search(r"\b" + re.escape(str(spec.get("key", "")).lower()) + r"\s*:\s*([^.;\n]{1,60})", low)
        if m and m.group(1).strip() not in ("unknown", "n/a", "none"):
            start = m.start(1)
            return text[start:start + len(m.group(1))].strip()
        # a finding titled after the fact ("Boot Space. Regular five-seat models have a roomy boot."): its first line
        for word in [str(spec.get("key", ""))] + re.findall(r"[a-z]{4,}", str(spec.get("label", "")).lower()):
            m = re.match(r"\s*[^.]{0,40}\b" + re.escape(word.lower()) + r"\w*[^.:]{0,30}[.:]\s*([^.;\n]{3,90})", low)
            if word and m:
                start = m.start(1)
                return text[start:start + len(m.group(1))].strip()
    return None


def _direct(spec: dict, rows: list[tuple[dict, dict]]):
    """(value, finding, url) when a listing row's facts carry the glance key itself, e.g. facts.mileage."""
    for f, r in rows:
        facts = r.get("facts") if isinstance(r.get("facts"), dict) else {}
        v = facts.get(spec["key"])
        if v in (None, "") or str(v).strip().lower() in ("unknown", "n/a", "not stated", "not given", "none"):
            continue
        read = _read(spec, f"{spec['key']}: {v}") if spec.get("kind") in ("money", "minutes", "yesno") else None
        if spec.get("kind") == "count":
            m = re.search(r"\d+", str(v).replace(",", ""))
            read = int(m.group(0)) if m else None
        return (read if read is not None else str(v).strip()[:60]), f, r.get("url")
    return None


def _mentions(low: str, word: str) -> bool:
    """`word` appears and is not negated just before it ("none rated X" style negations do not count)."""
    for m in re.finditer(r"\b" + re.escape(word) + r"\b", low):
        if not NEG.search(low[max(0, m.start() - 20):m.start()]):
            return True
    return False


def _src(f: dict, row_url: str | None) -> tuple[str, str]:
    return str(f.get("site") or f.get("source") or ""), str(row_url or f.get("url") or "")


def glance(pack, pick: dict, findings: list[dict]) -> list[dict]:
    out = []
    for spec in getattr(pack, "glance", None) or []:
        item = {"key": spec["key"], "label": spec.get("label", spec["key"]), "kind": spec.get("kind", "text"),
                "icon": spec.get("icon") or spec.get("kind", "text"), "value": None, "source": None, "url": None}
        if spec.get("from") == "area":
            cands = [(f, t, None) for f, t in _area_texts(spec, pick, findings)]
            if spec.get("kind") == "rating":    # the best rating across this place's findings
                best = None
                for f, t, u in cands:
                    v = _read(spec, t)
                    if v is not None and (best is None or spec["options"].index(v) < spec["options"].index(best[0])):
                        best = (v, f, u)
                cands = [(best[1], best[0], best[2])] if best else []
                if best:
                    item["value"] = best[0]
                    item["source"], item["url"] = _src(best[1], None)
                    out.append(item)
                    continue
        else:
            rows = _listing_rows(pick, findings)
            direct = _direct(spec, rows)                  # the agent filled this very field: use it as given
            if direct:
                item["value"], (item["source"], item["url"]) = direct[0], _src(direct[1], direct[2])
                out.append(item)
                continue
            cands = [(f, _text(r), r.get("url")) for f, r in rows]
            if spec.get("kind") == "money" and pick.get(spec["key"]):
                cands.insert(0, (cands[0][0] if cands else {}, str(pick[spec["key"]]), pick.get("url")))
        for f, t, u in cands:
            v = _read(spec, t)
            if v is not None and v != "Unknown":
                item["value"] = v
                item["source"], item["url"] = _src(f, u)
                break
        out.append(item)
    return out


IMG = re.compile(r"https?://[^\s\"'<>]+?\.(?:jpe?g|png|webp)(?:\?[^\s\"'<>]*)?", re.I)


def photo(pick: dict, findings: list[dict]) -> str | None:
    """The pick's main photo URL as an agent reported it (a `photo` field, else an image link in its finding)."""
    for f, r in _listing_rows(pick, findings):
        for src in (r, r.get("facts") if isinstance(r.get("facts"), dict) else {}, f.get("data") if isinstance(f.get("data"), dict) else {}):
            v = src.get("photo") if isinstance(src, dict) else None
            if isinstance(v, str) and v.startswith("http"):
                return v
        m = IMG.search(_text(r))
        if m:
            return m.group(0)
    return None
