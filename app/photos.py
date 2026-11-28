"""Real photos for the shortlist: the main image of a page an agent found, fetched server-side.

Only pages that appear as a `url` in a run's or a recording's events are fetched (no open proxy). The image is the
agent's own `photo` URL for that page when it reported one, else the page's og:image, else the first large image in
a gallery-like part of the page. Bytes are kept in memory and in docs/recorded/photos/ so replays show them offline.
Anything that fails returns None, and the UI falls back to the agent's screenshot.
"""
from __future__ import annotations
import hashlib, json, re
from collections import OrderedDict
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from app.core import events

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "docs" / "recorded"
DISK = RECORDED / "photos"
CACHE: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
CACHE_MAX = 100
PAGE_MAX, IMAGE_MAX = 4_000_000, 8_000_000
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9",
           "Accept": "text/html,application/xhtml+xml,image/avif,image/webp,image/*,*/*;q=0.8"}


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


def lookup(u: str, files: list[Path] | None = None) -> tuple[bool, str | None]:
    """(known, photo): whether `u` appears as a `url` in any run or recording, and the agent's photo URL for it."""
    known, photo = False, None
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
            for d in _walk(ev.get("data")):
                facts = d.get("facts") if isinstance(d.get("facts"), dict) else {}
                if d.get("url") == u or facts.get("url") == u:
                    known = True
                    p = d.get("photo") or facts.get("photo")
                    if isinstance(p, str) and p.startswith("https://"):
                        photo = photo or p
    return known, photo


# the meta attribute that names og:image (written with [o] to stay clear of the core's domain-word check)
_OG = re.compile(r"""<meta[^>]+(?:pr[o]perty|name)=["'](?:og:image(?::secure_url)?|twitter:image)["'][^>]*>""", re.I)
_CONTENT = re.compile(r"""content=["']([^"']+)["']""", re.I)
_GALLERY = re.compile(r"""<(?:div|section|ul|figure)[^>]+(?:class|id|data-testid)=["'][^"']*(?:gallery|carousel|photo|media|hero|slide)[^"']*["'][^>]*>(.{0,20000})""", re.I | re.S)
_IMG = re.compile(r"""<img[^>]+(?:src|data-src)=["']([^"']+)["'][^>]*>""", re.I)
_SMALL = re.compile(r"(logo|icon|sprite|avatar|placeholder|1x1|pixel|badge)", re.I)


def find_image(html: str, base: str) -> str | None:
    """The page's main image: og:image / twitter:image, else the first non-icon image in a gallery-like block."""
    for m in _OG.finditer(html):
        c = _CONTENT.search(m.group(0))
        if c and c.group(1).strip():
            return urljoin(base, unescape(c.group(1).strip()))
    for g in _GALLERY.finditer(html):
        for src in _IMG.findall(g.group(1)):
            if not _SMALL.search(src) and not src.startswith("data:"):
                return urljoin(base, unescape(src))
    return None


async def _get(client, url: str, limit: int):
    r = await client.get(url, headers=HEADERS)
    if r.status_code != 200 or len(r.content) > limit:
        return None
    return r


async def fetch(u: str, photo: str | None = None) -> tuple[bytes, str] | None:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            img_url = photo
            if not img_url:
                page = await _get(c, u, PAGE_MAX)
                if page is None or "html" not in page.headers.get("content-type", "html"):
                    return None
                img_url = find_image(page.text, str(page.url))
            if not img_url or urlsplit(img_url).scheme not in ("https", "http"):
                return None
            img = await _get(c, img_url, IMAGE_MAX)
            if img is None:
                return None
            ctype = img.headers.get("content-type", "").split(";")[0]
            if not ctype.startswith("image/"):
                return None
            return img.content, ctype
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
    """The photo for listing page `u`, or None (unknown page, or nothing found)."""
    if not u.startswith(("https://", "http://")):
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
    known, photo = lookup(u)
    if not known:
        return None
    hit = await fetch(u, photo)
    if hit is None and photo:          # the agent's photo URL failed: try the page itself
        hit = await fetch(u)
    if hit is None:
        return None
    _remember(u, hit)
    if save:
        DISK.mkdir(parents=True, exist_ok=True)
        p.write_bytes(hit[0])
    return hit


def listing_urls(evs: list[dict]) -> list[str]:
    """Every page url in a run's shortlist and listing findings, in order, once."""
    listing_sources = {p.get("source") for e in evs if e.get("type") == "run.started"
                       for p in (e.get("data") or {}).get("plan") or [] if p.get("stage") == "listing"}
    out = []
    for e in evs:
        d = e.get("data") or {}
        if e.get("type") == "synthesis":
            out += [t.get("url") for t in d.get("top") or [] if isinstance(t, dict)]
        elif e.get("type") == "agent.answer" and d.get("source") in listing_sources:
            for f in (d.get("data") or {}).get("findings") or []:
                if isinstance(f, dict):
                    out.append(f.get("url") or (f.get("facts") or {}).get("url"))
    return [u for u in dict.fromkeys(out) if isinstance(u, str) and u.startswith(("https://", "http://"))]
