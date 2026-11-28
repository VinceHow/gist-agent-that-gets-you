#!/usr/bin/env bash
# Run the app locally: install dependencies, then serve on http://localhost:8000.
# Keys go in .env.local (copy .env.example); the server reads it at startup.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/python.sh
"$PY" -m pip install -q -r requirements.txt
export GIST_DEFAULT_PACK="${GIST_DEFAULT_PACK:-house}"   # what a vague goal falls back to
exec "$PY" -m uvicorn app.server:app --host 127.0.0.1 --port "${PORT:-8000}" "$@"
