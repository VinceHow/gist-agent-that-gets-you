"""Rebuild a recorded run's synthesis and run.done from its agents' answers, with no agents run.

    python scripts/resynth.py docs/recorded/<run>.jsonl [--intent intent.json] [--out new.jsonl]

The intent comes from the recording's run.started (or --intent). Writes the recording back (or to --out) with
the new synthesis and run.done in place of the old ones, at the same timestamps.
"""
import argparse, asyncio, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core import executor
from app.core.events import scrub
from app.core.intent import Intent
from app.core.packs import load_pack


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("recording")
    ap.add_argument("--intent")
    ap.add_argument("--out")
    a = ap.parse_args()
    path = Path(a.recording)
    evs = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    started = next(e for e in evs if e["type"] == "run.started")["data"]
    raw = json.loads(Path(a.intent).read_text()) if a.intent else started.get("intent")
    if not raw:
        sys.exit("no intent in the recording; pass --intent")
    intent = Intent(**raw)
    pack = load_pack(intent.pack)
    synth, done = asyncio.run(executor.resynthesise(pack, intent, evs))
    out = []
    for e in evs:
        if e["type"] == "synthesis":
            e = {**e, "data": synth}
        elif e["type"] == "run.done":
            e = {**e, "data": done}
        out.append(scrub(json.dumps(e, default=str)))
    Path(a.out or path).write_text("\n".join(out) + "\n")
    print(f"synthesis: {len(synth.get('top', []))} picks; written to {a.out or path}")


if __name__ == "__main__":
    main()
