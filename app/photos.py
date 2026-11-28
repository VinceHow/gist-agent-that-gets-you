"""Real photos for the shortlist: only image URLs an agent itself reported as a `photo`.

Nothing is scraped: /api/photo serves an image only if that exact URL appears as `photo` on a finding in a run's or a
recording's events (the allowlist), and only if it really is an image. Bytes are kept in memory and in
docs/recorded/photos/ so replays show them offline. Anything else returns None, and the UI keeps the agent's own
screenshot of the page.
"""
from __future__ import annotations
import hashlib, json
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

from app.core import events

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "docs" / "recorded"
DISK = RECORDED / "photos"
CACHE: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
CACHE_MAX = 100
IMAGE_MAX = 8_000_000
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9",
           "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}


def disk_path(u: str) -> Path:
    return DISK / f"{hashlib.sha256(u.encode()).hexdigest()}.img"


def _event_files() -> list[Path]:
    files = []
    for folder in (events.RUNS, RECORDED):
        if Path(folder).is_dir():
            files += sorted(Path(folder).glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:50]
    return files


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _photo_of(d: dict):
    facts = d.get("facts") if isinstance(d.get("facts"), dict) else {}
    p = d.get("photo") or facts.get("photo")
    return p if isinstance(p, str) else None


def reported(u: str, files: list[Path] | None = None) -> bool:
    """True when an agent reported exactly `u` as a photo in some run or recording."""
    needle = json.dumps(u)[1:-1]
    for f in files if files is not None else _event_files():
        try:
            text = f.read_text()
        except OSError:
            continue
        if needle not in text:
            continue
        for line in text.splitlines():
            if needle not in line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if any(_photo_of(d) == u for d in _walk(ev.get("data"))):
                return True
    return False


async def fetch(u: str, timeout: float = 15) -> tuple[bytes, str] | None:
    """The image itself; None unless it answers 200 with an image type and a sane size."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as c:
            r = await c.get(u, headers=HEADERS)
        ctype = r.headers.get("content-type", "").split(";")[0]
        if r.status_code != 200 or len(r.content) > IMAGE_MAX or not ctype.startswith("image/"):
            return None
        return r.content, ctype
    except Exception:
        return None


def _sniff(b: bytes) -> str:
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _remember(u: str, hit: tuple[bytes, str]) -> None:
    CACHE[u] = hit
    CACHE.move_to_end(u)
    while len(CACHE) > CACHE_MAX:
        CACHE.popitem(last=False)


async def get(u: str, save: bool = True) -> tuple[bytes, str] | None:
    """The photo at `u` if an agent reported it, else None."""
    if urlsplit(u).scheme not in ("https", "http"):
        return None
    if u in CACHE:
        CACHE.move_to_end(u)
        return CACHE[u]
    p = disk_path(u)
    if p.is_file():
        b = p.read_bytes()
        hit = (b, _sniff(b))
        _remember(u, hit)
        return hit
    if not reported(u):
        return None
    hit = await fetch(u)
    if hit is None:
        return None
    _remember(u, hit)
    if save:
        DISK.mkdir(parents=True, exist_ok=True)
        p.write_bytes(hit[0])
    return hit


async def verify(u: str, timeout: float = 5) -> bool:
    """Does this reported photo really load as an image? Checked once, on the server, before any card uses it.
    A hit is kept, so /api/photo serves it at once; a miss (404, a page, too slow) is never shown."""
    if not isinstance(u, str) or urlsplit(u).scheme not in ("https", "http"):
        return False
    if u in CACHE or disk_path(u).is_file():
        return True
    hit = await fetch(u, timeout=timeout)
    if hit is None:
        return False
    _remember(u, hit)
    return True
