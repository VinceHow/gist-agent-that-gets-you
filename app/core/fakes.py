"""Fakes for tests and offline demo walks: no spend, deterministic."""
from __future__ import annotations
import asyncio
import os
from urllib.parse import quote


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


def placeholder_shot(label: str) -> str:
    """A local stand-in screenshot (an SVG data URL, clearly marked as a placeholder), never a real screen."""
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="480" height="300"><rect width="480" height="300" '
           'fill="#e2e4e8"/><text x="240" y="150" font-family="sans-serif" font-size="22" fill="#555" '
           f'text-anchor="middle">Placeholder screen: {label[:30]}</text></svg>')
    return "data:image/svg+xml," + quote(svg)


class FakeAgentRun:
    def __init__(self, source_id: str, task: str, result_schema: dict):
        self.source_id, self.task, self.schema = source_id, task, result_schema
        self.view_url = None
        self.shots: list[str] = []      # GIST_FAKE_SHOTS=1: a placeholder frame per step, like a browser agent's
        self._replies: asyncio.Queue = asyncio.Queue()

    async def events(self):
        for i in range(3):
            await asyncio.sleep(float(os.environ.get("GIST_FAKE_STEP_SECONDS", "0.01")))
            if os.environ.get("GIST_FAKE_SHOTS") == "1":
                self.shots = (self.shots + [placeholder_shot(f"{self.source_id} step {i + 1}")])[-3:]
            yield {"kind": "step", "text": f"fake step {i + 1} on {self.source_id}"}
        yield {"kind": "answer", "data": _fill(self.schema)}

    async def reply(self, text: str) -> None:
        await self._replies.put(text)

    async def cancel(self) -> None:
        pass
