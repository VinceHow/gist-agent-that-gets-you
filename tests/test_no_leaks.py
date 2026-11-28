"""A key in the environment never reaches run logs, HTTP responses or the web files."""
from pathlib import Path
from app.core import events
from tests.test_api import walk, journey, client  # noqa: F401

SENTINEL = "hai-SENTINEL-do-not-leak-7f3a9c"
ROOT = Path(__file__).resolve().parents[1]


def test_key_never_leaks(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HAI_API_KEY", SENTINEL)
    bodies: list[str] = []
    walk(client, "house", bodies)
    journey(client, "we are moving", "house", bodies)
    assert bodies and not any(SENTINEL in b for b in bodies)
    for p in Path(events.RUNS).glob("*.jsonl"):
        assert SENTINEL not in p.read_text()
    for p in (ROOT / "web").rglob("*") if (ROOT / "web").is_dir() else []:
        if p.is_file():
            assert SENTINEL not in p.read_text(errors="ignore")


def test_scrub_redacts():
    import os
    os.environ["HAI_API_KEY"] = SENTINEL
    try:
        assert SENTINEL not in events.scrub(f"error: bad key {SENTINEL}")
    finally:
        del os.environ["HAI_API_KEY"]
