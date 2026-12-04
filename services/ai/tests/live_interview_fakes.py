"""Stand-ins for the live interview tests: Rails, the LiveKit room and job, and a scripted model.

The scripted model is a LiveKit `LLM` that answers from a plan the test writes (say something, or
call a tool), so a real `AgentSession` runs the interviewer's tasks and tools in text mode with no
provider. It proves the wiring (tools, tasks, records), never language
understanding: its sentences are fixtures.
"""

import asyncio
import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from livekit import rtc
from livekit.agents import AgentSession
from livekit.agents.llm import LLM, ChatChunk, ChoiceDelta, FunctionToolCall, LLMStream
from livekit.agents.metrics import LLMModelUsage
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

from database.live_interview_inputs import LiveInterviewInputs
from live_interviews.client import (
    HeartbeatReply,
    LiveConnectionClaim,
    LiveConnectionEnded,
    RailsClientError,
    RailsTransportError,
)
from privacy.known_contact import KnownContact
from schemas.interview_setup import InterviewSetup

METADATA = '{"interview_session_id": "session", "live_connection_id": "live"}'
CLAIM = LiveConnectionClaim(interview_session_id="session", live_connection_id="live", user_id="owner", ai_task_id="task",
                            question_total=2, current_question_position=0, answer_cap=2, session_seconds_left=1_500)


def realtime_usage(input_audio_tokens):
    return LLMModelUsage(provider="api.openai.com", model="gpt-realtime-2.1-mini", input_tokens=input_audio_tokens,
                         input_audio_tokens=input_audio_tokens)


class FakeRails:
    """Rails' live callbacks: records each call; can lose (no answer), refuse or hold a call."""

    def __init__(self, claim=CLAIM, refuse=False):
        self.claim_result, self.refuse, self.calls, self.closed = claim, refuse, [], False
        self.refuse_finish = self.refuse_heartbeat = self.ended = False
        self.heartbeat_error = None
        self.lose, self.refuse_reports = {}, set()  # call name -> answers still to lose; names to refuse
        self.holds = {}  # call name -> an asyncio.Event the call waits for
        self.heartbeat_reply = HeartbeatReply(action="continue", session_seconds_left=1_400)

    async def claim(self, connection_id, *, room_name):
        self.calls.append(("claim", connection_id, room_name))
        if self.refuse:
            raise RailsClientError(409)
        return self.claim_result

    async def prompt_asked(self, connection_id, **values):
        self.calls.append(("prompt_asked", connection_id, values))
        await self._wait_if_held("prompt_asked")
        self._refuse_if_ended()
        self._lose_or_refuse("prompt_asked")
        position = values["question_position"]
        suffix = f"-{values['prompt_key']}" if values.get("prompt_key") else ""
        return {"message_id": f"{values['kind']}-{position}{suffix}", "question_position": position, "revision": 2}

    async def answer_finished(self, connection_id, **values):
        self.calls.append(("answer_finished", connection_id, values))
        self._refuse_if_ended()
        self._lose_or_refuse("answer_finished")
        return {"message_id": "answer", "question_position": 0, "accepted_answer_count": 1, "revision": 3}

    async def question_advanced(self, connection_id, **values):
        self.calls.append(("question_advanced", connection_id, values))
        self._refuse_if_ended()
        self._lose_or_refuse("question_advanced")
        return {"current_question_position": values["question_position"] + 1, "revision": 4}

    async def feedback_given(self, connection_id, **values):
        self.calls.append(("feedback_given", connection_id, values))
        self._refuse_if_ended()
        self._lose_or_refuse("feedback_given")
        return {"question_position": values["question_position"], "revision": 6}

    async def question_retried(self, connection_id, **values):
        self.calls.append(("question_retried", connection_id, values))
        self._refuse_if_ended()
        self._lose_or_refuse("question_retried")
        return {"question_position": values["question_position"], "retry_count": values["retry_number"], "revision": 7}

    async def heartbeat(self, connection_id, **values):
        self.calls.append(("heartbeat", connection_id, values))
        await self._wait_if_held("heartbeat")
        self._refuse_if_ended()
        if self.refuse_heartbeat:
            raise RailsTransportError("lost")
        if self.heartbeat_error:
            raise self.heartbeat_error
        return self.heartbeat_reply

    async def finish(self, connection_id, **values):
        self.calls.append(("finish", connection_id, values))
        self._refuse_if_ended()
        if self.refuse_finish:
            raise RailsClientError(409)
        return {"status": "completed", "end_reason": values["reason"], "revision": 5}

    async def aclose(self):
        self.closed = True

    async def _wait_if_held(self, name):
        if name in self.holds:
            await self.holds[name].wait()
        if self.closed:
            raise RailsTransportError("client closed")

    def _lose_or_refuse(self, name):
        if self.lose.get(name):
            self.lose[name] -= 1
            raise RailsTransportError("lost")
        if name in self.refuse_reports:
            raise RailsClientError(422, None)

    def _refuse_if_ended(self):
        if self.ended:
            raise LiveConnectionEnded(409, "connection_ended")

    def names(self, *wanted):
        """The calls made so far (only `wanted` ones when given), by name."""
        return [call[0] for call in self.calls if not wanted or call[0] in wanted]

    def bodies(self, name):
        return [call[2] for call in self.calls if call[0] == name]


class FakeParticipant:
    def __init__(self):
        self.attributes, self.rpc_methods = [], {}

    async def set_attributes(self, attributes):
        self.attributes.append(attributes)

    def register_rpc_method(self, method_name, handler):
        self.rpc_methods[method_name] = handler


class FakeRoom:
    name = ""

    def __init__(self, *, with_candidate=True):
        self.local_participant, self.handlers = FakeParticipant(), {}
        self.remote_participants = {"user-owner": candidate()} if with_candidate else {}

    def on(self, event, handler):
        self.handlers[event] = handler

    def emit(self, event, *arguments):
        self.handlers[event](*arguments)


def candidate(**attributes):
    return SimpleNamespace(identity="user-owner", kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD,
                           attributes=attributes)


class FakeContext:
    def __init__(self, room=None):
        self.job = SimpleNamespace(metadata=METADATA, room=SimpleNamespace(name="interview-session-room"))
        self.room = room or FakeRoom()
        self.connected, self.shutdown_callbacks, self.shutdown_reason = False, [], None

    async def connect(self):
        self.connected = True
        self.room.name = self.job.room.name

    def add_shutdown_callback(self, callback):
        self.shutdown_callbacks.append(callback)

    def shutdown(self, reason=""):
        self.shutdown_reason = reason


def fake_inputs(**ids):
    assert ids == {"interview_id": "session", "user_id": "owner", "connection_id": "live"}
    return LiveInterviewInputs(setup=InterviewSetup(question_count=5, interviewer="priya"),
                               questions=tuple(f"Prepared question {number}?" for number in range(1, 9)),
                               contact=KnownContact())


@dataclass
class Say:
    """The model speaks `text`."""

    text: str


@dataclass
class Call:
    """The model calls tool `name` with `arguments` (and may say `text` first)."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    text: str = ""


class ScriptedLLM(LLM):
    """A model that replies from a plan. A reply to a tool's output says "Okay."; any other reply takes the next
    planned step, or says "Mm-hm." when the plan is empty. Each request's tool choice and last
    instruction are kept in `requests`."""

    def __init__(self):
        super().__init__()
        self.plan: list[Say | Call | list[Call]] = []  # a list is several tool calls in one response
        self.requests: list[dict] = []
        self.unspoken_follow_ups = False  # a follow-up reply says nothing (cut off before a word)
        self.unspoken_feedback = False  # a feedback reply says nothing (cut off before a word)

    @property
    def model(self) -> str:
        return "scripted"

    def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, parallel_tool_calls=None,
             tool_choice=None, extra_kwargs=None) -> LLMStream:
        return ScriptedStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options,
                              tool_choice=tool_choice)

    def respond(self, chat_ctx, tool_choice) -> tuple[str, list[FunctionToolCall]]:
        last = chat_ctx.items[-1]
        said = [item.text_content for item in chat_ctx.items if item.type == "message" and item.role == "user"]
        self.requests.append({"tool_choice": tool_choice, "last": getattr(last, "text_content", None) or last.type,
                              "candidate_said": said})
        if last.type == "function_call_output":
            return ("Understood." if last.is_error else "Okay."), []
        if tool_choice == "none":  # a reply code asked for: an opening, a follow-up, feedback, a goodbye
            asked = getattr(last, "text_content", None) or ""
            if 'The follow-up: "' in asked:
                return ("" if self.unspoken_follow_ups else "So, " + asked.split('The follow-up: "')[1].rstrip('"')), []
            if "Quick feedback:" in asked:
                return ("" if self.unspoken_feedback else
                        "Quick feedback: clear example; name the result next time. Another go, or move on?"), []
            return "Here is the question: what did you build?", []
        if last.type == "message" and last.role in ("system", "developer"):
            return "Noted.", []
        step = self.plan.pop(0) if self.plan else Say("Mm-hm.")
        if isinstance(step, list):  # several tool calls in one response
            return "", [_tool_call(call.name, call.arguments) for call in step]
        if isinstance(step, Say):
            return step.text, []
        return step.text, [_tool_call(step.name, step.arguments)]


_calls = [0]


def _tool_call(name, arguments):
    _calls[0] += 1
    return FunctionToolCall(name=name, arguments=json.dumps(arguments), call_id=f"call_{_calls[0]}")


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


class TextSession(AgentSession):
    """A real AgentSession in text mode: it starts without a room, so no audio or LiveKit server.
    `failing_openings` makes that many question openings (`tool_choice="none"` replies) fail to
    start, as a closed or broken session would."""

    failing_openings = 0

    def generate_reply(self, **options):
        if options.get("tool_choice") == "none" and self.failing_openings:
            self.failing_openings -= 1
            raise RuntimeError("AgentSession isn't running")
        return super().generate_reply(**options)

    async def start(self, agent, *, room=None, record=False, room_options=None):
        return await super().start(agent)
