"""Save the real photo of every listing in a recording, so a replay shows real photos with no network.

Run it on the laptop (some sites block cloud servers):
  python scripts/cache_photos.py                       # the newest recording in docs/recorded/
  python scripts/cache_photos.py docs/recorded/<id>.jsonl
Photos land in docs/recorded/photos/. Listings it can't get a photo for show the agent's screenshot instead.
"""
from __future__ import annotations
import asyncio, json, sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"Needs Python 3.10 or newer (you have {sys.version.split()[0]}). Use the venv: .venv/bin/python {sys.argv[0]}")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import photos  # noqa: E402


async def main() -> int:
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        recs = sorted(photos.RECORDED.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        if not recs:
            print("No recording in docs/recorded/.")
            return 1
        path = recs[-1]
    evs = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    urls = photos.listing_urls(evs)
    print(f"{path.name}: {len(urls)} listing page(s)")
    got = 0
    for u in urls:
        known, photo = photos.lookup(u, [path])
        hit = photos.CACHE.get(u) or (photos.disk_path(u).is_file() and (photos.disk_path(u).read_bytes(), ""))
        if not hit:
            hit = await photos.fetch(u, photo) or (await photos.fetch(u) if photo else None)
            if hit:
                photos.DISK.mkdir(parents=True, exist_ok=True)
                photos.disk_path(u).write_bytes(hit[0])
        got += bool(hit)
        print(("  ok   " if hit else "  none ") + u)
    print(f"{got}/{len(urls)} photos saved in docs/recorded/photos/")
    return 0 if got or not urls else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
