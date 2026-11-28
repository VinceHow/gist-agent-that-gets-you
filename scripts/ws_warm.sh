#!/usr/bin/env bash
# Keep the calendar workstation session alive before and during the demo: a tiny read-only check every 20 minutes
# (the machine stops after 30 idle minutes). Starts a session if none is kept. Ctrl-C to stop.
# Usage: bash scripts/ws_warm.sh [--once]
set -uo pipefail
cd "$(dirname "$0")/.."
. scripts/python.sh
while true; do
  "$PY" - <<'PY'
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from app.server import load_env_file
load_env_file(Path(".env.local"))
from app import calendar, workstation
try:
    ok = asyncio.run(workstation.ping(calendar.AGENT_SCHEMA))
except workstation.Busy:
    print("busy: another session holds the workstation; trying again later"); sys.exit(0)
except Exception as e:
    print(f"no answer ({type(e).__name__}); trying again later"); sys.exit(0)
print({True: "warm: signed in", False: "warm, but SIGNED OUT: run python scripts/workstation_login.py",
       None: "no answer; trying again later"}[ok], flush=True)
PY
  [ "${1:-}" = "--once" ] && break
  sleep 1200
done
