"""Cancel every sent request in runs/bookings.jsonl that isn't cancelled yet, through the same page's contact form.

Dry run by default (lists what it would cancel). Add --go to send the cancellations for real.
  python3 scripts/cancel_bookings.py          # list
  python3 scripts/cancel_bookings.py --go     # cancel them, one agent each, and mark them cancelled
Contact details come from .env.local like the rest of the app.
"""
from __future__ import annotations
import argparse, asyncio, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.server import load_env_file  # noqa: E402

load_env_file(ROOT / ".env.local")

from app.core import act, events, holo  # noqa: E402
from app.core.packs import load_pack  # noqa: E402


def pending() -> list[dict]:
    return [b for b in act.bookings() if b.get("sent_at") and not b.get("cancelled")]


async def cancel_one(b: dict) -> bool:
    pack = load_pack(b.get("pack") or "house")
    spec = (pack.act or {}).get("cancel") or {}
    who = act.contact()
    task = act._fill(spec.get("task", ""), {**b, **who, "title": b.get("listing", "")})
    if act.os.environ.get("GIST_FAKE") == "1":
        ok, note = True, "fake cancellation"
    else:
        run = await holo.start(f"cancel-{b['id']}", spec.get("agent", "h/web-surfer-flash"), task,
                               act.RESULT_SCHEMA, max_seconds=360, start_url=b.get("url"), pack=None)
        run.allow_irreversible = True      # the person asked for these cancellations to be sent
        ok, note = False, ""
        async for ev in run.events():
            if ev["kind"] == "step":
                print("   ", events.scrub(ev.get("text", ""), name_parts=True))
            elif ev["kind"] == "ask":
                await run.reply("Yes, send the cancellation note.")
            elif ev["kind"] == "answer":
                d = ev.get("data") or {}
                ok, note = bool(d.get("sent", True)), str(d.get("confirmation") or "")[:200]
            elif ev["kind"] == "error":
                note = ev.get("error", "")
    if ok:
        act.record({"run": b["run"], "id": b["id"], "cancelled": True,
                    "cancelled_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "cancel_note": note})
    print(("  cancelled: " if ok else "  NOT cancelled: ") + b.get("listing", b["id"]), "-", events.scrub(note, name_parts=True))
    return ok


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--go", action="store_true", help="send the cancellations for real")
    args = ap.parse_args()
    todo = pending()
    if not todo:
        print("Nothing to cancel.")
        return 0
    print(f"{len(todo)} request(s) not cancelled yet:")
    for b in todo:
        print(f"  - {b.get('listing', '?')}  sent {b.get('sent_at')}  {b.get('url', '')}")
    if not args.go:
        print("Dry run. Add --go to send the cancellations.")
        return 0
    results = [await cancel_one(b) for b in todo]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
