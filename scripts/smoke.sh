#!/usr/bin/env bash
# One-command check before the demo: start the server on fakes (no spend) and walk the whole journey:
# goal -> scout stream -> survey -> answers (brief) -> go -> run stream to run.done. Prints PASS or FAIL.
# Usage: scripts/smoke.sh [pack|auto] [goal]   (default pack: house; "auto" lets the server classify the goal)
set -uo pipefail
cd "$(dirname "$0")/.."
PACK="${1:-house}"; [ "$PACK" = auto ] && PACK=""; GOAL="${2:-We are moving and need help, no idea where to start}"
PORT="${SMOKE_PORT:-$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')}"
LOG="$(mktemp)"
GIST_FAKE=1 GIST_DEFAULT_PACK="${GIST_DEFAULT_PACK:-house}" python3 -m uvicorn app.server:app --port "$PORT" >"$LOG" 2>&1 &
PID=$!
trap 'kill $PID 2>/dev/null; rm -f "$LOG"' EXIT
python3 - "$PORT" "$PACK" "$GOAL" <<'PY'
import json, sys, time, urllib.request
port, pack, goal = sys.argv[1], sys.argv[2], sys.argv[3]
B = f"http://127.0.0.1:{port}"

def call(path, body=None, timeout=10):
    req = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())

def stream(run, timeout=120):
    evs = []
    with urllib.request.urlopen(f"{B}/api/run/{run}/stream", timeout=timeout) as r:
        for line in r:
            if line.startswith(b"data: "):
                evs.append(json.loads(line[6:]))
                if evs[-1]["type"] in ("run.done", "scout.done"):  # runs with actions stay open after
                    break
    return evs

def value(q):
    w, o = q["widget"], q.get("options") or []
    if w == "slider": return q.get("default", q.get("min", 1))
    if w in ("rank", "toggle_set"): return o[:2]
    if w == "map_pin": return {"lat": 53.48, "lng": -2.24, "label": "pin"}
    if w == "text": return "fine"
    return o[0] if o else "yes"

def step(name, ok, info=""):
    print(f"  {'ok ' if ok else 'BAD'} {name} {info}")
    if not ok:
        print("FAIL"); sys.exit(1)

try:
    for _ in range(50):
        try:
            h = call("/api/health"); break
        except Exception:
            time.sleep(0.2)
    else:
        step("server up", False)
    step("server up", True, f"packs={h['packs']}")
    s = call("/api/session", {"goal": goal} | ({"pack": pack} if pack else {}))
    step("session", bool(s.get("scout_run")), f"pack={s['pack']['name']}")
    scout = stream(s["scout_run"])
    step("scout stream", scout and scout[-1]["type"] == "scout.done", f"{len(scout)} events")
    for _ in range(30):
        sv = call(f"/api/session/{s['id']}/survey")
        if sv["status"] == "ready": break
        time.sleep(1)
    qs = (sv.get("survey") or {}).get("questions") or []
    step("survey", sv["status"] == "ready" and bool(qs), f"{len(qs)} questions")
    brief = call(f"/api/session/{s['id']}/answers",
                 {"answers": [{"invitation_id": q["id"], "dimension": q["dimension"], "value": value(q)} for q in qs]})
    step("brief", "headline" in brief, repr(brief.get("headline", ""))[:60])
    run = call(f"/api/session/{s['id']}/go", {})["run"]
    evs = stream(run)
    types = [e["type"] for e in evs]
    step("run stream", types[:1] == ["run.started"] and types[-1:] == ["run.done"],
         f"{len(evs)} events, {types.count('agent.step')} steps")
    print("PASS")
except SystemExit:
    raise
except Exception as e:
    print(f"  BAD {type(e).__name__}: {e}"); print("FAIL"); sys.exit(1)
PY
RC=$?
[ $RC -ne 0 ] && { echo "--- server log ---"; tail -20 "$LOG"; }
exit $RC
