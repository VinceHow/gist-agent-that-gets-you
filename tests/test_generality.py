"""The core knows no domain: no domain words in app/ or web/, and the same flow runs on a second pack."""
import re
from pathlib import Path
from tests.test_api import walk, journey, client  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
WORDS = ["house", "home", "school", "rightmove", "garden", "bedroom", "commute", "mortgage", "property",
         "car", "dealer"]
PATTERN = re.compile(r"\b(" + "|".join(WORDS) + r")s?\b", re.I)


def test_core_has_no_domain_words():
    hits = []
    for base in ("app", "web"):
        for p in (ROOT / base).rglob("*"):
            if "mock" in p.name:  # offline UI fixtures carry pack data on purpose
                continue
            if p.is_file() and p.suffix in {".py", ".html", ".js", ".css", ".json", ".md", ".svg", ".txt"}:
                for i, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
                    if m := PATTERN.search(line):
                        hits.append(f"{p.relative_to(ROOT)}:{i}: {m.group(0)}")
    assert not hits, "domain words in the core:\n" + "\n".join(hits)


def test_walk_house(client):  # noqa: F811
    walk(client, "house")


def test_walk_car(client):  # noqa: F811
    walk(client, "car")


def test_journey_car(client):  # noqa: F811
    journey(client, "first family car", "car")
