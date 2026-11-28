"""Sign the calendar computer (an H Company workstation) in to Google once, with a tap on your phone.

Run on your laptop, inside the venv:   python scripts/workstation_login.py
It opens a workstation session whose Chrome keeps its sign-ins, enters GIST_GOOGLE_EMAIL from .env.local (never a
password), chooses "Tap Yes on your phone", and waits for the calendar's week view. Open the printed link to watch;
tap Yes on your phone when Google asks. The session is then LEFT OPEN for the demo's calendar reads (a new session
within 30 minutes would be refused); scripts/ws_warm.sh keeps it alive. --end closes it instead.
"""
from __future__ import annotations
import argparse, asyncio, os, sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"Needs Python 3.10 or newer (you have {sys.version.split()[0]}). Use the venv: .venv/bin/python")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.server import load_env_file  # noqa: E402

load_env_file(ROOT / ".env.local")
from app import calendar, workstation  # noqa: E402

TASK = ("Open {url} in Chrome. If Google asks you to sign in: pick or type the email {email} and press Next. Never "
        "type a password and never create an account or change any account setting. Google may ask the person to prove "
        "it's them in several ways: that is expected, and you should work through it. Prefer, in order: \"Tap Yes on "
        "your phone or tablet\"; a code sent by text to their phone; a code sent to their recovery email; any other "
        "option Google offers except a password. To see the options, choose \"Try another way\" (or \"More ways to "
        "sign in\"). When you pick a code option, press Send, then stop and wait: the person will send you the code "
        "in a message, and you type exactly that code. While waiting for a phone tap, check the page every 5 seconds "
        "for up to 6 minutes. If Google offers \"Don't ask again on this device\" or \"Stay signed in\", accept it. "
        "When the calendar week view shows, answer signed_in true with an empty busy list. If no option works, "
        "answer signed_in false. Change nothing in the calendar.")


async def main() -> int:
    ap = argparse.ArgumentParser(description="Sign the calendar workstation in to Google once.")
    ap.add_argument("--end", action="store_true", help="close the session afterwards instead of keeping it open")
    args = ap.parse_args()
    email = os.environ.get("GIST_GOOGLE_EMAIL", "").strip()
    if not email:
        print("Set GIST_GOOGLE_EMAIL in .env.local first.")
        return 1
    try:
        h = await workstation.start("[login] " + TASK.format(url=workstation.CALENDAR_URL, email=email),
                                    calendar.AGENT_SCHEMA)
    except workstation.Busy:
        print("The workstation is busy (another session is still attached). Wait up to 30 minutes, or reuse it: "
              "bash scripts/ws_warm.sh")
        return 1
    print(f"Watch it here: https://platform.hcompany.ai/agents/sessions/{h.id}")
    print("When Google asks, tap Yes on your phone. If it sends you a code instead, pass it on with:\n"
          "  python scripts/ws_say.py      (asks for the code, hidden)")
    raw = await workstation.ask(h, "[login]", wait=480)
    ok = isinstance(raw, dict) and raw.get("signed_in") is True
    print("Logged in." if ok else "Not logged in (no phone tap in time?). Run it again.")
    if args.end or not ok:
        await h.cancel()
        workstation.save_session(None)
        print("Session closed.")
    else:
        print("Session kept open for the demo's calendar reads (runs/ws_session.json).")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
