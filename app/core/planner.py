"""The planner: turn a person's goal (and an optional scout) into a complete journey plan, a Pack, at run time.

Domain-free. The model drafts the plan (questions, research lenses on real sites, the act step); code builds the
parts that must be fixed (invitations, task wrapper, result shape, core guardrails), checks every field, retries once
with the errors, and otherwise falls back to the nearest example pack or a minimal generic plan.
"""
from __future__ import annotations
import asyncio, copy, hashlib, json, os, re
from urllib.parse import urlparse

from app.core.engine import _fmt, flex_targets
from app.core.model import call_model
from app.core.packs import PACKS_DIR, WIDGETS, Dimension, Pack, list_packs, load_pack

PLAN_MODEL = "sonnet"
PLAN_TIMEOUT = 60
PLAN_TOTAL = float(os.environ.get("GIST_PLAN_TIMEOUT", "90")) - 8   # both tries end before the session stops waiting
MIN_TRY = 15                                                         # seconds a try needs to be worth starting
DEFAULT_BUDGET = {"max_agents": 6, "max_minutes": 4}
KINDS = ["number", "choice", "rank", "bool", "place", "text"]
STAGES = ["scout", "area", "listing", "check"]
GLANCE_KINDS = ["money", "count", "yesno", "minutes", "rating", "text"]
RUN_AGENT = "h/web-surfer-flash"
SCOUT_AGENT = "h/web-scraper-flash"
PER_CANDIDATE_AGENTS = 3          # the executor fans an area lens out over up to three candidates
LATER_FANOUT = 2                  # and later per-candidate / per-listing stages over the best two
RUN_PLACEHOLDERS = {"intent", "guardrails", "candidates", "candidate", "areas", "task", "url", "listing_url",
                    "city", "goal"}
ACT_PLACEHOLDERS = {"title", "slots", "message", "contact_name", "contact_email", "contact_phone", "url",
                    "listing_url", "city"}
PHOTO_ASK = (" Put the listing's main photo image address in facts.photo: the https URL of the first gallery image "
             "(ending in .jpg/.jpeg/.png/.webp, or from the site's image CDN), never a page link.")
TIMING = re.compile(r"\b(when|how soon|by when|deadline|timeline|timeframe|time frame|date|move in|start date|"
                    r"get the keys|need it by|in time for)\b")
ACCOUNT_ONLY = ("ebay.co.uk", "ebay.com", "facebook.com", "gumtree.com", "vinted.co.uk", "preloved.co.uk",
                "depop.com", "craigslist.org")    # contacting a seller there needs the person's own login
WHEN_CHOICES = ["As soon as possible", "Within a month", "1–3 months", "3–6 months", "Flexible"]   # the widget's own
GENERIC_GUARDRAILS = ["submit any form with personal details", "pay, reserve or check out",
                      "send a message or enquiry"]

TASK_TEMPLATE = """You are one of several agents helping {role}. Your part: {task}
Start at {url}. Work quickly; skip cookie banners; don't read more than you need.
What they want (respect it, quote it in your reasons):
{intent}
Rules you must follow:
{guardrails}
If what you find conflicts with what they want, stop and ask one short question with two or three concrete
options, instead of guessing.
Answer in the JSON shape you were given."""

RESULT_SCHEMA = {"type": "object", "properties": {
    "findings": {"type": "array", "items": {"type": "object", "properties": {
        "subject": {"type": "string"}, "summary": {"type": "string"}, "score": {"type": "number"},
        "facts": {"type": "object"}, "url": {"type": "string"}}, "required": ["subject", "summary"]}},
    "note": {"type": "string"}}, "required": ["findings"]}

SLOT_RULES = {"weekday": {"from": "17:30", "to": "19:30"}, "weekend": {"from": "10:00", "to": "16:00"},
              "length_minutes": 45, "days_ahead": 10, "count": 3}

SYSTEM = """You plan how a team of browser agents will get a real person's job done across real public websites.
From their goal, write the whole journey as JSON:
- title (2-4 words) and goal (one line, in their terms). persona: situation (one sentence from the goal only; never
  invent names, say "you"), opening (the goal as they'd say it), city (if one is named or obvious, else "").
- dimensions: the things that change what the agents search, which sites they use, how they rank, or what they
  act on. First list what their goal, what we know about them and the first look already settle, each as a
  dimension with given true and default set to exactly what they said (a budget, a size, a place, a date, a fit, how
  they use it); a given dimension is never asked, it is played back to them as "You said" and the agents use it.
  Then ask (given false) a question only when it earns its place: nothing above settles it, and its answer would
  genuinely change the search, the sites, the ranking or the action and meaningfully narrow the options. Judge each
  question by how much its answer changes the result; there is no target number. Never ask something already
  settled, and never ask for the sake of asking: if nothing is worth asking, ask nothing (the brief still plays
  the goal back for them to correct). Put the highest-value questions first. Each has
  id (snake_case), label, kind (number|choice|rank|bool|place|text), hint (widget: slider for numbers,
  this_or_that for a two-way choice, choice for 3+, rank to order 4-6 options, toggle_set for likes and deal-breakers (the person marks each option as one they'd love or a hard no; id it deal_breakers),
  map_pin for a place, text otherwise; richer ones when they fit better: budget_band for a money ceiling,
  points to weigh priorities, tristate for must-haves vs nice-to-haves vs hard nos, range for a min-max band, dial, stepper
  for a small count, scale for 1-5 importance, swipe for reacting to concrete examples, map_radius for a place and
  travel time, when for ANY timing or deadline question: 3-5 chips you write for this goal (a trip: "This
  weekend" / "Next weekend" / "In a month"; a move: "As soon as possible" / "Within 3 months"), plus an optional
  date). Ask a timing question only when timing changes what is found or what is done next. Use text only for a genuinely open description, at most one per survey, and give it 3-5
  short example answers in "examples" (a few words each) so it is a tap, not a blank box, options (for choice/rank/toggle_set/tristate/points/swipe), unit/min/max/default for numbers
  (a sensible slider range around what they said, realistic for what is actually being bought or booked; money
  in whole units of the currency, never in thousands: write 400000, not 400 or "400k"), plus prompt (one warm
  question) and why (one line saying what the answer changes, e.g. "This decides which listings we keep"). A
  likes-and-deal-breakers prompt asks both ways in plain words: which they'd love and which are a no, never only
  "hard no".
  EVERY dimension needs a default: numbers around what they said; a place defaults to the obvious spot from the
  goal (e.g. the city's main station or centre); choices to what they hinted at.
  Include their budget if money is involved, and a toggle_set of deal-breakers. Never ask them to choose among
  the candidates: picking which ones to research is the agents' job.
  Two more widgets, each for at most one question: tradeoff for two things that pull against each other where the
  question is how far they lean, not which one (options: exactly the two poles, short; kind choice); flex to ask,
  last, which of their stated limits are fixed and which can bend (options: 2-5 labels of the other dimensions it
  covers, e.g. the budget and the timing; kind text), so agents know what they may stretch.
- candidates: label (what the first stage compares, singular, e.g. "area" or "model") and 4-8 seed names.
  Every seed name is one of that label: if the seeds are places, the label is the kind of place, not the
  thing the listing stage finds there.
- sources (the sites): 1 scout source (quick web search for candidates and typical prices/ranges, stage scout);
  2-3 research lenses (stage area) that judge each candidate on what matters to them, each on a REAL public site
  that works without logging in (prefer UK sites for UK goals), per_candidate true when the lens checks one
  candidate at a time; exactly 1 stage listing source on a real marketplace that finds actual items to buy;
  optionally 1 stage check source with url "{listing_url}" that opens a listing and verifies it.
  The listing source runs once per best candidate: its task searches {candidate} (one at a time).
  Every place dimension has a role: "destination" when it is somewhere they will travel to regularly (work,
  their club, a station), "search_area" when it only says where to look (search near Manchester, within 30 miles).
  For each destination, one area lens MUST measure travel time from {candidate} to it (per_candidate, e.g. on
  Google Maps, using that dimension's id in braces). A search area never gets a travel lens; use it in the
  listing task instead.
  Each task is concrete and short and uses placeholders: {candidates} (all candidates), {candidate} (one, for
  per_candidate), {areas} (the best candidates after research), {city}, and any dimension id in braces.
  The scout runs BEFORE any answers, so a scout task may use only {goal} and {city}.
- role: who the agents help, in a few words (e.g. "a family making their first big purchase").
- synthesis: how to rank (deal-breakers first, then their priority order).
- guardrails: 3-5 short irreversible actions for this domain the agents must never do (e.g. "book a test drive").
- glance: 4-6 key facts to show per pick: key, label, from (listing|area), lens (for area), kind
  (money|count|yesno|minutes|rating|text), words (for count/yesno), options (for rating/text).
- act: the one next step per pick, in this domain's own words. kind "request" when the next step is asking
  someone (a viewing, a test drive, availability, a quote): action_title like "Request a test drive: {title}",
  action_task opens the pick's page and fills the real enquiry form with {contact_name}, {contact_email},
  {contact_phone} and "{message}", and must STOP before the final send and ask for approval; calendar true only if
  it means meeting in person; message is a short polite note (may use {slots} if calendar). kind "checkout" ONLY when
  the next step is buying goods shipped to their address (set ships_to_address true); never for anything with a
  date or time slot (a stay, travel, tickets, a table, an appointment): that is "request" or "open": action_title like "Buy {title}", variant lists what must be chosen on
  the product page (e.g. label "Size" from the dimension that asks their size; ask for it as a dimension), and
  leave action_task empty (checkout is handled for them, with a Pay gate). kind "open" ONLY when the sole way to
  contact is messaging a private seller on a marketplace that needs the person's own login: nothing is sent for
  them, they open the listing. Anything with a public enquiry, contact, quote or availability form is "request".
  kind "none" when the result is information they use themselves (a route, a plan, advice) with no form to fill
  and nothing to buy: leave action_title, action_task and message empty.
Keep every URL https and real. Never ask for payment details. Here are two finished examples of the format:
"""


# ---------- helpers ----------

def _unit(v) -> str:
    """A unit as shown after a number; the model sometimes writes the words null/none for no unit."""
    u = str(v or "").strip()
    return "" if u.lower() in ("null", "none", "n/a", "na", "-", "undefined") else u


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")[:40] or "x"


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"{([a-zA-Z_][a-zA-Z0-9_]*)}", str(text or "")))


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _https(url: str) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    return u.scheme == "https" and "." in (u.netloc or "") and " " not in url


def _given_value(d: dict):
    """What the goal already said for a given dimension, as a value the rest reads like an answer."""
    v = d.get("default")
    if isinstance(v, str):
        v = v.strip()
        n = _num(v)
        if d.get("kind") == "number" and n is not None:
            v = int(n) if n.is_integer() else n
    elif isinstance(v, float) and v.is_integer():
        v = int(v)
    return None if v in (None, "") or isinstance(v, bool) else v


def _examples() -> str:
    """Format examples only: neutral, made-up journeys that are not what people will ask for on the day."""
    out = []
    for p in sorted((PACKS_DIR / "_examples").glob("*.yaml")):
        out.append(f"--- format example ({p.stem}; copy the shape, never the wording) ---\n" + p.read_text()[:7000])
    return "\n".join(out)


LIST = {"type": "array", "items": {"type": "string"}}
SCHEMA = {"type": "object", "properties": {
    "title": {"type": "string"}, "goal": {"type": "string"}, "role": {"type": "string"},
    "persona": {"type": "object", "properties": {"situation": {"type": "string"}, "opening": {"type": "string"},
                                                 "city": {"type": "string"}},
                "required": ["situation", "opening", "city"]},
    "dimensions": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "label": {"type": "string"}, "kind": {"type": "string", "enum": KINDS},
        "role": {"type": "string", "enum": ["destination", "search_area", "other"]},
        "hint": {"type": "string", "enum": sorted(WIDGETS)}, "options": LIST, "unit": {"type": "string"},
        "min": {"type": "number"}, "max": {"type": "number"}, "default": {"type": ["number", "string"]},
        "prompt": {"type": "string"}, "why": {"type": "string"}, "examples": LIST, "given": {"type": "boolean"}},
        "required": ["id", "label", "kind", "hint", "prompt", "why"]}},
    "candidates": {"type": "object", "properties": {"label": {"type": "string"}, "seed": LIST},
                   "required": ["label", "seed"]},
    "sources": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "stage": {"type": "string", "enum": STAGES}, "lens": {"type": "string"},
        "name": {"type": "string"}, "url": {"type": "string"}, "per_candidate": {"type": "boolean"},
        "task": {"type": "string"}}, "required": ["id", "stage", "lens", "name", "url", "task"]}},
    "synthesis": {"type": "string"}, "guardrails": LIST,
    "glance": {"type": "array", "items": {"type": "object", "properties": {
        "key": {"type": "string"}, "label": {"type": "string"}, "from": {"type": "string", "enum": ["listing", "area"]},
        "lens": {"type": "string"}, "kind": {"type": "string", "enum": GLANCE_KINDS}, "words": LIST, "options": LIST},
        "required": ["key", "label", "from", "kind"]}},
    "act": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["request", "checkout", "open", "none"]},
        "calendar": {"type": "boolean"}, "ships_to_address": {"type": "boolean"}, "action_title": {"type": "string"}, "action_task": {"type": "string"},
        "message": {"type": "string"},
        "variant": {"type": "array", "items": {"type": "object", "properties": {
            "label": {"type": "string"}, "dimension": {"type": "string"}}, "required": ["label", "dimension"]}}},
        "required": ["kind", "calendar", "action_title", "action_task", "message"]}},
    "required": ["title", "goal", "role", "persona", "dimensions", "candidates", "sources", "synthesis",
                 "guardrails", "glance", "act"]}


# ---------- building and checking a plan ----------

def _agent_count(sources: list[dict]) -> int:
    n = 0
    for s in sources:
        if s["stage"] == "scout":
            continue
        if s["stage"] == "area" and s.get("per_candidate"):
            n += PER_CANDIDATE_AGENTS
        elif s.get("per_candidate") or "{listing_url}" in s["url"]:
            n += LATER_FANOUT
        else:
            n += 1
    return n


def _fit_budget(sources: list[dict], max_agents: int) -> list[dict]:
    """Trim the plan until it fits: fan-outs first, then extra research lenses, then the check stage."""
    sources = [dict(s) for s in sources]
    for s in sources:                                    # checks never fan out per candidate
        if s["stage"] == "check" and s.get("per_candidate"):
            s["per_candidate"] = False
    def unfan(s):
        s["per_candidate"] = False
        s["task"] = s["task"].replace("{candidate}", "{candidates}")
    while _agent_count(sources) > max_agents:
        fan = [s for s in sources if s["stage"] == "area" and s.get("per_candidate")]
        area = [s for s in sources if s["stage"] == "area"]
        if len(fan) > 1:
            unfan(fan[-1])
        elif len(area) > 2:
            sources.remove(area[-1])
        elif any(s["stage"] == "check" for s in sources):
            sources = [s for s in sources if s["stage"] != "check"]
        elif fan:
            unfan(fan[0])
        elif len(area) > 1:
            sources.remove(area[-1])
        else:
            break
    return sources


def _defaults(dims: list, scripted: list[dict], city: str, errs: list[str]) -> dict:
    """A value for every question, used when they skip it: what the plan proposed, else a sensible neutral one.
    Also written onto the question so the widget starts there."""
    out = {}
    by = {q["dimension"]: q for q in scripted}
    for d in dims:
        q = by.get(d.id)
        v = q.get("default") if q else None
        if d.hint == "when":                                # skipped timing: no deadline, never a guessed date
            v = "no fixed date"
        elif d.hint == "flex":                              # skipped: nothing said to bend, so nothing stretches
            v = "none"
        elif d.hint in ("toggle_set", "tristate"):         # a skipped hard-no list means none, never an option
            v = "none"
        elif d.hint in ("rank", "points") and d.options:     # a skipped ranking keeps the order offered
            v = list(d.options)
        if v in (None, "", []):
            if d.kind == "place":
                v = f"{city} city centre" if city else None
                if v is None:
                    errs.append(f"dimension {d.id}: a place question needs a default (e.g. the main station or "
                                f"centre of the city in the goal)")
            elif d.kind == "number" and d.min is not None and d.max is not None:
                v = (d.min + d.max) / 2
            elif d.kind in ("rank",) and d.options:
                v = list(d.options)
            elif d.kind == "text" and d.options:          # deal-breakers left blank: none
                v = "none"
            elif d.kind == "choice":
                v = "no preference"
            elif d.kind == "bool":
                v = "no preference"
        if v not in (None, "", []):
            out[d.id] = v
            if q is not None and q.get("default") in (None, "", []) and d.kind in ("place", "number"):
                q["default"] = v
    return out


def build(raw: dict, goal: str, scout: dict | None, budget: dict) -> tuple[Pack | None, list[str]]:
    """Turn the model's draft into a Pack, or return the problems found."""
    errs: list[str] = []
    max_secs = int(min(240, 60 * float(budget.get("max_minutes", 4))))

    dims, scripted, seen, roles, given = [], [], set(), {}, {}
    for d in raw.get("dimensions") or []:
        did = _slug(d.get("id") or d.get("label"))
        if did in seen or did in RUN_PLACEHOLDERS:
            errs.append(f"dimension id {did!r} repeats or clashes with a placeholder")
            continue
        kind, hint = d.get("kind"), d.get("hint")
        if d.get("given") is True:                # already settled by the goal: a value, never a question
            v = _given_value(d)
            if kind not in KINDS:
                errs.append(f"dimension {did}: bad kind {kind}")
            elif v is None:
                errs.append(f"dimension {did} is given: set default to exactly what they said")
            else:
                lo, hi = _num(d.get("min")), _num(d.get("max"))
                dims.append(Dimension(id=did, label=str(d.get("label") or did), kind=kind,
                                      hint=hint if hint in WIDGETS else "text", unit=_unit(d.get("unit")),
                                      options=[str(o).strip() for o in d.get("options") or [] if str(o).strip()],
                                      min=lo, max=hi))
                if kind == "place":
                    roles[did] = d.get("role") if d.get("role") in ("destination", "search_area") else "search_area"
                given[did] = v
                seen.add(did)
            continue
        opts = [str(o).strip() for o in d.get("options") or [] if str(o).strip()]
        words = f"{d.get('label', '')} {d.get('prompt', '')}".lower()
        if hint == "when" or (hint in ("text", "choice") and TIMING.search(words)):
            kind, hint = "choice", "when"             # a timing question is chips (and an optional date)
            opts = opts or list(WHEN_CHOICES)
        elif hint == "text" and len(opts) >= 2:
            hint = "choice"                           # options were given: chips, never a free-text box
        if kind not in KINDS or hint not in WIDGETS:
            errs.append(f"dimension {did}: bad kind/hint {kind}/{hint}")
            continue
        if hint in ("this_or_that", "choice", "rank", "toggle_set", "tristate", "points", "swipe", "when",
                    "tradeoff") and len(opts) < 2:
            errs.append(f"dimension {did}: widget {hint} needs at least 2 options")
            continue
        if hint in ("this_or_that", "tradeoff") and len(opts) != 2:
            hint = "choice"
        if not str(d.get("why") or "").strip():
            errs.append(f"dimension {did}: say in why what its answer changes")
        if hint == "tradeoff":
            kind = "choice"
        if hint == "flex":
            kind = "text"
        inv = {"id": f"q-{did}", "widget": hint, "dimension": did,
               "prompt": str(d.get("prompt") or d.get("label")).strip(), "why": str(d.get("why") or "").strip()}
        lo, hi = _num(d.get("min")), _num(d.get("max"))
        if hint in ("slider", "dial", "range", "budget_band", "stepper", "scale"):
            if hint == "scale":
                lo, hi = 1, 5
            if lo is None or hi is None or lo >= hi:
                errs.append(f"dimension {did}: slider needs min < max")
                continue
            dflt = _num(d.get("default"))
            dflt = dflt if dflt is not None and lo <= dflt <= hi else (lo + hi) / 2
            step = max(1, round((hi - lo) / 50, -len(str(int((hi - lo) / 50))) + 1)) if hi - lo > 50 else 1
            inv.update(min=lo, max=hi, step=step, default=dflt, unit=_unit(d.get("unit")))
            for k in ("min", "max", "default"):
                inv[k] = int(inv[k]) if float(inv[k]).is_integer() else inv[k]
        elif d.get("default") not in (None, ""):
            inv["default"] = d["default"]
        if opts:
            inv["options"] = opts
        if hint == "text":                         # never a blank box: a few tap-to-fill answers
            ex = [str(x).strip() for x in d.get("examples") or [] if str(x).strip() and len(str(x).split()) <= 6]
            if len(ex) < 3:
                errs.append(f"dimension {did}: a text question needs 3-5 short example answers in 'examples'")
            inv["examples"] = ex[:5]
            if re.search(r"\b(describe|description|tell us about|in your own words)\b", inv["prompt"].lower()):
                inv["long"] = True
        if hint == "points":
            inv["total"] = 100
        if hint == "swipe":
            inv["examples"] = list(opts)
        dims.append(Dimension(id=did, label=str(d.get("label") or did), kind=kind, hint=hint, options=opts,
                              unit=_unit(d.get("unit")), min=lo, max=hi))
        if kind == "place":
            roles[did] = d.get("role") if d.get("role") in ("destination", "search_area") else "search_area"
        scripted.append(inv)
        seen.add(did)
    for hint in ("flex", "tradeoff"):
        many = [d.id for d in dims if d.hint == hint]
        if len(many) > 1:
            errs.append(f"at most one {hint} question per survey; {many} are {hint}")
    for d in [d for d in dims if d.hint == "flex"]:          # rows point at the other questions, by id
        q = next(q for q in scripted if q["dimension"] == d.id)
        opts, targets = flex_targets(dims, d.options, d.id)
        if len(targets) < 2:
            errs.append(f"dimension {d.id}: flex needs at least 2 other questions to point at (a number, timing, "
                        f"place or hard-no list), by their labels")
            continue
        d.options, q["options"], q["targets"] = opts, opts, targets
        by_id = {x.id: x for x in dims}                     # a target the goal already settled shows what they said
        q["said"] = [_fmt(given[t], by_id[t].unit) if t in given else "" for t in targets]
    free = [d.id for d in dims if d.hint == "text"]
    if len(free) > 1:
        errs.append(f"at most one free-text question per survey; {free} are text: give the others options "
                    f"(choice, toggle_set, tristate, when...)")
    if len(dims) > 10:
        errs.append(f"at most 10 dimensions (given and asked), got {len(dims)}")

    allowed = RUN_PLACEHOLDERS | seen
    sources, ids = [], set()
    for s in raw.get("sources") or []:
        sid = _slug(s.get("id") or s.get("lens"))
        stage, url, task = s.get("stage"), str(s.get("url") or "").strip(), str(s.get("task") or "").strip()
        if stage not in STAGES or sid in ids or not task:
            errs.append(f"source {sid}: bad stage, repeated id or empty task")
            continue
        if stage == "check" and url != "{listing_url}":
            url = "{listing_url}"
        if stage != "check" and not _https(url):
            errs.append(f"source {sid}: url must be a real https address, got {url!r}")
            continue
        task = re.sub(r"[£$€](\{[a-zA-Z_]+\})", r"\1", task)   # values already carry their unit
        bad = _placeholders(task) - allowed
        if bad:
            errs.append(f"source {sid}: unknown placeholders {sorted(bad)} (use only {sorted(allowed)})")
            continue
        if stage == "scout":                             # the scout runs before any answers exist
            for ph in _placeholders(task) - {"goal", "city"}:
                task = task.replace("{" + ph + "}", "")
            task = re.sub(r"\s{2,}", " ", task).strip()
            if "{goal}" not in task:
                task += " Goal: {goal}"
        per = (bool(s.get("per_candidate")) and stage == "area") or stage == "listing"
        if stage == "listing":                # one listing search per best candidate, so each gets its own results
            task = task.replace("{areas}", "{candidate}")
            if "{candidate}" not in task:
                task += " Search in: {candidate}."
        if stage == "area" and per and "{candidate}" not in task:
            task = task + " Candidate: {candidate}."
        if stage == "area" and not per and "{candidate}" in task:
            task = task.replace("{candidate}", "{candidates}")
        src = {"id": sid, "stage": stage, "lens": str(s.get("lens") or sid), "name": str(s.get("name") or url),
               "url": url, "task": task, "agent": SCOUT_AGENT if stage == "scout" else RUN_AGENT,
               "max_seconds": min(max_secs, 90) if stage == "scout" else max_secs}
        if per:
            src["per_candidate"] = True
        sources.append(src)
        ids.add(sid)
    by = {st: [s for s in sources if s["stage"] == st] for st in STAGES}
    if not 1 <= len(by["area"]) <= 4:
        errs.append(f"need 1-4 research (area) sources, got {len(by['area'])}")
    if len(by["listing"]) != 1:
        errs.append(f"need exactly 1 listing source, got {len(by['listing'])}")
    # A place they travel to (work, a club, a station...) means travel time matters: one research lens must measure it
    # from each candidate. It goes first, so a tight agent budget trims other fan-outs before this one.
    for d in [d for d in dims if d.kind == "place" and roles.get(d.id) == "destination"]:
        travel = [x for x in by["area"] if "{" + d.id + "}" in x["task"]]
        if not travel:
            errs.append(f"dimension {d.id} is a place they travel to: add a stage area source, per_candidate, that "
                        f"measures travel time from {{candidate}} to {{{d.id}}} (e.g. on https://www.google.com/maps)")
            continue
        t = travel[0]
        if not t.get("per_candidate"):
            t["per_candidate"] = True
            t["task"] = t["task"].replace("{candidates}", "{candidate}")
            if "{candidate}" not in t["task"]:
                t["task"] += " Candidate: {candidate}."
        by["area"] = [t] + [x for x in by["area"] if x is not t]
    sources = by["scout"][:2] + by["area"][:4] + by["listing"][:1] + by["check"][:1]
    sources = _fit_budget(sources, int(budget.get("max_agents", 6)))

    cands = raw.get("candidates") or {}
    pool = {str(c).lower() for c in list(cands.get("seed") or []) + list((scout or {}).get("candidates") or [])}
    for d in dims:                     # choosing among the candidates is the agent's job: no question asks it
        if d.id in given:
            continue
        if d.options and len({o.lower() for o in d.options} & pool) >= 2:
            d.from_scout, d.options = True, []
            scripted = [q for q in scripted if q["dimension"] != d.id]
    # How many questions is the plan's judgement (only those worth asking, possibly none); only a sane ceiling here.
    if len(scripted) > 8:
        errs.append(f"at most 8 questions, got {len(scripted)}: keep only those whose answer changes the result")
    seed = [str(c) for c in (scout or {}).get("candidates") or [] if str(c).strip()] or \
           [str(c) for c in cands.get("seed") or [] if str(c).strip()]
    if not seed:
        errs.append("candidates.seed is empty")

    guard = [str(g).strip().rstrip(".") for g in raw.get("guardrails") or [] if str(g).strip()]
    guard = list(dict.fromkeys(guard + GENERIC_GUARDRAILS))

    glance = []
    for g in raw.get("glance") or []:
        if g.get("kind") not in GLANCE_KINDS or g.get("from") not in ("listing", "area") or not g.get("key"):
            continue
        item = {"key": _slug(g["key"]), "label": str(g.get("label") or g["key"]), "from": g["from"], "kind": g["kind"]}
        if g["from"] == "area":
            lens = str(g.get("lens") or "")
            if lens not in {s["lens"] for s in by["area"]}:
                continue
            item["lens"] = lens
        for k in ("words", "options"):
            if g.get(k):
                item[k] = [str(x) for x in g[k]]
        glance.append(item)
    glance = glance[:6]
    for g in glance:                                  # every fact must be readable from what agents return
        if g["kind"] in ("count", "yesno") and not g.get("words"):
            g["words"] = [w for w in re.findall(r"[a-z]{3,}", g["label"].lower())][:2] or [g["key"]]
        if g["kind"] in ("rating", "text") and g["from"] == "area" and not g.get("options"):
            g["kind"] = "text"
            g["options"] = []
    for src in by["area"]:                            # research agents return their facts under the same keys
        keys = [g for g in glance if g["from"] == "area" and g.get("lens") == src["lens"]]
        if keys:
            src["task"] += (" Put these in facts, using exactly these keys: "
                            + "; ".join(f'{g["key"]} ({g["label"]})' for g in keys) + ".")
    money = next((d.unit for d in dims if d.kind == "number" and d.unit and len(d.unit) == 1
                  and not d.unit.isalpha()), "")
    for src in sources:
        if src["stage"] == "listing" and money:
            src["task"] += (f" Prefer a shop that sells in {money} and delivers locally; always give each price exactly "
                            f"as the page shows it, with its currency symbol.")
    listing_keys = [g for g in glance if g["from"] == "listing"]
    result_schema = copy.deepcopy(RESULT_SCHEMA)
    fact_keys = {g["key"]: {"type": "string"} for g in listing_keys}
    fact_keys["photo"] = {"type": "string"}
    result_schema["properties"]["findings"]["items"]["properties"]["facts"] = {"type": "object", "properties": fact_keys}
    ask = "; ".join(f'{g["key"]} ({g["label"]})' for g in listing_keys)
    for src in sources:
        if src["stage"] in ("listing", "check"):
            if ask:
                src["task"] += (f" For each result give the page link as url and put these in facts, using exactly "
                                f"these keys: {ask}. Write \"unknown\" when the page doesn't say.")
            src["task"] += PHOTO_ASK

    a = raw.get("act") or {}
    act, actions = {}, []
    listing_hosts = {urlparse(x.get("url") or "").netloc.lower().removeprefix("www.")
                     for x in sources if x.get("stage") in ("listing", "check")}
    account_only = bool(listing_hosts) and all(any(h == m or h.endswith("." + m) for m in ACCOUNT_ONLY)
                                               for h in listing_hosts)
    if a.get("kind") == "checkout" and a.get("ships_to_address") is not True:
        a = {**a, "kind": "open", "action_title": "Ask about {title}", "action_task": "", "variant": []}
        #                                               paying is only for goods posted to them; else an enquiry
    if a.get("kind") == "open" and not account_only:   # a site with a public form: still offer the enquiry
        a = {**a, "kind": "request", "action_title": a.get("action_title") or "Ask about {title}",
             "action_task": a.get("action_task") or ("Open the pick's page and fill its enquiry or contact form with "
                                                     "{contact_name}, {contact_email}, {contact_phone} and the "
                                                     "message \"{message}\". STOP before the final send and ask for "
                                                     "approval."),
             "message": a.get("message") or "Hello, I'd like to ask about availability and the price."}
    if a.get("kind") == "none" or (account_only and a.get("kind") != "checkout"):
        pass        # no act step: nothing to send or buy, or contacting needs their login; picks link out
    elif a.get("kind") == "checkout":
        variant = {}
        for v in a.get("variant") or []:
            dim_id = _slug(v.get("dimension") or "")
            if dim_id in seen and str(v.get("label") or "").strip():
                variant[str(v["label"]).strip()] = "{" + dim_id + "}"
            else:
                errs.append(f"act.variant: {v.get('dimension')!r} is not one of the dimension ids")
        actions.append({"id": "buy", "kind": "checkout", "per_pick": True,
                        "title": str(a.get("action_title") or "Buy {title}"), **({"variant": variant} if variant else {})})
    else:
        act_task = str(a.get("action_task") or "").strip()
        if not act_task:
            errs.append("act.action_task is empty")
        if not re.search(r"\bstop\b", act_task, re.I):
            act_task += " STOP before the final send, pay or checkout button and ask for approval."
        bad = _placeholders(act_task + " " + str(a.get("message") or "") + " " + str(a.get("action_title") or "")) \
            - ACT_PLACEHOLDERS - seen
        if bad:
            errs.append(f"act: unknown placeholders {sorted(bad)} (use only {sorted(ACT_PLACEHOLDERS)})")
        if a.get("calendar"):
            actions.append({"id": "calendar", "kind": "calendar", "title": "Check your calendar for free times"})
        actions.append({"id": "book", "kind": "book", "per_pick": True,
                        "title": str(a.get("action_title") or "Next step: {title}"), "agent": RUN_AGENT,
                        "max_seconds": 360, "task": act_task, "message": str(a.get("message") or "")})
    act = {"actions": actions}
    if any(x["kind"] == "calendar" for x in actions):
        act["slot_rules"] = dict(SLOT_RULES)

    persona = raw.get("persona") or {}
    city = str(persona.get("city") or "").strip()
    defaults = {**_defaults([d for d in dims if d.id not in given], scripted, city, errs), **given}
    used = set()
    for src in sources:
        used |= _placeholders(src["task"])
    for x in act.get("actions", []):
        used |= _placeholders(str(x.get("task", "")) + " " + str(x.get("message", "")) + " " +
                              json.dumps(x.get("variant") or {}))
    for d in dims:
        if d.id in used and d.id not in defaults:
            errs.append(f"dimension {d.id} is used in a task but has no default; give it one")
        if d.id in used and d.kind == "place":                   # degrade gracefully if they clear it
            for src in sources:
                if "{" + d.id + "}" in src["task"]:
                    src["task"] += f" If {d.label.lower()} is not given, use {defaults.get(d.id, 'the city centre')}."
    if errs:
        return None, errs
    title = str(raw.get("title") or "Your plan").strip()
    name = f"plan_{_slug(title)}_{hashlib.sha1(goal.encode()).hexdigest()[:6]}"
    pack = Pack(name=name, title=title, goal=str(raw.get("goal") or goal).strip(),
                persona={"name": "you", "situation": str(persona.get("situation") or goal),
                         "opening": str(persona.get("opening") or goal), "city": city, "defaults": defaults,
                         **({"given": given} if given else {})},
                dimensions=dims, scripted=scripted, sources=sources,
                task_template=TASK_TEMPLATE.replace("{role}", str(raw.get("role") or "someone").strip()),
                synthesis=str(raw.get("synthesis") or "Rank against the brief: deal-breakers first, then priorities."),
                guardrails=guard, result_schema=result_schema, act=act,
                candidates={"label": str(cands.get("label") or "option"), "seed": seed[:8]},
                glance=glance, agent=RUN_AGENT)
    return pack, []


# ---------- fallbacks ----------

def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", str(text).lower())}


def nearest_pack(goal: str) -> Pack:
    """The example pack whose wording overlaps the goal most; a minimal generic plan if none does."""
    g, best, score = _tokens(goal), None, 0
    for name in list_packs():
        try:
            p = load_pack(name)
        except Exception:
            continue
        text = " ".join([p.title, p.goal, json.dumps(p.persona), " ".join(d.label for d in p.dimensions),
                         json.dumps(p.candidates)])
        sc = len(g & _tokens(text))
        if sc > score:
            best, score = p, sc
    return best if best and score >= 1 else generic_plan(goal)


def generic_plan(goal: str) -> Pack:
    dims = [Dimension(id="budget", label="Budget", kind="number", hint="slider", unit="£", min=0, max=1000),
            Dimension(id="must_have", label="Must-haves", kind="text", hint="text"),
            Dimension(id="priorities", label="What matters most", kind="rank", hint="rank",
                      options=["Price", "Quality", "Reviews", "Speed"]),
            Dimension(id="deal_breakers", label="Deal-breakers", kind="text", hint="toggle_set",
                      options=["Poor reviews", "Long delivery", "No returns"])]
    scripted = [{"id": "q-budget", "widget": "slider", "dimension": "budget", "prompt": "What's your budget?",
                 "why": "We search a little under it.", "min": 0, "max": 1000, "step": 10, "default": 200, "unit": "£"},
                {"id": "q-must_have", "widget": "text", "dimension": "must_have", "prompt": "Anything it must have?",
                 "why": "We check every option against it.",
                 "examples": ["Good reviews", "Free returns", "Delivered this week", "Nothing special"]},
                {"id": "q-priorities", "widget": "rank", "dimension": "priorities", "prompt": "Put these in order.",
                 "why": "This breaks ties.", "options": ["Price", "Quality", "Reviews", "Speed"]},
                {"id": "q-deal_breakers", "widget": "toggle_set", "dimension": "deal_breakers",
                 "prompt": "Any you’d love, or rule out?", "why": "Loves help the ranking; hard nos are filtered out.",
                 "options": ["Poor reviews", "Long delivery", "No returns"]}]
    sources = [{"id": "scout", "stage": "scout", "lens": "First look", "name": "Web search", "url": "https://www.bing.com/",
                "agent": SCOUT_AGENT, "max_seconds": 90,
                "task": "In under a minute: the 5 options people most recommend for this goal, with typical prices. Goal: {goal}"},
               {"id": "reviews", "stage": "area", "lens": "Reviews", "name": "Web search", "url": "https://www.bing.com/",
                "agent": RUN_AGENT, "max_seconds": 200,
                "task": "For each of {candidates}, find the overall review verdict and one strength and one weakness."},
               {"id": "buy", "stage": "listing", "lens": "Where to buy", "name": "Web search", "url": "https://www.bing.com/shop",
                "agent": RUN_AGENT, "max_seconds": 200,
                "task": "Find up to 6 places to buy {areas} within the budget, with price and link."}]
    return Pack(name=f"plan_generic_{hashlib.sha1(goal.encode()).hexdigest()[:6]}", title="Your plan", goal=goal,
                persona={"name": "you", "situation": goal, "opening": goal, "city": ""}, dimensions=dims,
                scripted=scripted, sources=sources, task_template=TASK_TEMPLATE.replace("{role}", "someone"),
                synthesis="Rank against the brief: deal-breakers first, then priorities.",
                guardrails=list(GENERIC_GUARDRAILS), result_schema=copy.deepcopy(RESULT_SCHEMA),
                act={"actions": [{"id": "book", "kind": "book", "per_pick": True, "title": "Next step: {title}",
                                  "agent": RUN_AGENT, "max_seconds": 360,
                                  "task": "Open {url} and prepare the next step for {contact_name}. STOP before any "
                                          "final send, pay or checkout button and ask for approval.",
                                  "message": "Hello, I'm interested in this. Thanks, {contact_name}"}]},
                candidates={"label": "option", "seed": []}, glance=[], agent=RUN_AGENT)


# ---------- the seam ----------

def _recipe_line(r: dict) -> str:
    """One past journey, as the planner should read it: fields to reuse, sites that answered, sites that failed."""
    fields = ", ".join(f"{f.get('label') or f.get('id')} ({f.get('widget', '')})" for f in r.get("fields") or [])[:800]
    lens = r.get("lenses") or []
    ok = [f"{l.get('lens')} on {l.get('url') or l.get('site')}" for l in lens if l.get("answered") is True]
    bad = [f"{l.get('lens')} on {l.get('url') or l.get('site')}" for l in lens if l.get("answered") is False]
    return (f"A past journey like this, {r.get('title', 'untitled')}, used these fields: {fields}. "
            + (f"Sites whose agents answered (keep): {'; '.join(ok)}. " if ok else "")
            + (f"Sites that failed (drop): {'; '.join(bad)}. " if bad else "")
            + (f"Key facts that filled: {', '.join(map(str, r.get('glance_filled') or []))}. " if r.get("glance_filled") else "")
            + "Reuse the fields that fit.\n")


async def plan_journey(goal: str, scout: dict | None = None, budget: dict | None = None,
                       memory: list[str] | None = None, recipes: list[dict] | None = None) -> Pack:
    budget = {**DEFAULT_BUDGET, **(budget or {})}
    memory = [str(m).strip() for m in memory or [] if str(m).strip()]
    user = (f"Their goal, in their words: {goal}\n"
            + ("What we know about this person from before (use it: questions it answers become quick "
               "confirmations, and it can shape the lenses): " + " ".join(memory) + "\n" if memory else "")
            + "".join(_recipe_line(r) for r in (recipes or [])[:2] if isinstance(r, dict))
            + (f"A quick first look found: {json.dumps(scout, ensure_ascii=False)[:3000]}\n" if scout else "")
            + f"Budget: at most {budget['max_agents']} agents, {budget['max_minutes']} minutes.")
    system = SYSTEM + _examples()
    loop = asyncio.get_running_loop()
    end = loop.time() + PLAN_TOTAL
    for attempt in range(2):
        left = min(PLAN_TIMEOUT, end - loop.time())
        if left < MIN_TRY:            # too little time for a fix: our own fallback, not the session's
            break
        try:
            raw = await asyncio.wait_for(call_model(system, user, SCHEMA, model=PLAN_MODEL, timeout=left), left)
        except Exception:
            break
        pack, errs = build(raw, goal, scout, budget)
        if pack:
            pack.planned = True
            return pack
        user += "\n\nYour last plan had these problems; fix every one:\n- " + "\n- ".join(errs[:15])
    # Planning failed twice: never pass another journey off as this one. Offline (fakes) the nearest example
    # keeps demo walks working; for real, a minimal generic plan, marked as not planned.
    fb = nearest_pack(goal) if os.environ.get("GIST_FAKE") == "1" else generic_plan(goal)
    fb = copy.copy(fb)
    fb.planned = False
    if scout and scout.get("candidates"):
        fb.candidates = {**(fb.candidates or {}), "seed": [str(c) for c in scout["candidates"]][:8]}
    return fb
