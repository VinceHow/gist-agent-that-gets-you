"""Claude through the claude CLI: call_model(system, user, schema) -> dict. GIST_FAKE=1 uses app.core.fakes."""
from __future__ import annotations
import asyncio, json, os, tempfile

FLAGS = ["--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
         "--output-format", "json"]


class ModelError(Exception):
    pass


async def call_model(system: str, user: str, schema: dict, model: str = "haiku", timeout: float = 25) -> dict:
    if os.environ.get("GIST_FAKE") == "1":
        from app.core import fakes
        return fakes.fake_model(system, user, schema)
    args = ["claude", "-p", user, "--model", model, "--system-prompt", system,
            "--json-schema", json.dumps(schema), *FLAGS]
    proc = await asyncio.create_subprocess_exec(*args, cwd=tempfile.gettempdir(),
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise ModelError("timeout")
    try:
        o = json.loads(out)
    except json.JSONDecodeError:
        raise ModelError("bad output")
    if o.get("structured_output") is None:
        raise ModelError(o.get("result") or "no structured output")
    return o["structured_output"]
