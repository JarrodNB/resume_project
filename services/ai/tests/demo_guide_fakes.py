"""Stand-ins for the demo guide tests: Rails, the LiveKit room and job, the visitor's browser and a scripted model.

The scripted model is a LiveKit `LLM` that answers from a plan the test writes (say something, or call
tools), so a real `AgentSession` runs the guide's tools in text mode with no provider. It proves the
wiring (tools, RPC payloads, Rails calls), never language understanding: its sentences are fixtures.
"""

import asyncio
import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from livekit import rtc
from livekit.agents.llm import LLM, ChatChunk, ChoiceDelta, FunctionToolCall, LLMStream
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

from demo_guide.client import (
    GuideClaim,
    GuideConnectionEnded,
    GuideHeartbeatReply,
    RailsClientError,
    RailsTransportError,
)

CONNECTION_ID = "guide-1"
METADATA = json.dumps({"demo_guide_connection_id": CONNECTION_ID})
ROOM_NAME = "demo-guide-guide-1-abc123"
VISITOR = "demo-visitor-7"
GOODBYE_TEXT = "Thanks for taking the tour. Goodbye!"


class FakeRails:
    """Rails' demo guide callbacks: records each call; can lose (no answer) or refuse calls."""

    def __init__(self, *, seconds_left=900, heartbeat_sequence=0, refuse_claim=False):
        self.seconds_left, self.heartbeat_sequence, self.refuse_claim = seconds_left, heartbeat_sequence, refuse_claim
        self.calls: list[tuple[str, str, dict]] = []
        self.closed = self.ended = False
        self.lose: dict[str, int] = {}  # call name -> answers still to lose
        self.errors: dict[str, list[Exception]] = {}  # call name -> errors to raise, in order
        self.heartbeat_reply = GuideHeartbeatReply(action="continue")

    async def claim(self, connection_id, *, room_name):
        self.calls.append(("claim", connection_id, {"room_name": room_name}))
        if self.refuse_claim:
            raise RailsClientError(409, "connection_closed")
        return GuideClaim(seconds_left=self.seconds_left, heartbeat_sequence=self.heartbeat_sequence)

    async def heartbeat(self, connection_id, **values):
        self._record("heartbeat", connection_id, values)
        return self.heartbeat_reply

    async def tour_stop(self, connection_id, **values):
        self._record("tour_stop", connection_id, values)
        return {}

    async def finish(self, connection_id, **values):
        self._record("finish", connection_id, values)
        return {}

    async def aclose(self):
        self.closed = True

    def _record(self, name, connection_id, values):
        self.calls.append((name, connection_id, values))
        if self.ended:
            raise GuideConnectionEnded(409, "connection_ended")
        if self.errors.get(name):
            raise self.errors[name].pop(0)
        if self.lose.get(name):
            self.lose[name] -= 1
            raise RailsTransportError("lost")

    def names(self, *wanted):
        return [call[0] for call in self.calls if not wanted or call[0] in wanted]

    def bodies(self, name):
        return [call[2] for call in self.calls if call[0] == name]


class FakeLocalParticipant:
    """The agent's own participant: records RPC calls to the visitor and answers them from a script, and
    keeps the RPC methods the agent registers for the visitor to call."""

    def __init__(self):
        self.rpc_calls: list[tuple[str, str, dict]] = []
        self.answers: list[Any] = []  # str answers or exceptions, used in order; then a default answer
        self.rpc_methods: dict[str, Any] = {}

    def register_rpc_method(self, method_name, handler):
        self.rpc_methods[method_name] = handler

    async def perform_rpc(self, *, destination_identity, method, payload, response_timeout=None):
        self.rpc_calls.append((destination_identity, method, json.loads(payload)))
        await asyncio.sleep(0)
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        if method == "guide.navigate":
            return json.dumps({"ok": True, "page": json.loads(payload)["page"]})
        if method == "guide.highlight":
            return json.dumps({"ok": True, "visible": True})
        return json.dumps({"ok": True, "page": "jobs", "jobTitles": ["Data Analyst"],
                           "description": "The saved jobs list, showing jobs-list. Saved jobs: Data Analyst."})


class FakeRoom:
    def __init__(self, *, with_visitor=True):
        self.name = ""
        self.local_participant, self.handlers = FakeLocalParticipant(), {}
        self.remote_participants = {VISITOR: visitor()} if with_visitor else {}

    def on(self, event, handler):
        self.handlers[event] = handler

    def emit(self, event, *arguments):
        self.handlers[event](*arguments)


def visitor(identity=VISITOR):
    return SimpleNamespace(identity=identity, kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD, attributes={})


class FakeContext:
    def __init__(self, room=None, metadata=METADATA):
        self.job = SimpleNamespace(metadata=metadata, room=SimpleNamespace(name=ROOM_NAME))
        self.room = room or FakeRoom()
        self.connected, self.shutdown_callbacks, self.shutdown_reason = False, [], None

    async def connect(self):
        self.connected = True
        self.room.name = self.job.room.name

    def add_shutdown_callback(self, callback):
        self.shutdown_callbacks.append(callback)

    def shutdown(self, reason=""):
        self.shutdown_reason = reason


@dataclass
class Say:
    text: str


@dataclass
class Call:
    """The model calls tool `name` with `arguments` (and may say `text` first)."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    text: str = ""


class ScriptedGuideLLM(LLM):
    """A model that replies from one ordered plan. Every reply that may call tools (a visitor turn, a
    reply after a tool's output, the opening) takes the next planned step, or says "Okay." when the
    plan is empty. A reply that may not call tools (the goodbye) says GOODBYE_TEXT. Each request's tool
    choice, item count and instructions are kept in `requests`."""

    def __init__(self):
        super().__init__()
        self.plan: list[Say | Call | list[Call]] = []
        self.requests: list[dict] = []

    @property
    def model(self) -> str:
        return "scripted"

    def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, parallel_tool_calls=None,
             tool_choice=None, extra_kwargs=None) -> LLMStream:
        return ScriptedStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options,
                              tool_choice=tool_choice)

    def respond(self, chat_ctx, tool_choice) -> tuple[str, list[FunctionToolCall]]:
        last = chat_ctx.items[-1]
        self.requests.append({"tool_choice": tool_choice, "items": len(chat_ctx.items),
                              "texts": [item.text_content for item in chat_ctx.items if item.type == "message"],
                              "last": getattr(last, "text_content", None) or last.type})
        if tool_choice == "none":
            return GOODBYE_TEXT, []
        if not self.plan:
            return "Okay.", []
        step = self.plan.pop(0)
        if isinstance(step, list):
            return "", [_tool_call(call.name, call.arguments) for call in step]
        if isinstance(step, Say):
            return step.text, []
        return step.text, [_tool_call(step.name, step.arguments)]


_calls = [0]


def _tool_call(name, arguments):
    _calls[0] += 1
    return FunctionToolCall(name=name, arguments=json.dumps(arguments), call_id=f"guide_call_{_calls[0]}")


class ScriptedStream(LLMStream):
    def __init__(self, llm, *, chat_ctx, tools, conn_options, tool_choice):
        super().__init__(llm, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options)
        self._scripted, self._tool_choice = llm, tool_choice

    async def _run(self) -> None:
        text, tool_calls = self._scripted.respond(self.chat_ctx, self._tool_choice)
        await asyncio.sleep(0)
        if text:
            self._event_ch.send_nowait(ChatChunk(id=str(id(self)), delta=ChoiceDelta(role="assistant", content=text)))
        if tool_calls:
            self._event_ch.send_nowait(ChatChunk(id=str(id(self)), delta=ChoiceDelta(role="assistant",
                                                                                     tool_calls=tool_calls)))


async def settle():
    for _ in range(60):
        await asyncio.sleep(0)
    await asyncio.sleep(0.05)
