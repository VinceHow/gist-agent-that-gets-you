"""Append-only event log per run (runs/<id>.jsonl), plus in-process fan-out for SSE. Everything is scrubbed."""
from __future__ import annotations
import asyncio, json, os, re, time, uuid
from pathlib import Path

RUNS = Path(os.environ.get("GIST_RUNS_DIR", Path(__file__).resolve().parents[2] / "runs"))
_subs: dict[str, list[asyncio.Queue]] = {}


PRIVATE_SOURCES: set[str] = set()   # agents that handle the person's own details (the act stage registers them)


def scrub(s: str, name_parts: bool = False) -> str:
    """Hide keys and personal details. The full name, email and phone are hidden everywhere; with name_parts, each
    part of the name on its own too (for events that carry form fields)."""
    for name in ("GIST_CARD_NUMBER", "GIST_CARD_CVC", "GIST_CARD_EXPIRY", "GIST_CARD_NAME"):   # the card, first
        v = (os.environ.get(name) or "").strip()
        if len(v) >= 3:   # a short value (the security code) only as a whole number, never inside a longer one
            s = re.sub(r"(?<!\d)" + re.escape(v) + r"(?!\d)", "[card]", s) if v.isdigit() else s.replace(v, "[card]")
            if name == "GIST_CARD_NUMBER":
                digits = re.sub(r"\D", "", v)
                if len(digits) >= 12:
                    s = re.sub(r"[ -]?".join(digits), "[card]", s)
    for name in ("HAI_API_KEY", "ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "GIST_ICAL_URL", "COGNEE_API_KEY",
                 "GIST_INCIDENT_TOKEN", "GIST_INCIDENT_SOURCE_ID", "GIST_PAYMENT_VAULT",
                 "COGNEE_BASE_URL"):
        v = os.environ.get(name)
        if v and len(v) > 6:
            s = s.replace(v, "[redacted]")
    for name in ("GIST_CONTACT_NAME", "GIST_CONTACT_EMAIL", "GIST_CONTACT_PHONE", "GIST_GOOGLE_EMAIL",
                 "GIST_DELIVERY_NAME", "GIST_DELIVERY_ADDRESS", "GIST_DELIVERY_POSTCODE"):  # personal details
        v = (os.environ.get(name) or "").strip()
        if len(v) > 3:
            s = s.replace(v, "[you]")
    return _scrub_card(_scrub_parts(s, name_parts), name_parts)


_DIGIT_RUN = re.compile(r"(?<![\w=/&?.#-])\d(?:[ -]?\d){11,18}(?![\w])")
_CVC = re.compile(r"((?:cvc|cvv|cv2|security code|card code)\W{0,6})\d{3,4}\b", re.I)
_EXPIRY = re.compile(r"(?<![\d/])(0[1-9]|1[0-2]) ?/ ?(\d{2}|20\d{2})(?![\d/])")


def _luhn(digits: str) -> bool:
    total, odd = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if odd:
            d = d * 2 - 9 if d > 4 else d * 2
        total, odd = total + d, not odd
    return total % 10 == 0


def _scrub_card(s: str, private: bool) -> str:
    """Card details never land anywhere: card numbers (12-19 digits, any spacing, passing the card checksum) and
    security codes everywhere; expiry dates (MM/YY) too in act-stage events."""
    def card(m):
        digits = re.sub(r"\D", "", m.group(0))
        return "[card]" if _luhn(digits) else m.group(0)
    s = _DIGIT_RUN.sub(card, s)
    s = _CVC.sub(lambda m: m.group(1) + "[card]", s)
    if private:
        s = _EXPIRY.sub("[card]", s)
    return s


def _scrub_parts(s: str, name_parts: bool) -> str:
    """Forms split details up: each part of the name (3+ letters, any case, whole words) in act-stage events, and
    the phone number in any spacing everywhere."""
    name = " ".join(os.environ.get(k) or "" for k in ("GIST_CONTACT_NAME", "GIST_DELIVERY_NAME", "GIST_CARD_NAME"))
    parts = sorted({w for w in re.findall(r"[^\W\d_][\w'-]*", name) if len(w) >= 3}, key=len, reverse=True)
    for part in parts if name_parts else []:
        s = re.sub(r"(?<![\w])" + re.escape(part) + r"(?![\w])", "[you]", s, flags=re.I)
    digits = re.sub(r"\D", "", os.environ.get("GIST_CONTACT_PHONE") or "")
    if len(digits) >= 7:
        tail = digits[2:] if digits.startswith("44") and len(digits) > 10 else digits
        tail = tail.lstrip("0") or tail   # the national number, without +44 or the leading 0
        sep = r"[\s().-]*"
        pat = r"(?:\+\d{1,3}" + sep + r")?(?:\(?0\)?" + sep + r")?" + sep.join(re.escape(d) for d in tail)
        s = re.sub(pat, "[you]", s)
    pc = re.sub(r"\s", "", os.environ.get("GIST_DELIVERY_POSTCODE") or "")
    if len(pc) >= 5:   # the postcode in any spacing or case
        s = re.sub(r"\s*".join(re.escape(c) for c in pc), "[you]", s, flags=re.I)
    return s


def scrub_obj(o, name_parts: bool = False):
    """scrub() every string inside a dict/list (keys included), leaving numbers alone, so the result stays valid
    JSON whatever the secrets look like."""
    if isinstance(o, str):
        return scrub(o, name_parts)
    if isinstance(o, dict):
        return {scrub(str(k), name_parts): scrub_obj(v, name_parts) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [scrub_obj(v, name_parts) for v in o]
    if isinstance(o, (int, float, bool)) or o is None:
        return o
    return scrub(str(o), name_parts)


def new_run() -> str:
    return time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:6]


LISTENERS: list = []   # callables(event) told about every logged (already scrubbed) event


def log_event(run: str, type: str, data: dict | None = None) -> dict:
    RUNS.mkdir(parents=True, exist_ok=True)
    ev = {"t": round(time.time(), 3), "run": run, "type": type, "data": data or {}}
    d = ev["data"] if isinstance(ev["data"], dict) else {}
    private = (type.startswith(("act.", "calendar.")) or d.get("source") in PRIVATE_SOURCES
               or "fields" in d or "details" in d)
    ev = scrub_obj(ev, name_parts=private)   # strings only: numbers and the JSON itself are never rewritten
    line = json.dumps(ev, default=str)
    with open(RUNS / f"{run}.jsonl", "a") as f:
        f.write(line + "\n")
    ev = json.loads(line)
    for q in _subs.get(run, []):
        q.put_nowait(ev)
    for listen in LISTENERS:   # e.g. alerts; a listener never breaks a run
        try:
            listen(ev)
        except Exception:
            pass
    return ev


def read_events(run: str) -> list[dict]:
    p = RUNS / f"{run}.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass  # a line still being written by another task; it arrives on the live stream
    return out


def subscribe(run: str) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue()
    _subs.setdefault(run, []).append(q)
    return q


def unsubscribe(run: str, q: asyncio.Queue) -> None:
    if q in _subs.get(run, []):
        _subs[run].remove(q)
