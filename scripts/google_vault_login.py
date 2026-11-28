"""Sign Holo in to Google with an H-hosted vault, and save the login to your default browser profile.

Run on your laptop, inside the venv:  python scripts/google_vault_login.py
- Your Google password is typed into a hidden prompt here and sent straight to H Company's vault (HTTPS).
  It is never printed, logged or saved in this repo, and the agent never sees it: H fills it into the page.
- Two-factor: when Google asks "Is it you?" on your phone, tap Yes. If Google asks for a typed code instead,
  this script asks you for it here and passes that one code to the agent.
- At the end it prints the vault id: put it in .env.local as GIST_CALENDAR_VAULT=<id>.
"""
import getpass
import os
import sys
import time
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"Needs Python 3.10 or newer (you have {sys.version.split()[0]}). Use the venv: .venv/bin/python")

ROOT = Path(__file__).resolve().parents[1]
env = ROOT / ".env.local"
if env.exists() and not os.environ.get("HAI_API_KEY"):
    for line in env.read_text().splitlines():
        line = line.strip().removeprefix("export ")
        if line.startswith("HAI_API_KEY=") and line.split("=", 1)[1].strip().strip('"\''):
            os.environ["HAI_API_KEY"] = line.split("=", 1)[1].strip().strip('"\'')

from hai_agents import Client, VaultCreateRequestProviderConfig_Internal  # noqa: E402

client = Client()
email = input("Google email: ").strip()
password = getpass.getpass("Google password (hidden; press Enter if you sign in with your phone or a passkey): ")
if not email:
    sys.exit("Need your Google email.")

vault = None
if password:
    vault = client.vaults.create_vault(name=f"gist-google-{int(time.time())}",
                                       provider_config=VaultCreateRequestProviderConfig_Internal())
    client.vaults.create_vault_item(vault.id, name="Google",
                                    values={"email": email, "username": email, "password": password},
                                    urls=["https://accounts.google.com", "https://calendar.google.com"])
    print(f"Vault ready: {vault.id}")
del password

W = "agent.environments[kind=web]"
task = (
    f"Sign in to Google as {email} so the calendar opens. "
    + ("Use only the saved credentials (fill_secret_at) for the password. " if vault else
       "There is no password: after entering the email, if Google offers a passkey or security key, choose "
       "'Try another way' and pick 'Tap Yes on your phone or tablet' (or 'Get a verification code' if that is "
       "the only option). ")
    + "Never type a password yourself, and never change any account setting. If Google shows a phone prompt "
    "('Check your phone' / 'Is it you?'), wait: check the page every 10 seconds for up to 4 minutes while the "
    "user taps Yes. If Google asks for a typed verification code, call ask_user with the question "
    "'Google wants a code: what is it?' and type exactly the code you are given. If Google offers "
    "'Don't ask again on this device' or 'Stay signed in', accept it. When the calendar week view is visible, "
    "answer 'Logged in'. If you cannot sign in, answer 'Not logged in: <reason>'. Read only: never create, edit "
    "or delete calendar events."
)


def ask_user(question: str) -> str:
    """Ask the person at the keyboard (used only for a typed Google verification code)."""
    return input(f"\n{question}\n> ").strip()


from hai_agents.tools import tool  # noqa: E402

handle = client.start_session(
    agent="h/web-surfer-pro",
    messages=task,
    tools=[tool(ask_user)],
    overrides={
        f"{W}.start_url": "https://calendar.google.com/calendar/r/week",
        f"{W}.use_default_browser_profile": True,
        **({f"{W}.vault_id": vault.id} if vault else {}),
    },
)
print("Watch it here:", getattr(handle, "agent_view_url", None) or f"https://platform.hcompany.ai/agents/sessions/{handle.id}")
print("Keep your phone handy for Google's 'Is it you?' prompt.")
result = handle.wait_for_completion()
print("Agent says:", getattr(result, "answer", None) or getattr(result, "latest_answer", None))
if vault:
    print(f"\nPut this in .env.local:  GIST_CALENDAR_VAULT={vault.id}")
