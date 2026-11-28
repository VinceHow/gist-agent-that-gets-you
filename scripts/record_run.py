"""Record a full journey for the stage fallback: scout -> brief (agent picks the places) -> plan, saved to docs/recorded/.

    python scripts/record_run.py --intent docs/recorded/intents/<name>.json [--goal "..."] [--reply first|"text"]
    GIST_FAKE=1 python scripts/record_run.py --intent ... --dry     # same path with fakes, nothing saved

The intent file holds the answers a person would give ({pack, values, priorities, deal_breakers, trade_offs, notes}).
Check-in questions get --reply (default: their first option) after a short pause, as a person tapping would.
Prints per-source timings at the end.
"""
import argparse, asyncio, json, os, shutil, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if "--dry" in sys.argv:
    os.environ["GIST_FAKE"] = "1"   # before any import reads it
from app.core import executor  # noqa: E402
from app.core.events import RUNS, new_run, read_events, subscribe  # noqa: E402
from app.core.intent import Intent  # noqa: E402
from app.core.packs import load_pack  # noqa: E402

REC = ROOT / "docs" / "recorded"


async def watch(run, coro, reply):
    q = subscribe(run)
    task = asyncio.create_task(coro)
    t0 = time.time()
    while not (task.done() and q.empty()):
        try:
            ev = await asyncio.wait_for(q.get(), 2)
        except asyncio.TimeoutError:
            continue
        d = ev["data"]
        if ev["type"] in ("agent.step",) and not d.get("text", "").startswith(("You answered", "Got the answer")):
            continue
        print(f"{time.time() - t0:6.0f}s {ev['type']:15} {d.get('source', '')} "
              f"{json.dumps({k: v for k, v in d.items() if k != 'source'}, default=str)[:160]}", flush=True)
        if ev["type"] == "agent.ask":
            opts = d.get("options") or ["Use your best judgement"]
            ans = opts[0] if reply == "first" else next((o for o in opts if reply.lower() in o.lower()), reply)
            async def later(src=d["source"], a=ans):
                await asyncio.sleep(4)
                await executor.reply(run, src, a)
            asyncio.create_task(later())
    task.result()


def timings(run):
    st, out = {}, []
    for e in read_events(run):
        d = e["data"]
        if e["type"] == "agent.started":
            st[d["source"]] = e["t"]
        elif e["type"] in ("agent.answer", "agent.error") and d.get("source") in st:
            out.append(f"  {d['source']:26} {'answer' if e['type'] == 'agent.answer' else 'ERROR '} "
                       f"{e['t'] - st[d['source']]:5.0f}s" + ("" if e["type"] == "agent.answer" else f"  {d.get('error')}"))
    return "\n".join(out)


async def main(a):
    raw = json.loads(Path(a.intent).read_text())
    pack = load_pack(raw.get("pack", "house"))
    intent = Intent(**raw)
    goal = a.goal or raw.get("goal") or pack.persona.get("opening", "")
    t0 = time.time()
    sc = new_run()
    print("SCOUT", sc, flush=True)
    await watch(sc, executor.run_scout(sc, pack, goal), a.reply)
    scout = next((e["data"] for e in read_events(sc) if e["type"] == "scout.done"), None)
    try:
        from app.core import engine
        brief = await engine.playback(pack, intent, scout)
        print("BRIEF", json.dumps(brief, default=str)[:400], flush=True)
    except Exception as exc:
        print("brief failed, using the scout's first picks:", exc, flush=True)
    run = new_run()
    print("RUN", run, "places:", {k: v for k, v in intent.values.items() if isinstance(v, list)}, flush=True)
    await watch(run, executor.run_plan(run, pack, intent), a.reply)
    print(f"\nTOTAL {time.time() - t0:.0f}s (scout {sc}, plan {run})\nscout:\n{timings(sc)}\nplan:\n{timings(run)}")
    syn = next((e["data"] for e in read_events(run) if e["type"] == "synthesis"), {})
    for t in syn.get("top") or []:
        print("TOP", t.get("title"), "|", t.get("price"), "|", t.get("area"), "| photo" if t.get("photo") else "",
              [(g["key"], g["value"]) for g in t.get("glance") or []])
    if a.dry:
        print("dry run: nothing saved")
        return
    (REC / "scout").mkdir(parents=True, exist_ok=True)
    shutil.copy(RUNS / f"{sc}.jsonl", REC / "scout" / f"{sc}.jsonl")
    shutil.copy(RUNS / f"{run}.jsonl", REC / f"{run}.jsonl")
    found = executor._found({e["data"]["source"]: e["data"].get("data") or {}
                             for e in read_events(run) if e["type"] == "agent.answer"})
    (REC / f"{run}.findings.json").write_text(json.dumps(found, indent=1, default=str))
    print(f"saved docs/recorded/{run}.jsonl (+ findings, scout/{sc}.jsonl)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--intent", required=True)
    ap.add_argument("--goal")
    ap.add_argument("--reply", default="first")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    asyncio.run(main(a))
