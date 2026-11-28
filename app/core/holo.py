"""Seam to H Company agents. One AgentRun per source. GIST_FAKE=1 swaps in app.core.fakes.FakeAgentRun.

Real runs use the hai_agents SDK: one session per source, started at the source's URL, with the pack's result
schema as the answer format and one client-side tool, ask_user, for the checkpoint question. The SDK stream is
pumped by a background task into a queue of small events: {"kind": "step"|"ask"|"answer"|"error", ...}.
The API key is read by the SDK from the environment; nothing here prints or stores it.
"""
from __future__ import annotations
import asyncio, json, os, re, time
from typing import AsyncIterator, Protocol

ASK_WAIT = float(os.environ.get("GIST_ASK_WAIT", "90"))   # seconds to wait for a person before the agent goes on
QUEUE_WAIT = 300                                            # max seconds waiting for a free agent slot
CLICKY = {"click_web", "press_key", "press_web", "submit_web", "click"}


class AgentRun(Protocol):
    source_id: str
    view_url: str | None
    async def events(self) -> AsyncIterator[dict]: ...      # yields {"kind": "step"|"ask"|"answer"|"error", ...}
    async def reply(self, text: str) -> None: ...            # answer a checkpoint question in the same session
    async def cancel(self) -> None: ...


async def start(source_id: str, agent: str, task: str, result_schema: dict, max_seconds: int = 360,
                start_url: str | None = None, pack=None, overrides: dict | None = None,
                send_gate: bool = False) -> AgentRun:
    """`pack` supplies the guardrail words (anything with a `guardrails` list); `overrides` adds SDK overrides;
    `send_gate` gives the agent a request_send tool it must call before any final send (act stage)."""
    if os.environ.get("GIST_FAKE") == "1":
        from app.core.fakes import FakeAgentRun
        return FakeAgentRun(source_id, task, result_schema)
    run = HoloRun(source_id, agent, task, result_schema, max_seconds, start_url, pack)
    run.extra_overrides = dict(overrides or {})
    run.send_gate = send_gate
    run.block_card_digits = send_gate == "checkout"
    await run.begin()
    return run


def _short(s: str, n: int = 90) -> str:
    s = re.sub(r"[*_`#>]+", "", s or "")
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def parse_answer(raw) -> dict:
    """The agent's final answer as a dict per the result schema; prose is wrapped as one finding."""
    if isinstance(raw, dict):
        return raw if "findings" in raw else {"findings": [], **raw}
    text = raw if isinstance(raw, str) else json.dumps(raw, default=str)
    for cand in (text, *re.findall(r"```(?:json)?\s*(.*?)```", text, re.S)):
        try:
            o = json.loads(cand)
            if isinstance(o, dict):
                return o if "findings" in o else {"findings": [], **o}
        except (json.JSONDecodeError, TypeError):
            pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            o = json.loads(m.group(0))
            if isinstance(o, dict):
                return o if "findings" in o else {"findings": [], **o}
        except json.JSONDecodeError:
            pass
    return {"findings": [{"subject": "answer", "summary": text[:2000]}]}


def _step_text(kind: str, d: dict) -> str | None:
    if kind == "policy_event":
        if (d.get("content") or "").strip():
            return _short(d["content"])
        reqs = d.get("tool_reqs") or []
        for r in reqs:
            name, args = r.get("tool_name", ""), r.get("args") or {}
            if name in ("go_to_web",) and args.get("url"):
                return _short(f"Opening {args['url']}")
            if args.get("element"):
                verb = {"click_web": "Clicking", "select_option": "Choosing", "write_web": "Typing into",
                        "type_web": "Typing into"}.get(name, "Using")
                return _short(f"{verb} {args['element']}")
            if name == "scroll_web":
                return "Scrolling the page"
            if name == "go_back_web":
                return "Going back"
        rc = (d.get("reasoning_content") or "").strip().splitlines()
        return _short(rc[0]) if rc else None
    return None


_CARD_RUN = re.compile(r"\d(?:[ -]?\d){11,18}")


def _types_card_digits(d: dict, allowed: str = "") -> bool:
    """True when an agent step types a 12-19 digit run (a card number) by hand, other than `allowed` (the digits of
    the one card the person approved, once they tapped Pay)."""
    for r in d.get("tool_reqs") or []:
        a = r.get("args") or {}
        for k in ("text", "value", "content"):
            if isinstance(a.get(k), str):
                for m in _CARD_RUN.finditer(a[k]):
                    if not allowed or re.sub(r"\D", "", m.group(0)) != allowed:
                        return True
    return False


def _action_text(d: dict) -> str:
    """What the agent is about to do with its hands (clicks and key presses), for the guardrail."""
    out = []
    for r in d.get("tool_reqs") or []:
        if r.get("tool_name") in CLICKY:
            a = r.get("args") or {}
            out.append(" ".join(str(a.get(k, "")) for k in ("element", "key", "text")))
    return " ".join(out)


class HoloRun:
    def __init__(self, source_id, agent, task, schema, max_seconds, start_url, pack):
        self.source_id, self.agent, self.task, self.schema = source_id, agent, task, schema
        self.max_seconds, self.start_url, self.pack = max_seconds, start_url, pack
        self.view_url: str | None = None
        self.steps = 0
        self.deadline: float | None = None   # monotonic time at which the run wants what it has, queued or not
        self.shots: list[str] = []      # latest screenshot URLs, newest last
        self._q: asyncio.Queue = asyncio.Queue()
        self._reply: asyncio.Queue = asyncio.Queue()
        self._handle = None
        self._pump: asyncio.Task | None = None
        self._done = False
        self.extra_overrides: dict = {}
        self.allow_irreversible = False  # set only after the person approves that one action
        self.send_gate = False
        self.block_card_digits = False   # checkout agents: typed card-like digits stop the agent
        self.card_digits_ok = ""         # after the Pay tap: the one card number it may type
        self.send_button = ""            # label the person approved, from request_send
        self._decided: set[str] = set()
        self.ask_wait = ASK_WAIT
        self.ask_timeout_reply = ("No answer in time. Use your best judgement, prefer the first option, "
                                  "and say so in your note.")

    async def begin(self):
        import hai_agents
        from hai_agents.tools import Tool
        self._client = hai_agents.AsyncClient()
        overrides = {"agent.answer_format": self.schema, **self.extra_overrides}
        if self.start_url and self.start_url.startswith("http"):
            overrides["agent.environments[kind=web].start_url"] = self.start_url
        ask = Tool(name="ask_user",
                   description="Ask the person one short question when what you find conflicts with what they "
                               "want. Give two or three concrete options. Returns their answer.",
                   input_schema={"type": "object", "properties": {
                       "question": {"type": "string"},
                       "options": {"type": "array", "items": {"type": "string"}}}, "required": ["question"]},
                   fn=self._ask)
        params = dict(agent=self.agent, messages=self.task, overrides=overrides,
                      max_time_s=float(self.max_seconds) + 30)
        if self.send_gate == "checkout":  # a purchase: stop at payment and hand the person the totals
            gate = Tool(name="request_checkout",
                        description="Call this at the payment step, when only the final pay / place-order button is "
                                    "left. Do not press it yourself. Returns whether the person approved.",
                        input_schema={"type": "object", "properties": {
                            "item": {"type": "string"}, "variant": {"type": "string"},
                            "total": {"type": "string", "description": "the order total shown, with currency"},
                            "delivery_date": {"type": "string"}, "returns": {"type": "string"},
                            "shop": {"type": "string"},
                            "button": {"type": "string", "description": "the exact label of the final pay button"}},
                            "required": ["item", "total", "shop", "button"]},
                        fn=self._request_checkout)
            self._handle = await self._client.start_session(tools=[ask, gate], **params)
            self.view_url = f"https://platform.hcompany.ai/agents/sessions/{self._handle.id}"
            self._pump = asyncio.create_task(self._run())
            return
        if self.send_gate:  # never start a send-capable agent without its gate
            gate = Tool(name="request_send",
                        description="Call this when the form is completely filled and only the final send/submit "
                                    "button is left. Do not press send yourself. Returns whether the person approved.",
                        input_schema={"type": "object", "properties": {
                                          "summary": {"type": "string", "description": "one line: what will be sent"},
                                          "button": {"type": "string", "description": "the exact label of the final "
                                                     "send/submit button you would press"},
                                          "fields": {"type": "object", "description": "the filled form fields"},
                                          "recipient": {"type": "string", "description": "who receives it, e.g. the "
                                                        "agent or branch name shown on the page"}},
                                      "required": ["summary", "button"]},
                        fn=self._request_send)
            self._handle = await self._client.start_session(tools=[ask, gate], **params)
            self.view_url = f"https://platform.hcompany.ai/agents/sessions/{self._handle.id}"
            self._pump = asyncio.create_task(self._run())
            return
        try:
            self._handle = await self._client.start_session(tools=[ask], **params)
        except Exception:
            try:
                self._handle = await self._client.start_session(**params)
            except Exception:   # agents without a web environment refuse the start_url override
                overrides.pop("agent.environments[kind=web].start_url", None)
                self._handle = await self._client.start_session(**params)
        self.view_url = f"https://platform.hcompany.ai/agents/sessions/{self._handle.id}"
        self._pump = asyncio.create_task(self._run())

    async def _request_checkout(self, item: str = "", total: str = "", shop: str = "", button: str = "",
                                variant: str = "", delivery_date: str = "", returns: str = ""):
        self.send_button = (button or "").strip()
        return await self._ask(f"Ready to pay {total} at {shop} for {item}.", ["Pay", "Don't pay"], send=True,
                               extra={"checkout": {"item": item, "variant": variant, "total": total,
                                                   "delivery_date": delivery_date, "returns": returns, "shop": shop},
                                      "button": self.send_button})

    async def _request_send(self, summary: str = "", button: str = "", fields: dict | None = None,
                            recipient: str = ""):
        self.send_button = (button or "").strip()
        return await self._ask(summary or "The form is filled. Send it?", ["Send", "Don't send"], send=True,
                               extra={"button": self.send_button, "fields": dict(fields or {}),
                                      "recipient": (recipient or "").strip()})

    def _passes_once(self, act: str) -> bool:
        """After approval, exactly one click on the approved button passes; anything else irreversible stops."""
        if not self.allow_irreversible:
            return False
        b = (self.send_button or "").lower()
        if b and b not in act.lower():
            return False
        self.allow_irreversible = False
        return True

    async def _settle_approvals(self, held) -> None:
        """Safety net for calls the platform holds for approval: allowed only after the person's OK."""
        for req in held or []:
            r = req.model_dump() if hasattr(req, "model_dump") else req
            cid = ((r or {}).get("tool_req") or {}).get("id")
            if not cid or cid in self._decided:
                continue
            self._decided.add(cid)
            try:
                if self.allow_irreversible:
                    self.allow_irreversible = False      # one approval covers one action
                    await self._handle.approve(cid)
                else:
                    await self._handle.deny(cid, "Not approved by the person. Do not do this; carry on without it.")
            except Exception:
                pass

    async def _ask(self, question: str, options: list | None = None, send: bool = False, extra: dict | None = None):
        ev = {"kind": "ask", "question": _short(question, 240), "options": list(options or [])[:4]}
        if send:
            ev["send"] = True     # the agent is paused before a final send, not asking a question
            ev.update(extra or {})
        await self._q.put(ev)
        try:
            ans = await asyncio.wait_for(self._reply.get(), self.ask_wait)
        except asyncio.TimeoutError:
            ans = self.ask_timeout_reply
        await self._q.put({"kind": "step", "text": _short(f"Got the answer: {ans}")})
        return ans

    async def _run(self):
        started = None
        t0 = time.monotonic()
        await self._q.put({"kind": "step", "text": "Waiting for a free agent"})
        got_answer = False
        try:
            async def consume():
                nonlocal started, got_answer
                for _round in range(5):  # the stream also ends when a call is held for approval
                    async for ev in self._handle.stream(until="settled", timeout_seconds=self.max_seconds + QUEUE_WAIT):
                        e = ev.model_dump() if hasattr(ev, "model_dump") else dict(ev)
                        typ, d = e.get("type"), e.get("data") or {}
                        if hasattr(d, "model_dump"):
                            d = d.model_dump()
                        if isinstance(d, dict) and d.get("pending_approvals"):
                            await self._settle_approvals(d["pending_approvals"])
                        if started is None and typ in ("AgentStartedEvent", "AgentEvent"):
                            started = time.monotonic()
                            await self._q.put({"kind": "step", "text": "Agent started"})
                        if typ == "AgentEvent":
                            kind = d.get("kind")
                            if kind == "observation_event":
                                src = ((d.get("image") or {}).get("source")) if isinstance(d.get("image"), dict) else None
                                if isinstance(src, str) and src.startswith("http"):
                                    self.shots = (self.shots + [src])[-3:]
                            if kind == "policy_event":
                                self.steps += 1
                                act = _action_text(d)
                                if self.block_card_digits and _types_card_digits(d, self.card_digits_ok):
                                    await self._q.put({"kind": "error", "error":
                                                       "stopped: tried to type card digits instead of using the vault"})
                                    await self.cancel()
                                    return
                                if act:
                                    from app.core.guardrails import is_irreversible
                                    if is_irreversible(act, self.pack) and not self._passes_once(act):
                                        await self._q.put({"kind": "error", "error":
                                                           "stopped before an irreversible step: " + _short(act, 60)})
                                        await self.cancel()
                                        return
                                txt = _step_text(kind, d)
                                if txt:
                                    await self._q.put({"kind": "step", "text": txt})
                            elif kind == "answer_event":
                                got_answer = True
                                await self._q.put({"kind": "answer", "data": parse_answer(d.get("answer"))})
                                return
                            elif kind == "error_event":
                                msg = str(d.get("message") or d.get("error") or d.get("content") or "")
                                if len(msg) > 12:   # bare "Error" is the agent retrying a step; not worth a line
                                    await self._q.put({"kind": "step", "text": _short(f"Retrying: {msg}")})
                        elif typ in ("AgentErrorEvent",):
                            await self._q.put({"kind": "error", "error": _short(str(d.get("error") or d), 200)})
                            return
                    try:
                        status = await self._handle.status()
                        held = [r for r in (getattr(status, "pending_approvals", None) or [])
                                if r.tool_req.id not in self._decided]
                    except Exception:
                        held = []
                    if not held:
                        return
                    await self._settle_approvals(held)

            async def clock():
                while True:
                    await asyncio.sleep(2)
                    if started is None and time.monotonic() - t0 > QUEUE_WAIT:
                        return "queue"
                    if started is not None and time.monotonic() - started > self.max_seconds:
                        return "time"
                    if self.deadline is not None and time.monotonic() > self.deadline:
                        return "time" if started is not None else "queue"

            ct, cl = asyncio.create_task(consume()), asyncio.create_task(clock())
            done, pending = await asyncio.wait({ct, cl}, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            if cl in done and not got_answer:
                why = cl.result()
                # ask for whatever it has so far before giving up
                try:
                    await self._handle.force_answer()
                    ans = await asyncio.wait_for(self._final_answer(), 30)
                    if ans is not None:
                        await self._q.put({"kind": "answer", "data": parse_answer(ans)})
                        got_answer = True
                except Exception:
                    pass
                if not got_answer:
                    await self.cancel()
                    await self._q.put({"kind": "error", "error": "no free agent in time" if why == "queue"
                                       else f"ran out of time after {self.max_seconds}s"})
            elif ct in done and ct.exception() is not None:
                raise ct.exception()
            elif not got_answer and not self._done:
                ans = await self._stored_answer()
                if ans is not None:
                    await self._q.put({"kind": "answer", "data": parse_answer(ans)})
                else:
                    await self._q.put({"kind": "error", "error": "finished without an answer"})
        except Exception as exc:
            from app.core.events import scrub
            await self._q.put({"kind": "error", "error": _short(scrub(f"{type(exc).__name__}: {exc}"), 200)})
        finally:
            await self._q.put(None)

    async def _stored_answer(self):
        """The session's answer as the server keeps it; the stream can end before its answer event is read."""
        for _ in range(3):
            try:
                ch = await self._handle.changes(from_index=0)
                ans = getattr(ch, "answer", None) if ch is not None else None
                if ans is not None:
                    return ans.model_dump() if hasattr(ans, "model_dump") else ans
            except Exception:
                pass
            await asyncio.sleep(2)
        return None

    async def _final_answer(self):
        async for ev in self._handle.stream(until="settled", timeout_seconds=45):
            e = ev.model_dump() if hasattr(ev, "model_dump") else dict(ev)
            d = e.get("data") or {}
            if e.get("type") == "AgentEvent" and d.get("kind") == "answer_event":
                return d.get("answer")
        return None

    async def events(self):
        while True:
            ev = await self._q.get()
            if ev is None:
                return
            yield ev

    async def reply(self, text: str) -> None:
        await self._reply.put(text)

    async def cancel(self) -> None:
        self._done = True
        try:
            await self._handle.cancel()
        except Exception:
            pass
