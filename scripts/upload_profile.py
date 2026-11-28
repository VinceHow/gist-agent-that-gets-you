"""Upload a logged-in Chromium profile to H Company and make it your default browser profile.

Build the profile first (scripts/make_profile.sh), then:  python scripts/upload_profile.py ~/agent-profile.zip
Reads HAI_API_KEY from the environment or .env.local. Treat the zip as a secret; delete it after uploading.
"""
import os, sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"Needs Python 3.10 or newer (you have {sys.version.split()[0]}). Use the venv: .venv/bin/python {sys.argv[0]} ...")

import httpx

ROOT = Path(__file__).resolve().parents[1]
env = ROOT / ".env.local"
if env.exists() and not os.environ.get("HAI_API_KEY"):
    for line in env.read_text().splitlines():
        line = line.strip().removeprefix("export ")
        if line.startswith("HAI_API_KEY=") and line.split("=", 1)[1].strip().strip('"\''):
            os.environ["HAI_API_KEY"] = line.split("=", 1)[1].strip().strip('"\'')

from hai_agents import Client  # noqa: E402

zip_path = Path(sys.argv[1] if len(sys.argv) > 1 else "~/agent-profile.zip").expanduser()
if not zip_path.exists():
    sys.exit(f"no such file: {zip_path}")
client = Client()
up = client.browser_profiles.initiate_browser_profile_upload()
with open(zip_path, "rb") as f:
    r = httpx.post(up.upload_url, data=up.upload_fields, files={"file": (zip_path.name, f, "application/zip")},
                   timeout=300)
if r.status_code >= 300:
    sys.exit(f"upload failed: HTTP {r.status_code}")
prof = client.browser_profiles.complete_browser_profile_upload(
    up.profile_id, name="gist-calendar", browser_name="chromium", browser_version="150")
client.browser_profiles.set_default_browser_profile(up.profile_id)
print(f"uploaded and set as default: {prof.id if hasattr(prof, 'id') else up.profile_id}")
print("Now delete the zip:  rm", zip_path)
