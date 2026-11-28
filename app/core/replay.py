"""Re-emit a recorded run's events under a new run id, with the original timing (divided by speed)."""
from __future__ import annotations
import asyncio, json
from pathlib import Path

from app.core.events import RUNS, log_event

RECORDED = Path(__file__).resolve().parents[2] / "docs" / "recorded"
MAX_GAP = 8.0   # never sit silent on stage longer than this, whatever the recording did


def _load(recorded_run_id: str) -> list[dict]:
    for base in (RECORDED, RUNS):
        p = base / f"{recorded_run_id}.jsonl"
        if p.exists():
            return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    raise FileNotFoundError(recorded_run_id)


async def replay(run_id: str, recorded_run_id: str, speed: float = 1.0) -> None:
    evs = _load(recorded_run_id)
    prev = None
    for ev in evs:
        t = ev.get("t")
        if prev is not None and t is not None:
            await asyncio.sleep(min(max(0.0, (t - prev) / max(speed, 0.01)), MAX_GAP))
        prev = t if t is not None else prev
        data = dict(ev.get("data") or {})
        if ev.get("type") == "run.started":
            data["recorded"] = True
        log_event(run_id, ev["type"], data)
