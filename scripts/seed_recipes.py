"""Seed journey recipes from REAL runs only: docs/real-runs/*.jsonl and docs/recorded/*.jsonl -> docs/recipes/*.json.

    python scripts/seed_recipes.py [--push]      # --push also adds them to Cognee (needs COGNEE_* set)

A recipe is the plan's shape (title, field ids, sites and whether each agent answered, key facts that filled),
built with the same builder and privacy filter as live runs. Never answers, contact, card or calendar data.
"""
import argparse, asyncio, json, re, sys
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import memory  # noqa: E402

OUT = ROOT / "docs" / "recipes"


def _title(pack_name: str) -> str:
    t = re.sub(r"^plan_|_[0-9a-f]{4,}$", "", pack_name or "")
    t = t.replace("_", " ").strip()
    return (t[:1].upper() + t[1:]) if t else ""


def recipe_for(path: Path) -> dict | None:
    evs = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    start = next((e["data"] for e in evs if e["type"] == "run.started"), None)
    if not start:
        return None
    intent = start.get("intent") or {}
    srcs, seen = [], set()
    for p in start.get("plan") or []:
        base = re.sub(r"-(\d+|[A-Z][\w ]*)$", "", p.get("source", ""))
        if base in seen:
            continue
        seen.add(base)
        srcs.append({"id": base, "stage": p.get("stage", ""), "lens": p.get("lens", ""), "name": p.get("name", ""),
                     "url": p.get("url") or ""})
    dims = [SimpleNamespace(id=k, label=k.replace("_", " "), hint="", kind="", unit="", options=[])
            for k in (intent.get("values") or {}) if not k.startswith("_")]   # field ids only, never values
    pack = SimpleNamespace(title=_title(intent.get("pack", "")) or "A past journey", dimensions=dims,
                           scripted=[], sources=srcs)
    r = memory.recipe_from(pack, evs)
    r["from_run"] = path.stem
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    made = []
    for path in sorted((ROOT / "docs" / "real-runs").glob("*.jsonl")) + sorted((ROOT / "docs" / "recorded").glob("*.jsonl")):
        r = recipe_for(path)
        if not r:
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", r["title"].lower()).strip("-")[:40] + "-" + path.stem
        (OUT / f"{slug}.json").write_text(json.dumps(r, indent=1))
        made.append((slug, r))
        print(f"{slug}: {len(r['lenses'])} sites, answered {sum(1 for l in r['lenses'] if l['answered'])}")
    if a.push:
        async def push():
            for _, r in made:
                ok = await memory.remember_recipe(SimpleNamespace(), [], recipe=r)
                print("pushed" if ok else "push failed", r["title"])
        asyncio.run(push())


if __name__ == "__main__":
    main()
