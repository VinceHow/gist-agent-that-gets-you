"""The agent never does anything irreversible. Core rules here; packs add their domain words."""
from __future__ import annotations
import re

CORE_RULES = [
    "Never pay, buy, reserve, sign, or agree to any terms.",
    "Never submit a form that contains personal details (name, email, phone, address, finances).",
    "Never create accounts or log in.",
    "You may fill a form to show what you would send, but stop before submitting and report the draft instead.",
]
CORE_STOP_WORDS = ["pay now", "checkout", "place order", "confirm payment", "submit enquiry", "send enquiry",
                   "create account", "sign in", "agree and continue", "reserve now"]


def rules_for(pack) -> list[str]:
    return CORE_RULES + [f"Never: {g}." for g in pack.guardrails]


def is_irreversible(action_text: str, pack=None) -> bool:
    """True when an agent step looks like it commits the user. Used to stop the run and ask."""
    t = action_text.lower()
    words = CORE_STOP_WORDS + [g.lower() for g in (pack.guardrails if pack else [])]
    return any(re.search(r"\b" + re.escape(w) + r"\b", t) for w in words)
