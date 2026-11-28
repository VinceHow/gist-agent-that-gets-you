"""Check-ins: between stages, test what the agents found against the brief and ask one sharp question if they clash.

Domain-free: the pack and the intent carry every domain word. Any model failure or timeout means no check-in.
"""
from __future__ import annotations
import asyncio, json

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
relax the other, or keep looking. Otherwise set conflict to false."""

SCHEMA = {"type": "object", "properties": {
    "conflict": {"type": "boolean"},
    "question": {"type": "string"},
    "options": {"type": "array", "items": {"type": "string"}}},
    "required": ["conflict", "question", "options"]}


async def find_conflict(pack, intent: Intent, findings) -> dict | None:
    """findings: whatever the agents returned so far (list or dict of JSON). Returns {question, options} or None."""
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
    return {"question": q, "options": opts}
