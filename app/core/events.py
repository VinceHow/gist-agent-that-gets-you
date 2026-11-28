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
    for name in ("HAI_API_KEY", "ANTHROPIC_API_KEY", "GIST_ICAL_URL"):
        v = os.environ.get(name)
        if v and len(v) > 6:
            s = s.replace(v, "[redacted]")
    for name in ("GIST_CONTACT_NAME", "GIST_CONTACT_EMAIL", "GIST_CONTACT_PHONE", "GIST_GOOGLE_EMAIL"):  # personal details
        v = (os.environ.get(name) or "").strip()
        if len(v) > 3:
            s = s.replace(v, "[you]")
    return _scrub_parts(s, name_parts)


def _scrub_parts(s: str, name_parts: bool) -> str:
    """Forms split details up: each part of the name (3+ letters, any case, whole words) in act-stage events, and
    the phone number in any spacing everywhere."""
    name = os.environ.get("GIST_CONTACT_NAME") or ""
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
    return s


def new_run() -> str:
    return time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:6]


def log_event(run: str, type: str, data: dict | None = None) -> dict:
    RUNS.mkdir(parents=True, exist_ok=True)
    ev = {"t": round(time.time(), 3), "run": run, "type": type, "data": data or {}}
    d = ev["data"] if isinstance(ev["data"], dict) else {}
    private = (type.startswith(("act.", "calendar.")) or d.get("source") in PRIVATE_SOURCES
               or "fields" in d or "details" in d)
    line = scrub(json.dumps(ev, default=str), name_parts=private)
    with open(RUNS / f"{run}.jsonl", "a") as f:
        f.write(line + "\n")
    ev = json.loads(line)
    for q in _subs.get(run, []):
        q.put_nowait(ev)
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
