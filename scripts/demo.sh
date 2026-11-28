#!/usr/bin/env bash
# Start the app for the stage: real mode, http://localhost:8000, opens nothing.
# Prints the health check and READY / NOT READY, then keeps serving until Ctrl-C.
# Keys come from .env.local (see .env.example). GIST_RECORD_SHOTS=1 scripts/demo.sh also saves screenshots
# for an offline replay.
set -uo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8000}"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || {
  echo "Needs Python 3.11 or newer (found $(python3 --version 2>&1)). Activate the venv: source .venv/bin/activate"; exit 1; }
python3 -c 'import fastapi, uvicorn, hai_agents' 2>/dev/null || {
  echo "Dependencies missing. Run: python3 -m pip install -r requirements.txt"; exit 1; }
unset GIST_FAKE
export GIST_DEFAULT_PACK="${GIST_DEFAULT_PACK:-house}"
if curl -s -o /dev/null "http://127.0.0.1:$PORT/api/health"; then
  echo "Something is already serving on port $PORT. Stop it first (or PORT=8001 $0)."; exit 1
fi
python3 -m uvicorn app.server:app --host 127.0.0.1 --port "$PORT" --log-level warning &
PID=$!
trap 'kill $PID 2>/dev/null' INT TERM EXIT
for _ in $(seq 1 50); do
  H="$(curl -s "http://127.0.0.1:$PORT/api/health")" && [ -n "$H" ] && break
  sleep 0.2
done
python3 - "$H" "$PORT" <<'PY'
import json, sys
try:
    h = json.loads(sys.argv[1])
except Exception:
    print("NOT READY: the server did not answer"); sys.exit(0)
print(json.dumps(h, indent=2))
checks = [("Claude CLI found", h.get("claude_cli")), ("H Company key present", h.get("holo_key_present")),
          ("your contact details for viewing requests (GIST_CONTACT_* in .env.local)", h.get("contact_present")),
          ("a recorded run for backup (docs/recorded/)", h.get("recordings", 0) > 0),
          ("packs loaded", bool(h.get("packs")))]
for name, ok in checks:
    print(f"  {'ok ' if ok else 'NO '} {name}")
print(f"  ..  {h.get('recorded_shots', 0)} screenshots saved for offline replay")
bad = [n for n, ok in checks if not ok]
print(("READY" if not bad else "NOT READY: " + "; ".join(bad)) + f"  ->  http://127.0.0.1:{sys.argv[2]}/?pack=house&research=replay&speed=8")
PY
wait $PID
