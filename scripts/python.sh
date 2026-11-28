# Sourced by the run scripts: picks the project's Python and stops early with a clear line if it's too old.
# Uses .venv/bin/python when it exists (so a forgotten `source .venv/bin/activate` doesn't pick macOS's 3.9),
# else $PYTHON, else python3.
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else PY="$(command -v python3 || true)"; fi
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  echo "Needs Python 3.10 or newer (you have $("${PY:-python3}" --version 2>/dev/null || echo "no python3 found"))."
  echo "On a Mac: brew install python@3.13 && python3.13 -m venv .venv && .venv/bin/python -m pip install -U pip && .venv/bin/python -m pip install -r requirements.txt"
  exit 1
fi
