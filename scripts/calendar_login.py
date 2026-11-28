"""One-time login so a cloud-browser agent can read your calendar later (the browser-profile route).

Starts one agent session on the account's default browser profile, opened at the Google sign-in page, and prints
its live view link. Sign in there (and pass any 2-step check), then come back here and press Enter: the session
stops and the browser keeps your sign-in for the next sessions that use the default profile.
Then set GIST_CALENDAR=agent, GIST_CALENDAR_AGENT=h/web-surfer-pro and GIST_CALENDAR_PROFILE=default in .env.local.
Costs one short agent session. The agent is told to do nothing on its own.
"""
from __future__ import annotations
import asyncio, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.server import load_env_file  # noqa: E402

load_env_file(ROOT / ".env.local")


async def main() -> int:
    import hai_agents
    from hai_agents.tools import Tool
    done = asyncio.Event()

    async def wait_for_person(question: str = "") -> str:
        await done.wait()
        return "The person has finished. Stop now and answer 'done'."
    c = hai_agents.AsyncClient()
    h = await c.start_session(
        agent="h/web-surfer-pro",
        messages="A person will sign in to their Google account in this browser themselves. Do not click or type "
                 "anything. Call wait_for_person straight away and stop when it returns.",
        tools=[Tool(name="wait_for_person", description="Wait until the person has signed in.",
                    input_schema={"type": "object", "properties": {"question": {"type": "string"}}}, fn=wait_for_person)],
        overrides={"agent.environments[kind=web].start_url": "https://accounts.google.com/",
                   "agent.environments[kind=web].use_default_browser_profile": True},
        max_time_s=900)
    print("Open the live view and sign in to Google there:")
    print(f"  https://platform.hcompany.ai/agents/sessions/{h.id}")
    await asyncio.get_running_loop().run_in_executor(None, input, "Press Enter here once you're signed in... ")
    done.set()
    try:
        await asyncio.wait_for(h.wait_for_completion(), 60)
    except Exception:
        await h.cancel()
    print("Done. The default browser profile now holds the sign-in.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
