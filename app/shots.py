"""Agent screenshots: fetched server-side (the key never reaches the browser), cached in memory and, when a
run is being recorded (GIST_RECORD_SHOTS=1), on disk under docs/recorded/shots/ so replays work offline.
If a screenshot can't be had, a neutral placeholder is served instead of an error."""
from __future__ import annotations
import hashlib, json, os, re, struct, zlib
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

HOSTS = {"agp.eu.hcompany.ai", "agp.hcompany.ai"}
DISK = Path(__file__).resolve().parents[1] / "docs" / "recorded" / "shots"
CACHE: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
CACHE_MAX = 300
MAX_BYTES = 10_000_000
URL_RE = re.compile(r"https://agp(?:\.eu)?\.hcompany\.ai/[^\s\"'<>]+")


def allowed(u: str) -> bool:
    try:
        p = urlsplit(u)
        port = p.port
    except ValueError:
        return False
    return (p.scheme == "https" and p.hostname in HOSTS and port is None and not p.username
            and not p.password and u.startswith(f"https://{p.hostname}/") and ".." not in p.path)


def _png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


PLACEHOLDER = _png(160, 100, (226, 228, 232))


def disk_path(u: str) -> Path:
    return DISK / f"{hashlib.sha256(u.encode()).hexdigest()}.png"


def image_type(b: bytes) -> str | None:
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def is_image(b: bytes) -> bool:
    return image_type(b) is not None


def privacy() -> bool:
    """On unless GIST_PRIVACY=0: act-stage screenshots (forms with the person's details) are blurred on the server."""
    return os.environ.get("GIST_PRIVACY", "1") != "0"


def blur(b: bytes, width: int = 480, radius: float = 6.0) -> bytes:
    """A small, blurred copy: enough to see a form was filled, too blurred to read what's in it."""
    import io
    from PIL import Image, ImageFilter
    im = Image.open(io.BytesIO(b)).convert("RGB")
    if im.width > width:
        im = im.resize((width, max(1, round(im.height * width / im.width))))
    im = im.filter(ImageFilter.GaussianBlur(radius))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=60)
    return out.getvalue()


_TRAJ = re.compile(r"/trajectories/([^/?#]+)")


def trajectory(u: str) -> str | None:
    m = _TRAJ.search(u or "")
    return m.group(1) if m else None


def recording() -> bool:
    return os.environ.get("GIST_RECORD_SHOTS") == "1"


async def _fetch(u: str) -> tuple[bytes, str] | None:
    try:
        import httpx
        headers = {}
        key = os.environ.get("HAI_API_KEY")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        # httpx drops Authorization if a redirect leaves the host
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get(u, headers=headers)
        if r.status_code != 200 or len(r.content) > MAX_BYTES:
            return None
        ctype = r.headers.get("content-type", "image/png").split(";")[0]
        return r.content, ctype if ctype.startswith("image/") else "image/png"
    except Exception:
        return None


def _remember(u: str, hit: tuple[bytes, str]) -> None:
    CACHE[u] = hit
    CACHE.move_to_end(u)
    while len(CACHE) > CACHE_MAX:
        CACHE.popitem(last=False)


async def get(u: str) -> tuple[bytes, str, bool]:
    """(bytes, content type, real). real=False means the placeholder."""
    if u in CACHE:
        CACHE.move_to_end(u)
        b, t = CACHE[u]
        return b, t, True
    p = disk_path(u)
    if p.is_file():
        hit = (p.read_bytes(), "image/png")
        _remember(u, hit)
        return *hit, True
    hit = await _fetch(u)
    if not hit:
        return PLACEHOLDER, "image/png", False
    _remember(u, hit)
    if recording():
        DISK.mkdir(parents=True, exist_ok=True)
        p.write_bytes(hit[0])
    return *hit, True


def urls_in(events: list[dict]) -> list[str]:
    seen = dict.fromkeys(m for ev in events for m in URL_RE.findall(json.dumps(ev.get("data") or {})))
    return [u for u in seen if allowed(u)]


async def save_all(events: list[dict]) -> int:
    """Store every screenshot a run mentions on disk, for an offline replay. Returns how many are on disk."""
    n = 0
    for u in urls_in(events):
        if not disk_path(u).is_file():
            hit = CACHE.get(u) or await _fetch(u)
            if hit:
                DISK.mkdir(parents=True, exist_ok=True)
                disk_path(u).write_bytes(hit[0])
        n += disk_path(u).is_file()
    return n
