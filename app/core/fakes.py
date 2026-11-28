"""Fakes for tests and offline demo walks: no spend, deterministic."""
from __future__ import annotations
import asyncio


def _fill(schema: dict):
    t = schema.get("type")
    if t == "object":
        return {k: _fill(v) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [_fill(schema.get("items", {"type": "string"}))]
    if "enum" in schema:
        return schema["enum"][0]
    return {"string": "fake", "number": 1, "integer": 1, "boolean": True}.get(t, "fake")


def fake_model(system: str, user: str, schema: dict) -> dict:
    return _fill(schema)


class FakeAgentRun:
    def __init__(self, source_id: str, task: str, result_schema: dict):
        self.source_id, self.task, self.schema = source_id, task, result_schema
        self.view_url = None
        self._replies: asyncio.Queue = asyncio.Queue()

    async def events(self):
        for i in range(3):
            await asyncio.sleep(0.01)
            yield {"kind": "step", "text": f"fake step {i + 1} on {self.source_id}"}
        yield {"kind": "answer", "data": _fill(self.schema)}

    async def reply(self, text: str) -> None:
        await self._replies.put(text)

    async def cancel(self) -> None:
        pass
