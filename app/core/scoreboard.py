"""The scoreboard: what this run did for the user, next to the baseline (the same brief handed to one agent).

Computed from a run's real events and the intent; the baseline numbers are data read from a file. Emits nothing.
"""
from __future__ import annotations
import json
from pathlib import Path
from urllib.parse import urlparse

from app.core.engine import derive
from app.core.intent import Intent
from app.core.packs import load_pack
from app.core.propose import _breaker_words, _limits, _rule_check

ROOT = Path(__file__).resolve().parents[2]


def _baseline(path) -> dict:
    p = Path(path)
    p = p if p.is_absolute() else ROOT / p
    f = p if p.suffix == ".json" else p.parent / "numbers.json"
    try:
        return json.loads(f.read_text())
    except Exception:
        return {}


def scoreboard(events: list, intent: Intent, baseline_path: str = "docs/baseline/README.md", pack=None) -> dict:
    pack = pack or load_pack(intent.pack)
    derive(pack, intent)
    evs = [e for e in events or [] if isinstance(e, dict)]
    of = lambda t: [e for e in evs if e.get("type") == t]          # noqa: E731
    data = lambda e: e.get("data") or {}                             # noqa: E731

    answered = {a.dimension for a in intent.answers} | {k for k in intent.values if not k.startswith("_")}
    asks = len(of("agent.ask"))

    plan = {}
    for e in of("run.started"):
        for p in data(e).get("plan") or []:
            plan[p.get("source")] = p
    started = [data(e).get("source") for e in of("agent.started")]
    srcs = set(started) or set(plan)
    hosts = set()
    for s in srcs:
        u = (plan.get(s) or {}).get("url", "")
        h = urlparse(u).netloc if "://" in str(u) else ""
        hosts.add(h or s)

    done = of("run.done")
    stats = data(done[-1]).get("stats", {}) if done else {}
    ts = [e["t"] for e in evs if isinstance(e.get("t"), (int, float))]
    seconds = stats.get("seconds") or ((max(ts) - min(ts)) if len(ts) > 1 else 0)

    synth = of("synthesis")
    top = (data(synth[-1]).get("top") or []) if synth else []
    limits, words = _limits(pack, intent), _breaker_words(pack, intent)
    over = sum(1 for c in top if isinstance(c, dict) and _rule_check(c, limits, words))

    constraints = len(intent.priorities) + len(intent.deal_breakers) + len(intent.trade_offs)
    gist = {"questions_asked": len(answered) + asks,
            "constraints_given": constraints,
            "constraints_followed": constraints if over == 0 else max(0, constraints - over),
            "sites": len(hosts), "agents": len(started) or len(plan),
            "steps": len(of("agent.step")) or int(stats.get("steps") or 0),
            "minutes": round(float(seconds) / 60, 1),
            "over_limit_picks": over, "picks": len(top)}
    return {"gist": gist, "baseline": _baseline(baseline_path)}
