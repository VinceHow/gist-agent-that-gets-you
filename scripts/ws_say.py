"""Talk to the calendar computer's open session: steer a stuck sign-in, or pass it a code Google sent you.

Run on your laptop, inside the venv:
    python scripts/ws_say.py "Use Google's recovery options: choose 'Try another way' ..."
    python scripts/ws_say.py            # asks you what to send (hidden input, for a code)
It sends one message to the session in runs/ws_session.json (the one workstation_login.py opened), so no new session
is started (a new one within 30 minutes would be refused). Watch the effect on the link workstation_login.py printed.
The text goes only to H Company's agent; it is never logged or saved here.
"""
from __future__ import annotations
import asyncio, getpass, sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"Needs Python 3.10 or newer (you have {sys.version.split()[0]}). Use the venv: .venv/bin/python")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.server import load_env_file  # noqa: E402

load_env_file(ROOT / ".env.local")
from app import workstation  # noqa: E402


async def main() -> int:
    sid = workstation.saved_session()
    if not sid:
        print("No open calendar session (runs/ws_session.json). Start one: python scripts/workstation_login.py")
        return 1
    text = " ".join(sys.argv[1:]).strip() or getpass.getpass("Message for the agent (hidden): ").strip()
    if not text:
        print("Nothing to send.")
        return 1
    await workstation.client().session(sid).send_message(text)
    print(f"Sent. Watch: https://platform.hcompany.ai/agents/sessions/{sid}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
