"""Seam to H Company agents. One AgentRun per source. GIST_FAKE=1 swaps in app.core.fakes.FakeAgentRun.

Builder 3 owns the real implementation (hai_agents.AsyncClient.start_session, stream(), send_message(),
answer_schema / tools for the checkpoint question). The interface below is the contract; keep it.
"""
from __future__ import annotations
import os
from typing import AsyncIterator, Protocol


class AgentRun(Protocol):
    source_id: str
    view_url: str | None
    async def events(self) -> AsyncIterator[dict]: ...      # yields {"kind": "step"|"ask"|"answer"|"error", ...}
    async def reply(self, text: str) -> None: ...            # answer a checkpoint question in the same session
    async def cancel(self) -> None: ...


async def start(source_id: str, agent: str, task: str, result_schema: dict, max_seconds: int = 360) -> AgentRun:
    if os.environ.get("GIST_FAKE") == "1":
        from app.core.fakes import FakeAgentRun
        return FakeAgentRun(source_id, task, result_schema)
    raise NotImplementedError("real Holo runs land with the executor piece")
