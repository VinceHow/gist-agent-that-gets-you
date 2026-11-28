"""The intent engine: invites the user one question at a time, then plays their intent back in plain words.

Domain-free. Every dimension, option, bound and wording seed comes from the pack; the model only chooses which
missing dimension to ask next and how to word it. Any model failure falls back to the pack's scripted invitations.
"""
from __future__ import annotations
import asyncio, json, math, re

from app.core.guardrails import rules_for
from app.core.intent import Intent
from app.core.model import call_model

INVITE_TIMEOUT = 8
PLAYBACK_TIMEOUT = 12
EDITABLE = ("priorities", "deal_breakers", "trade_offs", "may_do_alone", "must_ask_first")
EDITED_KEY = "_edited"                       # values key listing fields the user rewrote on the playback screen
FOCUS_DIM_KEY = "_focus_dim"                 # which dimension holds the candidates the agent picked to research
FOCUS_WHY_KEY = "_focus_why"
PICK_TIMEOUT = 10
_LAST_SCOUT: dict[str, dict] = {}            # pack name -> the scout the latest survey was built on
KIND_WIDGET = {"number": "slider", "place": "map_pin", "rank": "rank", "bool": "toggle_set", "text": "text"}


# ---------- small helpers ----------

def _fmt(value, unit: str = "") -> str:
    if isinstance(value, dict):
        value = value.get("label") or value.get("name") or value.get("text") or json.dumps(value)
    if isinstance(value, (list, tuple)):
        return ", ".join(_fmt(v) for v in value) or "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        n = int(value) if float(value).is_integer() else value
        s = f"{n:,}" if isinstance(n, int) and abs(n) >= 10000 else str(n)
        if unit and len(unit) == 1 and not unit.isalpha():
            return f"{unit}{s}"
        return f"{s} {unit}".strip()
    return str(value)


CEILING_WORDS = re.compile(r"\b(price|cost|costs|spend|rent|fees?|max|maximum|up to|limit|travel|"
                           r"journey|distance|within|walk|drive|miles?|km|kilomet(?:re|er)s?|mins?|minutes?|"
                           r"hours?|hrs?|mileage|longest|furthest)\b", re.I)
FLOOR_WORDS = re.compile(r"\b(at least|minimum|or more|fewest|smallest)\b", re.I)


def number_role(d) -> str:
    """How a number answer limits the options: "max" (money, time, distance: a ceiling), "min" (at least), or
    "exact" (a size, a count, a fit: it must match, it is not a ceiling)."""
    unit, label = str(getattr(d, "unit", "") or ""), str(getattr(d, "label", "") or "")
    if unit and len(unit) == 1 and not unit.isalnum():
        return "max"                                    # money
    if FLOOR_WORDS.search(label):
        return "min"
    if CEILING_WORDS.search(f"{label} {unit} {getattr(d, 'id', '')}".replace("_", " ")):
        return "max"
    return "exact"


def requirements(pack, intent: Intent) -> list[tuple[str, str]]:
    """What a pick must match exactly, as (label, value): exact numbers (a size), and a choice among three or more
    (a width, a fit). Never money or time ceilings, never "no preference"."""
    out = []
    for d in pack.dimensions:
        v = intent.values.get(d.id)
        if v in (None, "", [], {}) or str(v).strip().lower() in ("no preference", "none", "any", "not sure"):
            continue
        if d.kind == "number" and not isinstance(v, (bool, list, dict)):
            if number_role(d) == "exact":           # a number, or as the goal said it ("UK 9")
                out.append((d.label, _fmt(v, d.unit)))
        elif d.kind == "choice" and d.hint not in ("when",) and len(d.options) > 2 and isinstance(v, str) \
                and v in d.options:
            out.append((d.label, v))
    return out


def _scripted_dims(pack) -> list[str]:
    seen = []
    for inv in pack.scripted:
        if inv["dimension"] not in seen:
            seen.append(inv["dimension"])
    return seen


def _answered(intent: Intent) -> set[str]:
    return {k for k in intent.values if not k.startswith("_")}


OPTION_WIDGETS = ("this_or_that", "choice", "rank", "toggle_set", "tristate", "points", "swipe", "when", "tradeoff",
                  "flex")
NUMBER_WIDGETS = ("slider", "dial", "range", "budget_band", "stepper", "scale")


def _widgets_for(dim, scripted: dict | None) -> list[str]:
    """Widgets that fit this dimension: the pack's own first, then others that suit its kind."""
    if dim.hint == "flex":                            # a question about the other answers: only ever itself
        return ["flex"]
    out = []
    for w in (scripted or {}).get("widget"), dim.hint, KIND_WIDGET.get(dim.kind):
        if w and w not in out:
            out.append(w)
    extra = []
    if dim.kind == "choice":
        extra = ["this_or_that", "tradeoff", "choice", "swipe"] if len(dim.options) == 2 else ["choice", "swipe"]
    elif dim.kind == "rank":
        extra = ["rank", "points"]
    elif dim.kind == "text" and dim.options:
        extra = ["toggle_set", "tristate", "swipe"]
    elif dim.kind == "number":
        lo, hi = dim.min, dim.max
        extra = ["slider", "dial", "range"]
        if dim.unit and len(dim.unit) == 1 and not dim.unit.isalpha():
            extra.append("budget_band")               # a money amount: comfortable and stretch
        if lo is not None and hi is not None and hi - lo <= 20:
            extra.append("stepper")
        if lo is not None and hi is not None and lo >= 1 and hi <= 5:
            extra.append("scale")
    elif dim.kind == "place":
        extra = ["map_pin", "map_radius"]
    for w in extra:
        if w not in out:
            out.append(w)
    return out


def _widget_fits(widget: str, inv: dict, dim) -> bool:
    """A widget can only replace the pack's when the pack gives it what it needs."""
    if widget in OPTION_WIDGETS and not (inv.get("options") or (dim is not None and dim.options)):
        return False
    if widget in NUMBER_WIDGETS and inv.get("min") is None and (dim is None or dim.min is None):
        return False
    if widget == "tradeoff" and len(inv.get("options") or (dim.options if dim is not None else [])) != 2:
        return False
    if widget == "flex" and not inv.get("targets"):
        return False
    return True


def widget_params(inv: dict, dim) -> dict:
    """Fill the params a widget needs from the pack (never from the model): bounds, options, points total."""
    inv = dict(inv)
    w = inv.get("widget")
    if w in OPTION_WIDGETS and not inv.get("options") and dim is not None and dim.options:
        inv["options"] = list(dim.options)
    if w in NUMBER_WIDGETS and dim is not None:
        for k in ("min", "max"):
            if inv.get(k) is None and getattr(dim, k) is not None:
                inv[k] = getattr(dim, k)
        if dim.unit and not inv.get("unit"):
            inv["unit"] = dim.unit
    if w == "budget_band" and isinstance(inv.get("default"), (int, float)) and not isinstance(inv["default"], bool):
        # the pack's figure is the ceiling they gave: stretch there, comfortable a little under
        top = inv["default"]
        step = inv.get("step") or 1
        comfy = max(inv.get("min") or 0, round(top * 0.95 / step) * step)
        inv["default"] = {"comfortable": int(comfy) if float(comfy).is_integer() else comfy, "stretch": top}
    if w == "scale":
        inv.update(min=1, max=5, step=1)
    if w == "stepper":
        inv.setdefault("step", 1)
    if w == "points":
        inv["total"] = 100
    if w == "swipe":
        inv["examples"] = list(inv.get("examples") or inv.get("options") or [])
    return inv


def _base_invitation(pack, dim_id: str) -> dict:
    """The pack's own invitation for a dimension: scripted if there is one, else built from the dimension."""
    for inv in pack.scripted:
        if inv["dimension"] == dim_id:
            return dict(inv)
    dim = pack.dimension(dim_id)
    inv = {"id": f"q-{dim_id}", "widget": _widgets_for(dim, None)[0], "dimension": dim_id,
           "prompt": dim.label, "why": ""}
    if dim.options:
        inv["options"] = list(dim.options)
    for k in ("min", "max"):
        if getattr(dim, k) is not None:
            inv[k] = getattr(dim, k)
    if dim.unit:
        inv["unit"] = dim.unit
    return inv


def _answers_text(pack, intent: Intent) -> str:
    lines = []
    for d in pack.dimensions:
        if d.id in intent.values:
            lines.append(f"- {d.label}: {_fmt(intent.values[d.id], d.unit)}")
    return "\n".join(lines) or "- (nothing yet)"


# ---------- deriving the structured intent from answers ----------

RAW_KEY = "_raw"          # values[RAW_KEY][dim id] = the widget's own answer, before it was turned into the intent
EXTRA_KEY = "_extra"      # plain-words lines the widgets add to the brief (comfortable amount, likes, ...)
NICE_KEY = "_nice_to_haves"
NICE_FIELD = "nice_to_haves"  # the brief's name for them (what they'd love), editable like the fields above


def _day(iso: str) -> str:
    """'2026-12-28' -> '28 Dec' (with the year when it isn't this one)."""
    import datetime as _dt
    try:
        d = _dt.date.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{d.day} {d.strftime('%b')}" + ("" if d.year == _dt.date.today().year else f" {d.year}")


FLEX_KEY = "_flex"        # values[FLEX_KEY][dim id] = "fixed" | "flexible": how hard agents may hold that answer
FLEX_STATES = ("fixed", "flexible")
FLEX_STRETCH = 0.10       # a flexible number limit may be passed by this much, for the right candidate
BALANCED = "both equally"


def _lean(x) -> int:
    try:
        return max(-2, min(2, int(round(float(x)))))
    except (TypeError, ValueError):
        return 0


def _lower_first(t: str) -> str:
    t = str(t)
    return t[0].lower() + t[1:] if re.match(r"^[A-Z][a-z]", t) else t


def lean_words(a: str, b: str, lean: int) -> str:
    """The trade-off dial's answer in plain words: -2 clearly a ... 0 even ... 2 clearly b."""
    if not lean:
        return f"{a} and {_lower_first(b)} matter as much"
    win, lose = (a, b) if lean < 0 else (b, a)
    return f"{win} over {_lower_first(lose)}, " + ("clearly" if abs(lean) == 2 else "a little")


def _match_dim(dims, text: str):
    """The dimension a flex row points at, by id or label (loosely: shared words count)."""
    t = str(text).strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "_", t).strip("_")
    for d in dims:
        if t in (d.id.lower(), str(d.label).lower()) or slug == d.id.lower():
            return d
    words = set(re.findall(r"[a-z0-9]{3,}", t))
    best = max(dims, key=lambda d: len(words & set(re.findall(r"[a-z0-9]{3,}", f"{d.id} {d.label}".lower().replace("_", " ")))),
               default=None)
    if best is not None and words & set(re.findall(r"[a-z0-9]{3,}", f"{best.id} {best.label}".lower().replace("_", " "))):
        return best
    return None


def flex_targets(dims, options: list | None, own_id: str = "") -> tuple[list[str], list[str]]:
    """(options, target dim ids) for a fixed-or-flexible question. Options that name no other question are dropped;
    with none given, every stated limit is offered: numbers, timing, places and hard-no lists."""
    others = [d for d in dims if d.id != own_id and d.hint != "flex"]
    opts, targets = [], []
    for o in options or []:
        d = _match_dim(others, o)
        if d is not None and d.id not in targets:
            opts.append(str(o).strip()); targets.append(d.id)
    if not targets:
        for d in others:
            if d.kind in ("number", "place") or d.hint in ("when", "toggle_set", "tristate", "budget_band", "range"):
                opts.append(str(d.label)); targets.append(d.id)
    return opts[:6], targets[:6]


def _norm_flex(pack, intent: Intent, d, v, flex: dict, extra: dict) -> None:
    """{option: fixed|flexible} -> values[FLEX_KEY][target dim id]; the dimension itself holds what can bend."""
    if not isinstance(v, dict):
        intent.values[d.id] = "none"
        return
    q = next((q for q in pack.scripted if q.get("dimension") == d.id), {})
    tmap = dict(zip(q.get("options") or [], q.get("targets") or []))
    fixed, bend = [], []
    for o, state in v.items():
        state = str(state).lower()
        if state not in FLEX_STATES:
            continue
        tid = tmap.get(o) or getattr(_match_dim([x for x in pack.dimensions if x.id != d.id], o), "id", None)
        if tid:
            flex[tid] = state
        (bend if state == "flexible" else fixed).append(str(o))
    intent.values[d.id] = bend or "none"
    bits = ([f"fixed: {', '.join(fixed)}"] if fixed else []) + ([f"can bend: {', '.join(bend)}"] if bend else [])
    if bits:
        extra[d.id] = f"{d.label} ({'; '.join(bits)})"


def normalize(pack, intent: Intent) -> Intent:
    """Turn structured widget answers into plain values the rest of the system reads.
    budget_band {comfortable, stretch} -> the limit is the stretch; range {min, max} -> the limit is the max;
    points {option: n} -> options by weight; tristate {option: must|nice|no}; swipe {example: yes|no|maybe};
    map_radius {place, minutes}. The original answer is kept under values["_raw"]."""
    raw = intent.values.setdefault(RAW_KEY, {})
    extra, nice, flex = {}, [], {}
    for d in pack.dimensions:
        try:
            v = intent.values.get(d.id)
            if isinstance(v, dict) or (isinstance(v, list) and v and all(isinstance(x, dict) for x in v)):
                raw[d.id] = v
            v = raw.get(d.id, v)
            if isinstance(v, list) and v and all(isinstance(x, dict) and "verdict" in x for x in v):   # swipe
                v = {str(x.get("title") or x.get("label") or ""): str(x.get("verdict")) for x in v}
            if d.hint == "tradeoff" and v is None:                     # left in the middle, never touched
                intent.values[d.id] = "no preference"
                continue
            if d.hint == "flex" or (isinstance(v, dict) and v and all(str(x).lower() in FLEX_STATES for x in v.values())):
                _norm_flex(pack, intent, d, v, flex, extra)
                continue
            if not isinstance(v, dict):
                continue
            keys = {str(k).lower() for k in v}
            if {"left", "right", "lean"} <= keys:                                                 # tradeoff
                a, b, lean = str(v["left"]), str(v["right"]), _lean(v["lean"])
                intent.values[d.id] = (a if lean < 0 else b) if lean else BALANCED
                intent.values[f"{d.id}_lean"] = {"left": a, "right": b, "lean": lean}
                extra[d.id] = f"{d.label}: {lean_words(a, b, lean)}"
                continue
            if keys and keys <= {"must", "nice", "no"} and all(isinstance(x, list) for x in v.values()):
                v = {o: k for k in ("must", "nice", "no") for o in v.get(k) or []}               # tristate by group
                keys = {str(k).lower() for k in v}
            if "minutes" in keys and ("label" in keys or "place" in keys):                       # map_radius
                v = {"place": v.get("place") or v.get("label") or "", "minutes": v["minutes"]}
                keys = {"place", "minutes"}
            if "choice" in keys and keys <= {"choice", "date"}:                                   # when
                choice, date = str(v.get("choice") or "").strip(), str(v.get("date") or "").strip()
                day = _day(date)                   # never "nice": that name holds the likes list
                if choice.lower() == "by a date" or not choice:
                    intent.values[d.id] = f"by {day}" if date else "no fixed date"
                else:
                    intent.values[d.id] = f"{choice[:1].lower() + choice[1:]} (by {day})" if date else choice
                if date:
                    intent.values[f"{d.id}_date"] = date
                extra[d.id] = f"{d.label}: {intent.values[d.id]}"
                continue
            if {"comfort", "comfortable", "stretch"} & keys:
                comfort = v.get("comfortable", v.get("comfort"))
                stretch = v.get("stretch", comfort)
                intent.values[d.id] = stretch
                if comfort is not None and comfort != stretch:
                    intent.values[f"{d.id}_comfort"] = comfort
                    extra[d.id] = (f"{d.label}: comfortable at {_fmt(comfort, d.unit)}, could stretch to "
                                   f"{_fmt(stretch, d.unit)}")
            elif {"min", "max"} <= keys:
                intent.values[d.id] = v["max"]
                intent.values[f"{d.id}_min"] = v["min"]
                extra[d.id] = f"{d.label}: between {_fmt(v['min'], d.unit)} and {_fmt(v['max'], d.unit)}"
            elif {"place", "minutes"} <= keys:
                intent.values[d.id] = v["place"]
                intent.values[f"{d.id}_minutes"] = v["minutes"]
                extra[d.id] = f"{d.label}: within {v['minutes']} min of {_fmt(v['place'])}"
            elif v and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v.values()):
                ranked = [k for k, n in sorted(v.items(), key=lambda kv: -kv[1]) if n > 0]   # points
                intent.values[d.id] = ranked
                intent.values[f"{d.id}_weights"] = {k: v[k] for k in ranked}
                extra[d.id] = f"{d.label}, by weight: " + ", ".join(f"{k} {v[k]}" for k in ranked)
            elif v and all(str(x).lower() in ("must", "nice", "no") for x in v.values()):
                intent.values[d.id] = [k for k, x in v.items() if str(x).lower() == "no"]       # tristate
                musts = [k for k, x in v.items() if str(x).lower() == "must"]
                nice += [k for k, x in v.items() if str(x).lower() == "nice"]
                if musts:
                    intent.values[f"{d.id}_musts"] = musts
            elif v and all(str(x).lower() in ("yes", "no", "maybe") for x in v.values()):
                likes = [k for k, x in v.items() if str(x).lower() == "yes"]                    # swipe
                nos = [k for k, x in v.items() if str(x).lower() == "no"]
                intent.values[d.id] = likes
                bits = ([f"likes {', '.join(likes)}"] if likes else []) + ([f"not keen on {', '.join(nos)}"] if nos else [])
                if bits:
                    extra[d.id] = f"{d.label}: " + "; ".join(bits)
        except Exception:       # an answer it can't read never fails the brief: skip that row
            continue
    intent.values[FLEX_KEY] = flex
    intent.values[EXTRA_KEY] = list(extra.values())
    if NICE_FIELD not in (intent.values.get(EDITED_KEY) or []):      # likes they rewrote on the brief stay theirs
        intent.values[NICE_KEY] = list(dict.fromkeys(nice))
    return intent


def fill_place_defaults(pack, intent: Intent) -> Intent:
    """A place they skipped takes the question's default (else the pack's city), so no agent is sent without a
    destination. Shown on the brief like any answer, so they can see and change it."""
    city = str((pack.persona or {}).get("city") or "").strip()
    pdef = (pack.persona or {}).get("defaults") or {}
    for d in pack.dimensions:
        if d.kind != "place" or intent.values.get(d.id) not in (None, "", {}, []):
            continue
        q = next((q for q in pack.scripted if q["dimension"] == d.id), {})
        v = q.get("default") or pdef.get(d.id) or (f"{city} city centre" if city else None)
        if v:
            intent.values[d.id] = v
    return intent


def given(pack) -> dict:
    """What their goal already settled (the planner's given dimensions): dimension id -> value. Never asked."""
    g = (pack.persona or {}).get("given") or {}
    return {k: v for k, v in g.items() if pack.dimension(k) is not None and v not in (None, "", [])}


def given_lines(pack) -> list[str]:
    """The given values in plain words, for "You said: ..." on the survey and the brief."""
    out = []
    for k, v in given(pack).items():
        d = pack.dimension(k)
        out.append(f"{d.label}: {_fmt(v, d.unit)}")
    return out


def fill_given(pack, intent: Intent) -> Intent:
    """Values the goal already gave count as answered, so the agents use them and the brief plays them back."""
    for k, v in given(pack).items():
        intent.values.setdefault(k, v)
    return intent


def apply_given_edits(pack, intent: Intent, edits: dict | None) -> Intent:
    """They changed or removed a "You said" line on the brief: "Label: value" lines map back to their dimensions;
    a line taken away means the goal's value no longer holds. Then the brief's derived lines follow."""
    if not edits or "given" not in edits:
        return intent
    lines = edits["given"] if isinstance(edits["given"], list) else [edits["given"]]
    by_label = {pack.dimension(k).label.lower(): k for k in given(pack)}
    kept = {}
    for line in lines:
        label, _, rest = str(line).partition(":")
        k = by_label.get(label.strip().lower())
        if k and rest.strip():
            kept[k] = rest.strip()
    for k, old in given(pack).items():
        if k not in kept:
            intent.values[k] = "no preference"
            continue
        v = kept[k]
        if isinstance(old, (int, float)) and not isinstance(old, bool):
            m = re.search(r"-?\d[\d,]*\.?\d*", v)
            n = _num(m.group(0).replace(",", "")) if m else None
            v = (int(n) if float(n).is_integer() else n) if n is not None else v
        intent.values[k] = v
    return derive(pack, intent)


def derive(pack, intent: Intent) -> Intent:
    """Fill priorities, deal-breakers and trade-offs from the answers. Fields the user edited are left alone."""
    fill_given(pack, intent)
    normalize(pack, intent)
    if intent.answers:                    # only once they have answered something: never before the survey
        fill_place_defaults(pack, intent)
    edited = set(intent.values.get(EDITED_KEY) or [])
    flex = intent.values.get(FLEX_KEY) or {}
    pri, breakers, trades = [], [], []
    said = set(given(pack))
    for d in pack.dimensions:
        try:
            if d.id not in intent.values:
                continue
            v = intent.values[d.id]
            bend = flex.get(d.id) == "flexible"
            if d.hint == "flex":
                continue
            if d.kind == "rank" and isinstance(v, list):
                weights = intent.values.get(f"{d.id}_weights")
                if d.hint == "points" and (not weights or len({w for w in weights.values()}) <= 1):
                    continue        # no points spent (or an even split): not their priorities, so none are claimed
                pri = [_fmt(x) for x in v]
            elif d.id == "deal_breakers" or (d.hint in ("toggle_set", "tristate") and d.kind == "text"):
                items = v if isinstance(v, list) else [v] if v else []
                if bend:                                      # they said these can bend: avoid, never drop
                    trades += [f"Rather not: {_fmt(x)} (not a deal-breaker)" for x in items if _fmt(x) != "none"]
                else:
                    breakers += [f"No: {_fmt(x)}" for x in items]
                breakers += [f"Must have: {_fmt(x)}" for x in intent.values.get(f"{d.id}_musts") or []]
            elif isinstance(intent.values.get(f"{d.id}_lean"), dict):           # the trade-off dial
                t = intent.values[f"{d.id}_lean"]
                trades.append(f"{d.label}: {lean_words(t['left'], t['right'], t['lean'])}")
            elif d.kind == "number" and isinstance(v, (int, float)) and not isinstance(v, bool) and bend:
                if number_role(d) == "max":                                      # a ceiling that can stretch
                    trades.append(f"{d.label}: about {_fmt(v, d.unit)}, can go a little over for the right one")
                else:                                                            # a size or a count that can give
                    trades.append(f"{d.label}: {_fmt(v, d.unit)}, but can bend")
            elif d.id in flex and d.kind != "number":                            # timing, a place, a choice
                told = _said(d, intent)
                if told and told not in ("no preference", "none"):
                    (trades if bend else breakers).append(f"{d.label}: {told}" + (", but can bend" if bend else " (fixed)"))
            elif d.kind == "choice" and len(d.options) == 2 and v in d.options:
                other = d.options[1 - d.options.index(v)]
                trades.append(f"{d.label}: {v} over {other}")
            elif d.kind == "number" and d.min is not None and isinstance(v, (int, float)) and not isinstance(v, bool):
                role = number_role(d)
                if role == "max":
                    breakers.append(f"{d.label}: no more than {_fmt(v, d.unit)}")
                elif role == "min":
                    breakers.append(f"{d.label}: at least {_fmt(v, d.unit)}")
                elif d.id not in said:                # an exact need (a size): played back as it is, never a ceiling
                    breakers.append(f"{d.label}: {_fmt(v, d.unit)}")
            elif d.kind == "choice" and d.id not in said and (d.label, v) in requirements(pack, intent):
                breakers.append(f"{d.label}: {v}")    # a choice among several (a width, a fit) is what it must be
        except Exception:       # an answer it can't read never fails the brief: skip that row
            continue
    if "priorities" not in edited:
        intent.priorities = pri
    if "deal_breakers" not in edited:
        intent.deal_breakers = breakers
    if "trade_offs" not in edited:
        intent.trade_offs = trades
    if "may_do_alone" not in edited:
        intent.may_do_alone = _may_do_alone(pack)
    if "must_ask_first" not in edited:
        intent.must_ask_first = _must_ask_first(pack, intent)
    return intent


def _said(d, intent: Intent) -> str:
    """One answer in a few words, for a fixed or flexible line on the brief."""
    v = intent.values.get(d.id)
    mins = intent.values.get(f"{d.id}_minutes")
    if mins is not None:
        return f"within {mins} min of {_fmt(v)}"
    return _fmt(v, d.unit) if v not in (None, "", [], {}) else ""


def _may_do_alone(pack) -> list[str]:
    lenses = [s.get("lens") or s.get("name") for s in pack.sources if s.get("stage") not in ("check", "scout")]
    out = [f"Search and compare across sites ({', '.join(lenses)})" if lenses else "Search and compare across sites",
           "Shortlist and rank against your priorities",
           "Draft messages for you to read before anything is sent"]
    return out


def _must_ask_first(pack, intent: Intent) -> list[str]:
    out = [r[len("Never: "):][0].upper() + r[len("Never: ") + 1:].rstrip(".") for r in rules_for(pack)
           if r.startswith("Never: ")]
    out.append("Pay, sign, or submit your personal details anywhere")
    flex = intent.values.get(FLEX_KEY) or {}
    nums = [d for d in pack.dimensions if d.kind == "number" and d.id in intent.values and number_role(d) == "max"
            and isinstance(intent.values[d.id], (int, float)) and not isinstance(intent.values[d.id], bool)]
    limits = [f"{d.label} ({_fmt(intent.values[d.id], d.unit)})" for d in nums if flex.get(d.id) != "flexible"]
    bends = [f"{d.label} ({_fmt(intent.values[d.id], d.unit)})" for d in nums if flex.get(d.id) == "flexible"]
    if limits:
        out.append("Going past your limits: " + "; ".join(limits))
    if bends:                       # they said these can bend a little: ask only before going further
        out.append(f"Going more than about {int(FLEX_STRETCH * 100)}% past: " + "; ".join(bends))
    return out


# ---------- seams ----------

def progress(pack, intent: Intent) -> dict:
    dims = _scripted_dims(pack)
    return {"asked": sum(1 for d in dims if d in intent.values), "total": len(dims)}


def fallback_invitation(pack, intent: Intent) -> dict | None:
    done = _answered(intent)
    for inv in pack.scripted:
        if inv["dimension"] not in done:
            return dict(inv)
    return None


INVITE_SYSTEM = """You help someone tell an agent what they really want. You never show a blank chat box:
you ask one warm, specific question at a time, using a small interactive widget.
Pick the ONE unanswered dimension that matters most next, given what they have said so far.
Word a short prompt (one sentence, under 20 words) that speaks to them by name where natural and refers to what
they already said when you can. Then a one-line "why" (under 18 words) saying how the answer changes the search.
Never invent options, numbers or limits: the widget's options and bounds are fixed. Plain English, no jargon."""


async def next_invitation(pack, intent: Intent) -> dict | None:
    derive(pack, intent)
    done = _answered(intent)
    missing = [d for d in _scripted_dims(pack) if d not in done]
    if not missing:
        return None
    fallback = fallback_invitation(pack, intent)
    allowed = {}
    for dim_id in missing:
        dim = pack.dimension(dim_id)
        if dim:
            allowed[dim_id] = _widgets_for(dim, _base_invitation(pack, dim_id))
    if not allowed:
        return fallback
    cands = []
    for dim_id, widgets in allowed.items():
        d = pack.dimension(dim_id)
        base = _base_invitation(pack, dim_id)
        c = {"dimension": dim_id, "label": d.label, "widgets": widgets, "seed_prompt": base.get("prompt", ""),
             "seed_why": base.get("why", "")}
        if d.options:
            c["options"] = d.options
        cands.append(c)
    user = (f"Their goal: {pack.goal}\nWho they are: {pack.persona.get('name', '')}. "
            f"{pack.persona.get('situation', '')}\n\nWhat they've told us so far:\n{_answers_text(pack, intent)}\n\n"
            f"Unanswered dimensions you can ask about (pick one, use one of its widgets):\n"
            f"{json.dumps(cands, ensure_ascii=False, indent=1)}")
    schema = {"type": "object", "properties": {
        "dimension": {"type": "string", "enum": list(allowed)},
        "widget": {"type": "string", "enum": sorted({w for ws in allowed.values() for w in ws})},
        "prompt": {"type": "string"}, "why": {"type": "string"}},
        "required": ["dimension", "widget", "prompt", "why"]}
    try:
        out = await asyncio.wait_for(call_model(INVITE_SYSTEM, user, schema, model="haiku",
                                                timeout=INVITE_TIMEOUT), INVITE_TIMEOUT)
        dim_id, widget = out.get("dimension"), out.get("widget")
        prompt, why = str(out.get("prompt", "")).strip(), str(out.get("why", "")).strip()
        if dim_id not in allowed or widget not in allowed[dim_id] or len(prompt) < 8 or len(why) < 8:
            return fallback
        inv = _base_invitation(pack, dim_id)
        if widget != inv.get("widget"):
            dim = pack.dimension(dim_id)
            if not _widget_fits(widget, inv, dim):
                return fallback
            inv = widget_params(dict(inv, widget=widget), dim)
        inv.update(widget=widget, prompt=prompt, why=why)
        return inv
    except Exception:
        return fallback


# ---------- the shortlist's key facts follow what this person cares about ----------

_STOPW = {"with", "near", "good", "more", "less", "than", "that", "have", "from", "your", "nearby", "short", "real"}


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", str(text).lower()) if w not in _STOPW}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")[:30] or "fact"


def tailor(pack, intent: Intent) -> None:
    """Rebuild the shortlist's key facts from the confirmed brief: the price first, then their top three
    priorities, then their must-haves, each a fact the listing agents are asked to return. Keeps the plan's own
    facts after those (up to six in all). Leaves everything as planned when nothing maps. Safe to call again."""
    if not getattr(pack, "_orig_glance", None):
        pack._orig_glance = [dict(g) for g in (pack.glance or [])]
        pack._orig_tasks = {s.get("id"): s.get("task", "") for s in pack.sources}
    orig = [dict(g) for g in pack._orig_glance]
    wanted = list(intent.priorities[:3])
    for d in pack.dimensions:
        wanted += [str(m) for m in intent.values.get(f"{d.id}_musts") or []]
    if not wanted:
        pack.glance = orig
        return

    def match(label):
        w = _words(label)
        return next((g for g in orig if w and w & _words(f"{g.get('key', '')} {g.get('label', '')}")), None)

    money = next((g for g in orig if g.get("kind") == "money"), None)
    if money is None and any(d.kind == "number" and d.unit and len(d.unit) == 1 and not d.unit.isalpha()
                             for d in pack.dimensions):
        money = {"key": "price", "label": "Price", "from": "listing", "kind": "money"}
    out = [money] if money else []
    musts = set(wanted[len(intent.priorities[:3]):])
    for label in wanted:
        g = match(label) or {"key": _slug(label), "label": label, "from": "listing",
                             "kind": "yesno" if label in musts else "text",
                             **({"words": sorted(_words(label))[:2] or [_slug(label)]} if label in musts else {})}
        if all(g["key"] != x["key"] for x in out):
            out.append(g)
    for g in orig:
        if len(out) >= 6:
            break
        if all(g["key"] != x["key"] for x in out):
            out.append(g)
    pack.glance = out[:6]
    new = [g for g in pack.glance if g.get("from") == "listing" and all(g["key"] != o["key"] for o in orig)]
    for src in pack.sources:
        base = pack._orig_tasks.get(src.get("id"), src.get("task", ""))
        if src.get("stage") in ("listing", "check") and new:
            src["task"] = base + (" Also put these in facts, using exactly these keys: "
                                  + "; ".join(f'{g["key"]} ({g["label"]})' for g in new)
                                  + '. Write "unknown" when the page doesn\'t say.')
        else:
            src["task"] = base
    facts = (((pack.result_schema or {}).get("properties", {}).get("findings", {}).get("items", {})
              .get("properties", {})).get("facts"))
    if isinstance(facts, dict):
        facts.setdefault("properties", {}).update({g["key"]: {"type": "string"} for g in new})


def intent_text(pack, intent: Intent) -> str:
    derive(pack, intent)
    try:
        tailor(pack, intent)
    except Exception:
        pass
    lines = [f"Goal: {pack.goal}"]
    if intent.priorities:
        lines.append("What matters most, in order: " + "; ".join(f"{i}. {p}" for i, p in
                                                                enumerate(intent.priorities, 1)))
    if intent.deal_breakers:
        lines.append("Deal-breakers (drop anything that breaks one): " + "; ".join(intent.deal_breakers))
    if intent.trade_offs:
        lines.append("Trade-offs they'd make: " + "; ".join(intent.trade_offs))
    vals = [f"{d.label}: {_fmt(intent.values[d.id], d.unit)}" for d in pack.dimensions
            if d.id in intent.values and d.kind != "rank"]
    if vals:
        lines.append("Their answers: " + "; ".join(vals))
    for x in intent.values.get(EXTRA_KEY) or []:
        lines.append(x)
    flex = intent.values.get(FLEX_KEY) or {}
    labels = {d.id: d.label for d in pack.dimensions}
    hold = [labels[k] for k, s in flex.items() if s == "fixed" and k in labels]
    give = [labels[k] for k, s in flex.items() if s == "flexible" and k in labels]
    if hold:
        lines.append("Hold exactly, never stretch: " + "; ".join(hold))
    if give:
        lines.append(f"May stretch a little (about {int(FLEX_STRETCH * 100)}%) for a clearly better option, and say so: "
                     + "; ".join(give))
    if intent.values.get(NICE_KEY):
        lines.append("Nice to have (not required): " + "; ".join(intent.values[NICE_KEY]))
    kept = remembered(pack, intent)
    if kept:
        lines.append("From earlier journeys (they kept these): " + " ".join(kept))
    if intent.must_ask_first:
        lines.append("Ask before: " + "; ".join(intent.must_ask_first))
    if intent.notes:
        lines.append("Notes: " + intent.notes)
    return "\n".join(lines)


def apply_edits(intent: Intent, edits: dict | None) -> Intent:
    if not edits:
        return intent
    edited = set(intent.values.get(EDITED_KEY) or [])
    for field, val in edits.items():
        if field in EDITABLE:
            items = val if isinstance(val, list) else [val]
            setattr(intent, field, [str(x).strip() for x in items if str(x).strip()])
            edited.add(field)
        elif field == NICE_FIELD:                         # they changed what they'd love on the brief
            items = val if isinstance(val, list) else [val]
            intent.values[NICE_KEY] = [str(x).strip() for x in items if str(x).strip()]
            edited.add(field)
        elif field == "notes":
            intent.notes = " ".join(val) if isinstance(val, list) else str(val)
        elif field == "remembered":                       # they removed a remembered line on the brief
            items = val if isinstance(val, list) else [val]
            intent.values[REMEMBERED_KEY] = [re.sub(r"^Remembered from last time:\s*", "", str(x)).strip()
                                             for x in items if str(x).strip()]
        elif field in ("focus", intent.values.get(FOCUS_DIM_KEY)) and intent.values.get(FOCUS_DIM_KEY):
            items = val if isinstance(val, list) else [x for x in str(val).split(",")]
            intent.values[intent.values[FOCUS_DIM_KEY]] = [str(x).strip() for x in items if str(x).strip()]
            intent.values[FOCUS_WHY_KEY] = "Your choice."
    if edited:
        intent.values[EDITED_KEY] = sorted(edited)
    return intent


PLAYBACK_SYSTEM = """You play someone's intent back to them on one screen before an agent goes to work for them.
Warm, plain English, short lines. Quote their own answers. Never add wishes they didn't express.
headline: one sentence (under 14 words) capturing what they're after.
summary: two sentences max.
priorities: their ranked priorities in order, each a short line.
deal_breakers: each hard no as a short line.
trade_offs: each trade-off as "X over Y" in their words, short lines."""


def fallback_playback(pack, intent: Intent) -> dict:
    derive(pack, intent)
    who = pack.persona.get("name", "you")
    top = intent.priorities[0] if intent.priorities else None
    headline = f"{pack.title}, with {top.lower()} first" if top else pack.title
    summary = f"{who}: {pack.goal}"
    if intent.trade_offs:
        summary += f" You'd take {intent.trade_offs[0].split(': ', 1)[-1]}."
    out = {"headline": headline, "summary": summary, "priorities": list(intent.priorities),
           "deal_breakers": list(intent.deal_breakers), "trade_offs": list(intent.trade_offs),
           "may_do_alone": list(intent.may_do_alone), "must_ask_first": list(intent.must_ask_first)}
    if intent.values.get(NICE_KEY):
        out["nice_to_haves"] = list(intent.values[NICE_KEY])
    said = given_lines(pack)
    if said:
        out["given"] = said
    kept = remembered(pack, intent)
    if kept:
        out["remembered"] = [f"Remembered from last time: {m}" for m in kept]
    focus = _focus_brief(pack, intent)
    if focus:
        out["focus"] = focus
    return out


def remembered(pack, intent: Intent) -> list[str]:
    """The remembered facts still on the brief: what they kept, else everything recalled for this journey."""
    if REMEMBERED_KEY in intent.values:
        return list(intent.values[REMEMBERED_KEY] or [])
    return list(_LAST_MEMORY.get(pack.name) or [])


def _focus_dim(pack):
    """The from-scout dimension the agent fills itself (no question asks it)."""
    asked = {q["dimension"] for q in pack.scripted}
    return next((d for d in pack.dimensions if getattr(d, "from_scout", False) and d.id not in asked), None)


def _focus_brief(pack, intent: Intent) -> dict | None:
    dim = _focus_dim(pack)
    items = intent.values.get(dim.id) if dim else None
    if not dim or not isinstance(items, list) or not items:
        return None
    noun = str((pack.candidates or {}).get("label") or "").strip()
    label = f"{noun[:1].upper() + noun[1:]}s we'll research first" if noun else f"{dim.label}: researched first"
    why = str(intent.values.get(FOCUS_WHY_KEY) or "").strip()
    line = f"{label}: {', '.join(map(str, items))}" + (f" — {why}" if why else "")
    return {"label": label, "items": [str(x) for x in items], "why": why, "line": line, "field": "focus"}


PICK_SYSTEM = """You choose which few candidates an agent should research first for someone, from a quick first look
at the real world. Pick exactly the requested number from the list, the ones that best fit their hard limits
(numbers they gave) and their priorities in order. why: ONE short sentence, under 22 words, naming the one or two facts
that decided it, said as rough first-look facts ("a quick search suggests..."). No lists of numbers. Never invent facts or candidates."""


async def pick_candidates(pack, intent: Intent, scout: dict | None, n: int = 3) -> dict:
    """{chosen: [n names from the scout's candidates], why}. Fallback: the first n candidates."""
    cands = list(dict.fromkeys(str(c).strip() for c in (scout or {}).get("candidates") or [] if str(c).strip()))
    base = {"chosen": cands[:n], "why": ""}
    if len(cands) <= n:
        return base
    facts = [f for f in (scout or {}).get("facts") or [] if isinstance(f, dict) and f.get("fact")]
    user = (f"Their goal: {pack.goal}\nWhat they told us:\n{_answers_text(pack, intent)}\n\n"
            f"Facts from a quick first look:\n" + ("\n".join(f"- {f['fact']} (source: {f.get('source', '')})"
                                                     for f in facts) or "(none)")
            + f"\n\nCandidates (pick {n}): {json.dumps(cands, ensure_ascii=False)}")
    schema = {"type": "object", "properties": {
        "chosen": {"type": "array", "items": {"type": "string", "enum": cands}}, "why": {"type": "string"}},
        "required": ["chosen", "why"]}
    try:
        out = await asyncio.wait_for(call_model(PICK_SYSTEM, user, schema, model="sonnet", timeout=PICK_TIMEOUT),
                                     PICK_TIMEOUT)
    except Exception:
        return base
    chosen = list(dict.fromkeys(c for c in out.get("chosen") or [] if c in cands))
    why = str(out.get("why") or "").strip()
    if len(chosen) != n or len(why) < 12:
        return base
    return {"chosen": chosen, "why": why}


async def _ensure_focus(pack, intent: Intent, scout: dict | None) -> None:
    """Fill the from-scout dimension the user is not asked about, once, with the agent's own pick."""
    dim = _focus_dim(pack)
    if not dim or intent.values.get(dim.id):
        return
    scout = scout if scout is not None else _LAST_SCOUT.get(pack.name)
    if not (scout or {}).get("candidates"):
        return
    got = await pick_candidates(pack, intent, scout)
    if got["chosen"]:
        intent.values[dim.id] = got["chosen"]
        intent.values[FOCUS_DIM_KEY] = dim.id
        intent.values[FOCUS_WHY_KEY] = got["why"]


async def playback(pack, intent: Intent, scout: dict | None = None, memory: list[str] | None = None) -> dict:
    """The brief. Also picks, once and alongside the wording, which candidates to research first."""
    if memory is not None:
        _LAST_MEMORY[pack.name] = [str(m) for m in memory]
    res, _ = await asyncio.gather(_playback_text(pack, intent), _ensure_focus(pack, intent, scout),
                                  return_exceptions=True)
    if isinstance(res, BaseException):
        try:
            res = fallback_playback(pack, intent)
        except Exception:                 # never fail "Play it back": a bare brief they can still correct
            res = {"headline": pack.title, "summary": pack.goal, "priorities": list(intent.priorities),
                   "deal_breakers": list(intent.deal_breakers), "trade_offs": list(intent.trade_offs),
                   "may_do_alone": list(intent.may_do_alone), "must_ask_first": list(intent.must_ask_first)}
    try:
        focus = _focus_brief(pack, intent)
    except Exception:
        focus = None
    if focus:
        res["focus"] = focus
    return res


async def _playback_text(pack, intent: Intent) -> dict:
    base = fallback_playback(pack, intent)
    edited = set(intent.values.get(EDITED_KEY) or [])
    user = (f"Goal: {pack.goal}\nWho: {pack.persona.get('name', '')}. {pack.persona.get('situation', '')}\n\n"
            f"Their answers:\n{_answers_text(pack, intent)}\n\nStructured:\n"
            f"priorities (in order): {intent.priorities}\ndeal_breakers: {intent.deal_breakers}\n"
            f"trade_offs: {intent.trade_offs}")
    lst = {"type": "array", "items": {"type": "string"}}
    schema = {"type": "object", "properties": {"headline": {"type": "string"}, "summary": {"type": "string"},
                                               "priorities": lst, "deal_breakers": lst, "trade_offs": lst},
              "required": ["headline", "summary", "priorities", "deal_breakers", "trade_offs"]}
    try:
        out = await asyncio.wait_for(call_model(PLAYBACK_SYSTEM, user, schema, model="haiku",
                                                timeout=PLAYBACK_TIMEOUT), PLAYBACK_TIMEOUT)
        if len(str(out.get("headline", "")).strip()) < 8 or len(str(out.get("summary", "")).strip()) < 12:
            return base
        res = dict(base, headline=str(out["headline"]).strip(), summary=str(out["summary"]).strip())
        for k in ("priorities", "deal_breakers", "trade_offs"):
            got = [str(x).strip() for x in out.get(k) or [] if str(x).strip()]
            # keep the model's wording only if it kept every item; edited fields always show the user's words
            if k not in edited and len(got) == len(base[k]):
                res[k] = got
        return res
    except Exception:
        return base


# ---------- the grounded survey: the whole set of questions at once, built on what the scout found ----------

SURVEY_TIMEOUT = 20
SURVEY_MODEL = "sonnet"
CHOICE_WIDGETS = OPTION_WIDGETS

SURVEY_SYSTEM = """You turn someone's vague goal into a short, friendly survey, grounded in what a quick look at the
real world just found. You get the fixed list of questions (each with its widget options and the facts found).
For EACH question: write a warm, specific prompt (one sentence, under 20 words) that speaks to them, and a
"why we ask" line (under 22 words) that cites one real fact from the list in plain words
(e.g. "Typical prices there run around X, so this decides where we can look."). Give the index of the fact you cite,
or -1 if none genuinely bears on that question (then keep the why plain and true; never force a fact
that doesn't explain why we ask). Order the questions so the most decisive come first. Never invent facts, numbers or options.
Pick each question's widget from the ones listed for it, choosing the one that asks it most naturally:
budget_band for a money ceiling (a comfortable figure and a stretch), points to weigh priorities (share 100 points),
tristate for must-haves vs nice-to-haves vs hard nos (must / nice / no per option); a deal-breakers question asks both
ways, which they'd love and which are a no, never only "hard no"; range for a min-max band, dial or
slider for one number, stepper for a small count, scale for "how much do you care" (1-5), swipe to react to a few
concrete examples, map_radius for a place plus how far they'd travel. Keep the pack's widget if none fits better.
These facts come from a quick first look, not careful measurement, and agents will check them properly later.
So when a why line quotes a number, say where it came from and that it is rough (e.g. "a quick search suggests
about X", "local guides put it at around X"); never present it as measured or door to door.
tradeoff fits a two-way choice when both sides matter and the question is how far they lean (five stops, from
"clearly the first" through "even" to "clearly the second"); flex always stays itself and comes last.
title: under 8 words. intro: one or two sentences saying what we found and why these questions."""


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _snap(v, lo, hi, step):
    v = max(lo, min(hi, v))
    if step:
        v = lo + round((v - lo) / step) * step
        v = max(lo, min(hi, v))
    return int(v) if float(v).is_integer() else v


def _ground(pack, inv: dict, scout: dict) -> dict:
    """Bounds, default and options from the scout, never wider than the pack allows."""
    inv = dict(inv)
    dim = pack.dimension(inv["dimension"])
    if not dim:
        return inv
    r = (scout.get("ranges") or {}).get(dim.id) or {}
    if inv.get("widget") == "slider" and r:
        plo = _num(inv.get("min", dim.min))
        phi = _num(inv.get("max", dim.max))
        lo, hi, typ = _num(r.get("min")), _num(r.get("max")), _num(r.get("typical"))
        step = _num(inv.get("step")) or 0
        if plo is not None and phi is not None:
            # Real ranges may only widen the slider; they never narrow it or move its default (the pack's
            # default stands: a typical local price is not what this person can spend).
            nlo = min(plo, lo) if lo is not None else plo
            nhi = max(phi, hi) if hi is not None else phi
            if step:
                nlo = plo - math.ceil((plo - nlo) / step) * step
                nhi = phi + math.ceil((nhi - phi) / step) * step
            inv["min"], inv["max"] = (int(nlo) if float(nlo).is_integer() else nlo,
                                      int(nhi) if float(nhi).is_integer() else nhi)
    cands = [str(c) for c in (scout.get("candidates") or []) if str(c).strip()]
    if inv.get("widget") in CHOICE_WIDGETS and cands and (
            getattr(dim, "from_scout", False) or (not inv.get("options") and not dim.options)):
        inv["options"] = list(dict.fromkeys(cands))[:8]
    return inv


_LAST_MEMORY: dict[str, list[str]] = {}       # pack name -> what we remembered for the latest survey
REMEMBERED_KEY = "_remembered"                 # values: the remembered facts they kept on the brief


def _prefill(q: dict, memory: list[str]) -> dict:
    """Start a question from what we remembered: options a remembered fact names are preselected, and the why
    says so. They still see and can change it."""
    opts = list(q.get("options") or [])
    if not memory or not opts:
        return q
    if q.get("widget") in ("tradeoff", "flex"):
        return _prefill_card(q, opts, memory)
    for fact in memory:
        low = fact.lower()
        hits = [o for o in opts if o.lower() in low]
        if not hits:
            continue
        hits.sort(key=lambda o: low.index(o.lower()))
        q = dict(q, remembered=fact, why=f"Remembered from last time: {fact}")
        w = q.get("widget")
        if w == "tristate":
            q["default"] = {"must": [], "nice": [], "no": hits}
        elif w == "toggle_set":
            q["default"] = hits
        elif w == "rank":
            q["default"] = hits + [o for o in opts if o not in hits]
        elif w == "points":
            share = {o: 0 for o in opts}
            for i, o in enumerate(hits):
                share[o] = max(5, 50 // (i + 1))
            q["default"] = share
        elif w in ("choice", "this_or_that", "swipe"):
            q["default"] = hits[0]
        return q
    return q


def _prefill_card(q: dict, opts: list[str], memory: list[str]) -> dict:
    """The trade-off dial and fixed-or-flexible card read back the brief lines they wrote last time, so a remembered
    answer is set on the card (and carried if they just press Next), not only named in the why."""
    if q.get("widget") == "tradeoff" and len(opts) == 2:
        a, b = opts
        for fact in memory:
            low = fact.lower()
            if a.lower() not in low or b.lower() not in low:
                continue
            if "matter as much" in low:
                lean = 0
            elif f"{a.lower()} over {b.lower()}" in low:                         # "X over Y": X wins
                lean = -2 if "clearly" in low else -1
            elif f"{b.lower()} over {a.lower()}" in low:
                lean = 2 if "clearly" in low else 1
            else:
                continue
            return dict(q, default=lean, remembered=fact, why=f"Remembered from last time: {fact}")
        return q
    state, used = {}, None
    for o in opts:                                   # flex: how each answer read on the last brief
        for fact in memory:
            low, ol = fact.lower(), o.lower()
            if ol not in low:
                continue
            if f"{ol}: about" in low and "a little over" in low or f"{ol}:" in low and "can bend" in low:
                state[o], used = "flexible", used or fact
            elif f"{ol}: no more than" in low or f"{ol}:" in low and "(fixed)" in low:
                state[o], used = "fixed", used or fact
            if o in state:
                break
    if not state:
        return q
    return dict(q, default=state, remembered=used, why=f"Remembered from last time: {used}")


def _preferred(pack, q: dict) -> dict:
    """The richer control where it clearly fits better: a money ceiling as comfortable + stretch, a hard-no list
    as must / nice / no."""
    d = pack.dimension(q["dimension"])
    if d is None:
        return q
    want = None
    if d.kind == "number" and d.unit and len(d.unit) == 1 and not d.unit.isalpha() and q.get("widget") == "slider":
        want = "budget_band"
    elif d.kind == "text" and q.get("widget") == "toggle_set" and (q.get("options") or d.options):
        want = "tristate"
    if want and want in _widgets_for(d, q) and _widget_fits(want, q, d):
        q = widget_params(dict(q, widget=want), d)
    return q


def _flex_last(questions: list[dict]) -> list[dict]:
    """A fixed-or-flexible question reads the other answers, so it always comes after them."""
    return [q for q in questions if q.get("widget") != "flex"] + [q for q in questions if q.get("widget") == "flex"]


def fallback_survey(pack, scout: dict | None = None) -> dict:
    """The pack's scripted questions as one survey; real ranges still applied, scripted options kept."""
    scout = dict(scout or {}, candidates=[])
    out = {"title": pack.title, "intro": pack.goal,
           "questions": _flex_last([_preferred(pack, _ground(pack, inv, scout)) for inv in pack.scripted]),
           "grounded_in": []}
    if given_lines(pack):
        out["given"] = given_lines(pack)
    return out


async def make_survey(pack, goal: str, scout: dict | None, memory: list[str] | None = None) -> dict:
    scout = scout or {}
    _LAST_SCOUT[pack.name] = scout
    memory = [str(m).strip() for m in memory or [] if str(m).strip()]
    _LAST_MEMORY[pack.name] = memory
    base = fallback_survey(pack, scout)
    base["questions"] = [_prefill(q, memory) for q in base["questions"]]
    if not base["questions"]:             # nothing worth asking: no wording pass, the brief comes next
        return base
    facts = [f for f in (scout.get("facts") or []) if isinstance(f, dict) and f.get("fact")]
    full = [_ground(pack, inv, scout) for inv in pack.scripted]      # with the scout's candidates
    dims = [q["dimension"] for q in full]
    by_dim = {q["dimension"]: q for q in full}
    qs_in = []
    for q in full:
        d = pack.dimension(q["dimension"])
        c = {"dimension": q["dimension"], "label": d.label if d else q["dimension"],
             "widgets": _widgets_for(d, q) if d else [q["widget"]], "seed_prompt": q.get("prompt", ""),
             "seed_why": q.get("why", "")}
        for k in ("options", "min", "max", "default", "unit"):
            if k in q:
                c[k] = q[k]
        qs_in.append(c)
    user = (f"Their goal, in their words: {goal}\nThe kind of job: {pack.goal}\n"
            f"Who (if it helps): {pack.persona.get('name', '')}. {pack.persona.get('situation', '')}\n\n"
            f"Facts found just now (cite by index):\n"
            + ("\n".join(f"[{i}] {f['fact']} (source: {f.get('source', '')})" for i, f in enumerate(facts))
               or "(none)")
            + f"\nCandidates found: {', '.join(map(str, scout.get('candidates') or [])) or '(none)'}\n"
            + ("What we know about them from before (cite by index in 'remembered' when a question is already "
               "answered by it; then word the question as a quick confirmation):\n"
               + "\n".join(f"[{i}] {m}" for i, m in enumerate(memory)) + "\n" if memory else "")
            + ("Already settled by their goal (never ask these again; a prompt may build on them): "
               + "; ".join(given_lines(pack)) + "\n" if given_lines(pack) else "")
            + f"\nQuestions (keep every one; use one of its widgets):\n{json.dumps(qs_in, ensure_ascii=False, indent=1)}")
    schema = {"type": "object", "properties": {
        "title": {"type": "string"}, "intro": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "object", "properties": {
            "dimension": {"type": "string", "enum": dims},
            "widget": {"type": "string", "enum": sorted({w for c in qs_in for w in c["widgets"]})},
            "prompt": {"type": "string"}, "why": {"type": "string"}, "fact": {"type": "integer"},
            "remembered": {"type": "integer"}},
            "required": ["dimension", "widget", "prompt", "why", "fact"]}}},
        "required": ["title", "intro", "questions"]}
    try:
        out = await asyncio.wait_for(call_model(SURVEY_SYSTEM, user, schema, model=SURVEY_MODEL,
                                                timeout=SURVEY_TIMEOUT), SURVEY_TIMEOUT)
    except Exception:
        return base
    title, intro = str(out.get("title", "")).strip(), str(out.get("intro", "")).strip()
    if len(title) < 4 or len(intro) < 12:
        return base
    questions, cited, used = [], [], set()
    for q in out.get("questions") or []:
        dim_id = q.get("dimension")
        if dim_id not in by_dim or dim_id in used:
            continue
        inv = dict(by_dim[dim_id])
        d = pack.dimension(dim_id)
        widget = q.get("widget")
        prompt, why = str(q.get("prompt", "")).strip(), str(q.get("why", "")).strip()
        if len(prompt) >= 8 and len(why) >= 8:
            inv.update(prompt=prompt, why=why)
            ok_widget = d is not None and widget in _widgets_for(d, by_dim[dim_id])
            if ok_widget and widget != inv["widget"]:
                ok_widget = _widget_fits(widget, inv, d)
            if ok_widget and widget != inv["widget"]:
                inv = widget_params(dict(inv, widget=widget), d)
            fi = q.get("fact")
            if isinstance(fi, int) and 0 <= fi < len(facts) and facts[fi] not in cited:
                cited.append(facts[fi])
        ri = q.get("remembered")
        inv = _prefill(inv, [memory[ri]] if isinstance(ri, int) and 0 <= ri < len(memory) else memory)
        used.add(dim_id)
        questions.append(inv)
    questions += [_prefill(by_dim[d], memory) for d in dims if d not in used]   # never lose a question the pack needs
    questions = _flex_last([_preferred(pack, q) for q in questions])
    grounded = [{"fact": str(f["fact"]), "source": str(f.get("source", "")), "url": str(f.get("url", ""))}
                for f in cited]
    out = {"title": title, "intro": intro, "questions": questions, "grounded_in": grounded}
    if given_lines(pack):
        out["given"] = given_lines(pack)
    return out
