"""Smoke-test the LiveKit adapter with fake LiveKit, Rails, decider and database stand-ins.

No LiveKit server, OpenAI or Rails is contacted: the session, room, clients and turn decider are fakes.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from livekit import rtc
from livekit.agents import (
    AgentStateChangedEvent,
    CloseEvent,
    ConversationItemAddedEvent,
    StopResponse,
    UserStateChangedEvent,
    inference,
    llm,
)
from livekit.agents.metrics import LLMModelUsage
from livekit.agents.voice.events import CloseReason
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai.usage import RunUsage

import live_interviews.agent as live_agent
import live_interviews.controller as live_controller
from database.live_interview_inputs import LiveInterviewInputs
from live_interviews.agent import (
    LiveDispatch,
    LiveInterviewRunner,
    agent_session_options,
    endpointing,
    live_vad,
    realtime_model_options,
    run_live_interview,
)
from live_interviews.client import (
    HeartbeatReply,
    LiveConnectionClaim,
    LiveConnectionEnded,
    RailsClientError,
    RailsTransportError,
)
from live_interviews.settings import AGENT_NAME, PERSONA_VOICES
from privacy.known_contact import KnownContact
from prompts.live_interviewer_instructions import LIVE_INTERVIEWER_PROMPT_VERSION
from schemas.interview_setup import InterviewSetup
from schemas.live_turn_decision import LiveTurnDecision
from telemetry.privacy import ContactSpanProcessor

METADATA = '{"interview_session_id": "session", "live_connection_id": "live"}'
CLAIM = LiveConnectionClaim(interview_session_id="session", live_connection_id="live", user_id="owner", ai_task_id="task",
                            question_total=2, current_question_position=0, answer_cap=2, session_seconds_left=1_500)


class FakeParticipant:
    def __init__(self):
        self.attributes, self.rpc_methods, self.fail_next = [], {}, False
        self.hold: asyncio.Event | None = None

    async def set_attributes(self, attributes):
        if self.hold is not None:  # LiveKit is slow to answer: this publish waits until released
            await self.hold.wait()
        if self.fail_next:
            self.fail_next = False
            raise ConnectionError("room unavailable")
        self.attributes.append(attributes)

    def register_rpc_method(self, method_name, handler):
        self.rpc_methods[method_name] = handler


class FakeRoom:
    name = ""  # LiveKit fills the room's name only once the agent has joined

    def __init__(self):
        self.local_participant, self.handlers = FakeParticipant(), {}
        self.remote_participants = {"user-owner": candidate()}

    def on(self, event, handler):
        self.handlers[event] = handler

    def emit(self, event, *arguments):
        self.handlers[event](*arguments)


def candidate(**attributes):
    return SimpleNamespace(identity="user-owner", kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD,
                           attributes=attributes)


class FakeJob:
    metadata = METADATA
    room = SimpleNamespace(name="interview-session-room")  # the dispatched room, known before joining


class FakeContext:
    def __init__(self):
        self.job, self.room = FakeJob(), FakeRoom()
        self.connected, self.shutdown_callbacks, self.shutdown_reason = False, [], None

    async def connect(self):
        self.connected = True
        self.room.name = self.job.room.name

    def add_shutdown_callback(self, callback):
        self.shutdown_callbacks.append(callback)

    def shutdown(self, reason=""):
        self.shutdown_reason = reason


class FakeSpeechHandle:
    def __init__(self):
        self.callbacks, self.chat_items, self.finished, self.interrupts = [], [], False, []
        self.cut_off = False  # LiveKit's SpeechHandle.interrupted, set however the speech was stopped

    def done(self):
        return self.finished

    @property
    def interrupted(self):
        return self.cut_off or bool(self.interrupts)

    def add_done_callback(self, callback):
        self.callbacks.append(callback)

    def finish(self):
        if self.finished:
            return
        self.finished = True
        for callback in self.callbacks:
            callback(self)

    def interrupt(self, *, force=False, source="programmatic"):
        """The adapter cuts its own speeches off forced (the closing can't be interrupted otherwise)."""
        assert force
        self.interrupts.append(source)
        return self


class FakeAgentInput:
    """AgentSession.input: records each time the candidate's microphone is passed on or held back."""

    def __init__(self):
        self.audio_enabled_calls = []

    def set_audio_enabled(self, enabled):
        self.audio_enabled_calls.append(enabled)


class FakeRealtimeConversation:
    """The realtime model's conversation as LiveKit's Agent exposes it: `realtime_llm_session.chat_ctx`
    (LiveKit's copy of OpenAI's conversation) and `update_chat_ctx`, which here simply makes the
    conversation the one given, as LiveKit's sync with OpenAI does."""

    def __init__(self):
        self.items, self.updates, self.fail_next = [], [], False
        self.audio_clears = 0  # RealtimeSession.clear_audio: the unheard input audio was dropped
        self.realtime_llm_session = self

    def clear_audio(self):
        self.audio_clears += 1

    @property
    def chat_ctx(self):
        return llm.ChatContext(list(self.items))

    async def update_chat_ctx(self, chat_ctx, *, exclude_invalid_function_calls=True):
        if self.fail_next:
            self.fail_next = False
            raise llm.RealtimeError("update_chat_ctx timed out.")
        self.updates.append(([item.id for item in chat_ctx.items], exclude_invalid_function_calls))
        self.items = list(chat_ctx.items)

    def texts(self):
        return [item.text_content if item.type == "message" else item.type for item in self.items]


class FakeSession:
    def __init__(self):
        self.handlers, self.replies, self.started, self.agent, self.interrupted = {}, [], None, None, 0
        self.handles, self.model_usage, self.closed = [], [], False
        self.reply_options = []  # each generate_reply's user_input, tool_choice and allow_interruptions
        self.current_speech = None  # the SpeechHandle playing now, as LiveKit's AgentSession.current_speech
        self.endpointing_updates = []  # each AgentSession.update_options(endpointing_opts=...)
        self.input = FakeAgentInput()
        self.current_agent = FakeRealtimeConversation()  # AgentSession.current_agent, for its conversation

    @property
    def usage(self):
        return SimpleNamespace(model_usage=list(self.model_usage))

    def on(self, event, handler):
        self.handlers[event] = handler

    async def start(self, agent, *, room, record, room_options):
        self.agent = agent
        self.started = {"instructions": agent.instructions, "room": room, "record": record,
                        "close_on_disconnect": room_options.close_on_disconnect,
                        "text_input": room_options.text_input}

    def update_options(self, *, endpointing_opts):
        self.endpointing_updates.append(endpointing_opts)

    def interrupt(self, *, force=False):
        if self.closed:
            raise RuntimeError("AgentSession isn't running")
        assert force  # forced, so a closing (the one turn the candidate can't cut off) stops too
        self.interrupted += 1

    def generate_reply(self, *, instructions, tool_choice, allow_interruptions, user_input=None):
        """Every reply is one the controller asked for, with instructions and no tools. Like LiveKit,
        a `user_input` joins the conversation as a user message and is announced later, from inside
        the reply's own speech task, never during this call."""
        if self.closed:
            raise RuntimeError("AgentSession isn't running")
        self.replies.append(instructions)
        self.reply_options.append({"user_input": user_input, "tool_choice": tool_choice,
                                   "allow_interruptions": allow_interruptions})
        self.handles.append(FakeSpeechHandle())
        if user_input is not None:
            asyncio.get_running_loop().call_soon(self._add_user_input, user_input)
        return self.handles[-1]

    def _add_user_input(self, text):
        item = llm.ChatMessage(role="user", content=[text])
        self.current_agent.items.append(item)
        self.handlers["conversation_item_added"](ConversationItemAddedEvent(item=item))

    def emit_item(self, role, text, speech=None, *, interrupted=False, ends=True):
        """Announce a final message. An interviewer message belongs to the last reply we asked for
        unless `speech` names another one, and its speech then ends (as LiveKit marks a speech done
        right after its last message) unless `ends` is False: more messages of it are coming."""
        item = llm.ChatMessage(role=role, content=[text], interrupted=interrupted)
        if role == "assistant" and speech is None and self.handles:
            speech = self.handles[-1]
        if speech is not None:  # LiveKit records the item on its speech just before announcing it
            speech.chat_items.append(item)
        self.current_agent.items.append(item)  # OpenAI's conversation has it too
        self.handlers["conversation_item_added"](ConversationItemAddedEvent(item=item))
        if role == "assistant" and speech is not None:
            speech.cut_off = speech.cut_off or interrupted
            if ends:
                speech.finish()

    def close(self, reason=CloseReason.ERROR):
        """LiveKit closes the session on its own (as `AgentSession._on_error` does on an
        unrecoverable realtime error): later speech calls raise, then "close" is emitted."""
        self.closed = True
        self.handlers["close"](CloseEvent(reason=reason))

    def state(self, old, new):
        self.handlers["agent_state_changed"](AgentStateChangedEvent(old_state=old, new_state=new))


class FakeRails:
    def __init__(self, claim=CLAIM, refuse=False):
        self.claim_result, self.refuse, self.calls, self.closed = claim, refuse, [], False
        self.refuse_finish = self.refuse_heartbeat = self.ended = False
        self.heartbeat_error = None
        self.lose, self.refuse_reports = {}, set()  # call name -> answers still to lose; names to refuse
        self.holds = {}  # call name -> an asyncio.Event the call waits for (Rails is slow or never answers)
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
        return {"message_id": f"{values['kind']}-{position}", "question_position": position, "revision": 2}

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
        if self.closed:  # the HTTP client was closed while this call waited
            raise RailsTransportError("client closed")

    def _lose_or_refuse(self, name):
        if self.lose.get(name):
            self.lose[name] -= 1
            raise RailsTransportError("lost")  # Rails may or may not have saved it
        if name in self.refuse_reports:
            raise RailsClientError(422, None)  # a definite no: stale

    def _refuse_if_ended(self):
        if self.ended:  # recovery or the owner ended the connection
            raise LiveConnectionEnded(409, "connection_ended")


class FakeDecider:
    """The turn decider: answers each decision with the next planned intent ("other" once the plan
    runs out), records each input, and reports a fixed usage per run. A planned exception is
    raised instead, and a planned `asyncio.Event` is waited for first (a slow decider)."""

    USAGE = RunUsage(input_tokens=2_000, output_tokens=60)

    def __init__(self):
        self.plans, self.contexts = [], []

    def plan(self, intent, follow_up=None):
        self.plans.append(LiveTurnDecision(intent=intent, follow_up=follow_up))

    async def __call__(self, context_text):
        self.contexts.append(context_text)
        planned = self.plans.pop(0) if self.plans else LiveTurnDecision(intent="other")
        if isinstance(planned, asyncio.Event):
            await planned.wait()
            planned = LiveTurnDecision(intent="answer_done")
        if isinstance(planned, Exception):
            raise planned
        return SimpleNamespace(output=planned, usage=self.USAGE)


def fake_inputs(**ids):
    assert ids == {"interview_id": "session", "user_id": "owner", "connection_id": "live"}
    return LiveInterviewInputs(setup=InterviewSetup(question_count=5, interviewer="priya"),
                               questions=tuple(f"Prepared question {number}?" for number in range(1, 9)),
                               contact=KnownContact())


async def settle():
    """Let callbacks, decisions, the clock and the Rails delivery task run."""
    for _ in range(40):
        await asyncio.sleep(0)


def run_interview(rails, sessions, **options):
    ctx = FakeContext()
    ctx.decider = options.pop("decide_turn", None) or FakeDecider()

    def make_session(persona):
        session = FakeSession()
        sessions.append((persona, session))
        return session

    async def go():
        await run_live_interview(ctx, rails=rails, read_inputs=fake_inputs, make_session=make_session,
                                 decide_turn=ctx.decider, **options)
        await settle()
        return ctx

    return ctx, go


def runner_of(session) -> LiveInterviewRunner:
    return session.handlers["conversation_item_added"].__self__


def shown_seq(ctx):
    """The room state counter the browser shows now (the agent's latest `cd.state_seq`)."""
    return int(ctx.room.local_participant.attributes[-1]["cd.state_seq"])


def phase(ctx):
    return ctx.room.local_participant.attributes[-1]["cd.phase"]


def rpc(option, state_seq=None):
    """An `interview.choose` call; a button echoes the room state counter it was shown with."""
    payload = {"option": option}
    if state_seq is not None:
        payload |= {"state_seq": state_seq}
    return SimpleNamespace(request_id="r", caller_identity="user-owner", payload=json.dumps(payload),
                           response_timeout=5.0, method="interview.choose")


async def spoken_reply(session, text):
    """The model speaks the turn it was last asked for, and that speech finishes."""
    session.emit_item("assistant", text)
    session.handles[-1].finish()
    await settle()


def candidate_starts_speaking(session):
    """LiveKit's VAD heard the candidate start speaking."""
    session.handlers["user_state_changed"](UserStateChangedEvent(old_state="listening", new_state="speaking"))


def candidate_stops_speaking(session):
    """LiveKit's VAD heard the candidate go quiet; the turn ends only once LiveKit ends it."""
    session.handlers["user_state_changed"](UserStateChangedEvent(old_state="speaking", new_state="listening"))


async def candidate_turn_ends(session):
    """LiveKit ended the candidate's turn (their silence length passed) and committed its audio: it
    calls the agent's `on_user_turn_completed`, which must stop LiveKit's own reply."""
    with pytest.raises(StopResponse):
        await session.agent.on_user_turn_completed(llm.ChatContext.empty(), llm.ChatMessage(role="user", content=[]))
    await settle()


async def candidate_turn(session, text):
    """The candidate speaks one turn; its final transcript arrives once LiveKit has ended the turn."""
    candidate_starts_speaking(session)
    candidate_stops_speaking(session)
    await candidate_turn_ends(session)
    session.emit_item("user", text)
    await settle()


def test_claims_loads_instructions_greets_and_reports_the_spoken_opening():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        persona, session = sessions[0]
        assert persona == "priya"
        assert session.started["record"] is False and session.started["room"] is ctx.room
        assert session.started["close_on_disconnect"] is False  # a dropped candidate can come back
        assert session.started["text_input"] is False  # voice only: typed room text never reaches the model
        # The session instructions hold no questions: each one comes with the turn that asks it.
        assert "Prepared question" not in session.started["instructions"]
        assert "question 1" in session.replies[0].lower() and "Prepared question 1?" in session.replies[0]
        assert "Prepared question 2?" not in session.replies[0]
        assert ctx.room.local_participant.attributes[0] == {
            "cd.question_position": "0", "cd.question_total": "2", "cd.phase": "asking", "cd.state_seq": "1",
            "cd.menu_offered": "false", "cd.seconds_left": "1500", "cd.time_warning": "false",
            "cd.answer_heard": "false"}
        session.emit_item("assistant", "Welcome. First, tell me about a project.")
        await settle()
        session.emit_item("assistant", "Take your time.")  # same speech, but the prompt was already saved
        await settle()

    asyncio.run(scenario())
    assert ctx.connected
    assert rails.calls == [
        ("claim", "live", "interview-session-room"),
        ("prompt_asked", "live", {"question_position": 0, "kind": "opening",
                                  "text": "Welcome. First, tell me about a project."}),
    ]
    assert phase(ctx) == "answering"


def test_decisions_and_candidate_speech_drive_rails_through_a_whole_interview():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)
    decider = ctx.decider

    async def scenario():
        await go()
        session = sessions[0][1]
        assert session.agent.tools == []  # the interviewer has no tools: the controller leads
        await spoken_reply(session, "Tell me about a project.")
        decider.plan("answer_done", follow_up="What changed for the team?")
        await candidate_turn(session, "I rebuilt the scheduler.")
        assert "What changed for the team?" in session.replies[-1]
        await spoken_reply(session, "Nice. What changed for the team?")
        decider.plan("answer_done", follow_up="Anything else?")  # the cap of 2 is reached
        await candidate_turn(session, "Fewer failed runs.")
        assert "Quick feedback:" in session.replies[-1] and "move on" in session.replies[-1]
        await spoken_reply(session, "Quick feedback: clear story. Lead with the result.")
        assert phase(ctx) == "menu"
        decider.plan("asks_interviewer")  # a question at the menu moves nothing
        await candidate_turn(session, "What do you mean by leading with it?")
        await spoken_reply(session, "Say the outcome first. Try again, or move on?")
        decider.plan("choose_retry")
        await candidate_turn(session, "Let me try that again.")
        await spoken_reply(session, "Let's try again: tell me about a project.")
        decider.plan("answer_done")
        await candidate_turn(session, "A sharper answer.")
        await spoken_reply(session, "Quick feedback: much sharper.")
        decider.plan("choose_next")
        await candidate_turn(session, "Move on.")
        await spoken_reply(session, "Next question: how do you handle conflict?")
        decider.plan("wants_skip")
        await candidate_turn(session, "Can we skip this one?")
        assert "thank" in session.replies[-1].lower()
        await spoken_reply(session, "Thank you, goodbye!")

    asyncio.run(scenario())
    session = sessions[0][1]
    assert all(options["tool_choice"] == "none" for options in session.reply_options)
    assert len(decider.contexts) == 7
    assert rails.calls[1:] == [
        ("prompt_asked", "live", {"question_position": 0, "kind": "opening", "text": "Tell me about a project."}),
        ("answer_finished", "live", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."}),
        ("prompt_asked", "live", {"question_position": 0, "kind": "follow_up",
                                  "text": "Nice. What changed for the team?", "prompt_key": "q0-r0-f1"}),
        ("answer_finished", "live", {"prompt_message_id": "follow_up-0", "transcript": "Fewer failed runs."}),
        ("feedback_given", "live", {"question_position": 0, "text": "Quick feedback: clear story. Lead with the result."}),
        ("question_retried", "live", {"question_position": 0, "retry_number": 1}),
        ("prompt_asked", "live", {"question_position": 0, "kind": "opening",
                                  "text": "Let's try again: tell me about a project."}),
        ("answer_finished", "live", {"prompt_message_id": "opening-0", "transcript": "A sharper answer."}),
        ("feedback_given", "live", {"question_position": 0, "text": "Quick feedback: much sharper."}),
        ("question_advanced", "live", {"question_position": 0}),
        ("prompt_asked", "live", {"question_position": 1, "kind": "opening",
                                  "text": "Next question: how do you handle conflict?"}),
        ("question_advanced", "live", {"question_position": 1}),
        ("heartbeat", "live", {"sequence": 1, "billed_seconds_delta": 0, "usage": [
            {"model": "gpt-6-luna", "input_tokens": 14_000, "cached_input_tokens": 0, "output_tokens": 420,
             "cost_microdollars": 1_610}]}),
        ("finish", "live", {"reason": "completed", "final_sequence": 1}),
    ]
    assert phase(ctx) == "ended" and ctx.shutdown_reason


def test_a_slow_decider_runs_off_the_lock_so_room_choices_and_the_clock_go_on():
    rails, sessions = FakeRails(), []
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)
    slow = asyncio.Event()

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plans.append(slow)
        await candidate_turn(session, "I rebuilt the scheduler.")
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        assert await asyncio.wait_for(choose(rpc("feedback", shown_seq(ctx))), 1) == "accepted"
        assert "answer so far" in session.replies[-1]
        slow.set()  # the decision for the old turn comes back after the press moved on: ignored
        await settle()
        assert "answer so far" in session.replies[-1]

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls].count("answer_finished") == 1


@pytest.mark.parametrize("failure", ["error", "timeout"])
def test_a_decider_error_or_timeout_takes_the_controllers_fallback_step(failure, caplog):
    rails, sessions = FakeRails(), []
    decider = FakeDecider()
    if failure == "error":
        decider.plans.append(RuntimeError("provider down"))
    else:
        decider.plans.append(asyncio.Event())  # never set
    _ctx, go = run_interview(rails, sessions, decide_turn=decider)

    async def scenario():
        await go()
        session = sessions[0][1]
        runner_of(session)._decide_timeout_seconds = 0.01
        await spoken_reply(session, "Tell me about a project.")
        long_answer = ("I rebuilt the lab scheduler so every run is checked before it starts, and the team saw far "
                       "fewer failed runs every week.")
        await candidate_turn(session, long_answer)
        replies = len(session.replies)
        await asyncio.sleep(0.05)
        await settle()
        # Right after a turn the candidate may only have paused: they go on, and nothing is said
        # over them (the silence watchdog asks again once they stay quiet).
        assert len(session.replies) == replies

    asyncio.run(scenario())
    assert not any(call[0] == "answer_finished" for call in rails.calls)
    assert "Live turn decision failed" in caplog.text and "scheduler" not in caplog.text


def test_each_requested_turn_is_tagged_with_its_purpose_and_a_started_turn_is_reported():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        runner = runner_of(session)
        heard = []
        handle = runner._controller.handle

        def recording(event):
            if isinstance(event, live_controller.InterviewerTurnStarted | live_controller.InterviewerTurnFinished):
                heard.append(event)
            return handle(event)
        runner._controller.handle = recording
        session.current_speech = session.handles[-1]
        session.state("listening", "speaking")
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("asks_interviewer")
        await candidate_turn(session, "Is this about work only?")
        session.emit_item("assistant", "Any project counts.")
        await settle()
        session.emit_item("assistant", "Words on no speech of ours.", speech=FakeSpeechHandle())
        await settle()
        assert [(type(event).__name__, event.purpose) for event in heard] == [
            ("InterviewerTurnStarted", "prompt_opening"), ("InterviewerTurnFinished", "prompt_opening"),
            ("InterviewerTurnFinished", "chatter"), ("InterviewerTurnFinished", None)]

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "prompt_asked"]  # chatter is never saved


def test_menu_buttons_interrupt_and_have_the_interviewer_speak_the_choice():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        await spoken_reply(session, "Tell me about a project.")
        await candidate_turn(session, "I rebuilt the scheduler.")
        assert await choose(rpc("feedback", shown_seq(ctx))) == "accepted"
        assert session.interrupted == 1 and "answer so far" in session.replies[-1]
        await spoken_reply(session, "Quick feedback: good start.")
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "That's my answer.")
        await spoken_reply(session, "Quick feedback: clear.")
        with pytest.raises(rtc.RpcError):  # after feedback the only buttons are Try again and Move on
            await choose(rpc("hint", shown_seq(ctx)))
        assert await choose(rpc("next", shown_seq(ctx))) == "accepted"
        assert "question 2" in session.replies[-1].lower()

    asyncio.run(scenario())
    assert ("question_advanced", "live", {"question_position": 0}) in rails.calls


def test_words_cut_off_by_a_room_choice_never_count_as_the_turn_the_choice_asked_for():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        await spoken_reply(session, "Tell me about a project.")
        await candidate_turn(session, "I rebuilt the scheduler.")
        chatter = session.current_speech = FakeSpeechHandle()  # the interviewer is mid-sentence
        assert await choose(rpc("feedback", shown_seq(ctx))) == "accepted"
        session.current_speech = None
        # LiveKit adds the cut-off message only after its playout task ends, after the choice ran.
        session.emit_item("assistant", "Mm, and what happened", speech=chatter)
        await settle()
        await spoken_reply(session, "Quick feedback: good start.")

    asyncio.run(scenario())
    assert [call for call in rails.calls if call[0] == "feedback_given"] == [
        ("feedback_given", "live", {"question_position": 0, "text": "Quick feedback: good start."})]


def test_a_stale_room_button_neither_moves_the_interview_nor_cuts_off_the_interviewer():
    """The candidate said "move on" and clicked Move on: the voice got there first. The click,
    for question 1's menu, is ignored without skipping question 2 or silencing its asking."""
    rails, sessions = FakeRails(claim=CLAIM.model_copy(update={"question_total": 3})), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "I rebuilt the scheduler.")
        await spoken_reply(session, "Quick feedback: clear.")
        menu = shown_seq(ctx)
        ctx.decider.plan("choose_next")
        await candidate_turn(session, "Move on.")
        session.current_speech = session.handles[-1]  # question 2 is being asked
        replies = len(session.replies)
        assert await choose(rpc("next", menu)) == "ignored"
        assert session.interrupted == 0 and len(session.replies) == replies
        session.current_speech = None
        await spoken_reply(session, "Tell me about a conflict.")

    asyncio.run(scenario())
    assert [call for call in rails.calls if call[0] == "question_advanced"] == [
        ("question_advanced", "live", {"question_position": 0})]
    assert ("prompt_asked", "live", {"question_position": 1, "kind": "opening",
                                     "text": "Tell me about a conflict."}) in rails.calls


def test_move_on_while_the_feedback_is_spoken_on_the_last_question_still_says_goodbye():
    rails, sessions = FakeRails(claim=CLAIM.model_copy(update={"question_total": 1})), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "I rebuilt the scheduler.")
        await spoken_reply(session, "Quick feedback: clear story.")
        menu = session.current_speech = FakeSpeechHandle()  # something is still playing
        assert await choose(rpc("next", shown_seq(ctx))) == "accepted"
        session.current_speech = None
        session.emit_item("assistant", "You can retry, or", speech=menu)
        await settle()
        assert not any(call[0] == "finish" for call in rails.calls)  # the goodbye is still to come
        assert phase(ctx) == "closing"
        await spoken_reply(session, "Thank you. Goodbye!")

    asyncio.run(scenario())
    assert rails.calls[-1] == ("finish", "live", {"reason": "completed", "final_sequence": 1})
    assert ctx.shutdown_reason


def test_the_clock_nudges_a_long_answer_once():
    rails, sessions = FakeRails(), []
    now = [0.0]
    _ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        replies = len(session.replies)
        now[0] = 300.0
        await settle()
        assert len(session.replies) == replies + 1 and "wrap" in session.replies[-1].lower()

    asyncio.run(scenario())


def test_the_end_option_finishes_for_the_candidate_and_unknown_options_are_errors():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        with pytest.raises(rtc.RpcError):
            await choose(rpc("dance"))
        with pytest.raises(rtc.RpcError):
            await choose(rpc(["retry"]))
        with pytest.raises(rtc.RpcError):
            await choose(SimpleNamespace(payload="not json"))
        with pytest.raises(rtc.RpcError):  # a button echoes the room state it was shown with
            await choose(rpc("retry"))
        with pytest.raises(rtc.RpcError):
            await choose(rpc("retry", True))
        assert await choose(rpc("end")) == "ended"
        assert sessions[0][1].interrupted == 1
        await settle()  # leaving waits for the last room state to be published

    asyncio.run(scenario())
    assert rails.calls[-1] == ("finish", "live", {"reason": "ended_by_candidate", "final_sequence": 1})
    assert ctx.shutdown_reason


def test_a_refused_finish_is_an_rpc_error_so_the_browser_finishes_through_rails():
    rails, sessions = FakeRails(), []
    rails.refuse_finish = True
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        with pytest.raises(rtc.RpcError):
            await ctx.room.local_participant.rpc_methods["interview.choose"](rpc("end"))

    asyncio.run(scenario())


def test_a_refused_claim_ends_the_job_without_joining_the_room_or_starting_a_session():
    rails, sessions = FakeRails(refuse=True), []
    ctx, go = run_interview(rails, sessions)
    asyncio.run(go())
    assert sessions == [] and ctx.shutdown_reason and not ctx.connected
    assert rails.calls == [("claim", "live", "interview-session-room")]


def test_the_agent_joins_the_room_only_after_the_claim_and_inputs_are_read():
    rails, ctx = FakeRails(), FakeContext()
    seen = []

    def read_inputs(**ids):
        seen.append(ctx.connected)
        return fake_inputs(**ids)

    async def scenario():
        await run_live_interview(ctx, rails=rails, read_inputs=read_inputs, make_session=lambda persona: FakeSession(),
                                 decide_turn=FakeDecider())
        await settle()

    asyncio.run(scenario())
    assert seen == [False] and ctx.connected


def test_a_failure_after_the_claim_finishes_the_connection_as_failed_before_leaving():
    """The browser would otherwise wait in a room no interviewer ever joins."""
    def unreadable(**ids):
        raise ValueError("inputs changed")

    def broken_session(persona):
        session = FakeSession()

        async def start(*args, **kwargs):
            raise RuntimeError("realtime model unavailable")
        session.start = start
        return session

    for read_inputs, make_session, joined in ((unreadable, lambda persona: FakeSession(), False),
                                              (fake_inputs, broken_session, True)):
        rails, ctx = FakeRails(), FakeContext()
        asyncio.run(run_live_interview(ctx, rails=rails, read_inputs=read_inputs, make_session=make_session,
                                       decide_turn=FakeDecider()))
        assert ctx.connected is joined and ctx.shutdown_reason
        assert rails.calls == [("claim", "live", "interview-session-room"),
                               ("finish", "live", {"reason": "failed", "final_sequence": None})]  # no heartbeat was sent


def test_a_failed_start_finish_rails_answers_with_a_503_is_sent_again(monkeypatch):
    """Rails' 503 means "rolled back, send it again"; a lost finish would leave a silent room until recovery."""
    monkeypatch.setattr("live_interviews.agent.SERVER_ERROR_DELAYS", (0, 0))
    rails, ctx = FakeRails(), FakeContext()
    busy = [2]
    real_finish = rails.finish

    async def finish(connection_id, **values):
        if busy[0]:
            busy[0] -= 1
            rails.calls.append(("finish", connection_id, values))
            raise RailsClientError(503, None)
        return await real_finish(connection_id, **values)

    rails.finish = finish

    def unreadable(**ids):
        raise ValueError("inputs changed")

    asyncio.run(run_live_interview(ctx, rails=rails, read_inputs=unreadable, make_session=lambda persona: FakeSession()))
    assert rails.calls == [("claim", "live", "interview-session-room")] + [("finish", "live", {"reason": "failed", "final_sequence": None})] * 3


def test_dispatch_metadata_holds_only_the_two_ids():
    assert LiveDispatch.model_validate_json(METADATA) == LiveDispatch(interview_session_id="session",
                                                                       live_connection_id="live")
    with pytest.raises(ValueError):
        LiveDispatch.model_validate_json('{"interview_session_id": "s", "live_connection_id": "l", "text": "x"}')


def test_realtime_options_use_the_persona_voice_no_server_turn_detection_and_transcription():
    options = realtime_model_options("daniel")
    assert options["model"] == "gpt-realtime-2.1-mini"
    assert options["voice"] == "cedar"
    # OpenAI never ends a turn, replies or cancels the interviewer on sound: LiveKit takes the turns.
    assert options["turn_detection"] is None
    assert options["input_audio_noise_reduction"].type == "far_field"
    assert options["input_audio_transcription"].model == "gpt-transcribe"
    # Interviews are in English; without the language, noise right after a turn came back as "谢谢。".
    assert options["input_audio_transcription"].language == "en"
    assert PERSONA_VOICES == {"maya": "marin", "daniel": "cedar", "priya": "shimmer"}
    # Rails dispatches this exact name (services/api/spec/services/interviews/join_live_service_spec.rb).
    assert AGENT_NAME == "careerdrafter-live-interviewer"


def test_session_options_take_client_side_turns_with_adaptive_interruptions_and_the_silence_length():
    vad = live_vad()
    assert isinstance(vad, inference.VAD) and vad.model == "silero"  # bundled with LiveKit: nothing to download
    assert agent_session_options(vad) == {"vad": vad, "turn_handling": {
        # VAD turns, not LiveKit's turn-detector model, so the candidate's silence length keeps its meaning;
        # Normal (2.5 seconds) until their own setting arrives.
        "turn_detection": "vad",
        "endpointing": {"mode": "fixed", "min_delay": 2.5, "max_delay": 2.5},
        # Sound pauses the interviewer; with no real turn after it, it resumes 2 seconds later.
        # Adaptive tells a listener's "mm-hm" from a cut-in.
        "interruption": {"mode": "adaptive", "min_duration": 0.5, "resume_false_interruption": True,
                         "false_interruption_timeout": 2.0},
    }}
    assert endpointing(1_500) == {"mode": "fixed", "min_delay": 1.5, "max_delay": 1.5}


def livekit_activity(monkeypatch, *, cloud_keys=True):
    """A real LiveKit AgentSession and AgentActivity built from our options (no network: nothing is
    started), to check how LiveKit 1.9 resolves them."""
    from livekit.agents import AgentSession
    from livekit.agents.voice.agent_activity import AgentActivity
    from livekit.plugins import openai

    for name in ("LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "LIVEKIT_INFERENCE_API_KEY", "LIVEKIT_INFERENCE_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    if cloud_keys:
        monkeypatch.setenv("LIVEKIT_API_KEY", "key")
        monkeypatch.setenv("LIVEKIT_API_SECRET", "s" * 32)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    model = openai.realtime.RealtimeModel(**realtime_model_options("maya"))
    session = AgentSession(llm=model, **agent_session_options(live_vad()))
    agent = live_agent.LiveInterviewerAgent(instructions="Interview.")
    return session, AgentActivity(agent, session)


def test_livekit_takes_the_turns_with_adaptive_interruption_and_falls_back_to_vad_without_failing(monkeypatch):
    async def scenario():
        session, activity = livekit_activity(monkeypatch)
        assert activity._rt_turn_detection_enabled is False  # OpenAI's server turn detection is off
        assert activity._turn_detection == "vad" and activity.allow_interruptions
        assert isinstance(activity._interruption_detector, inference.AdaptiveInterruptionDetector)
        # The adaptive model failing mid-interview (quota used up, a local LiveKit server) falls back
        # to VAD interruption; the session is not closed.
        activity._on_error(inference.InterruptionDetectionError(label="adaptive", error=RuntimeError("429"),
                                                                recoverable=False))
        assert activity.interruption_enabled is False and session._closing_task is None
        # Without LiveKit Cloud keys there is no adaptive model at all: VAD interruption, no error.
        _session, activity = livekit_activity(monkeypatch, cloud_keys=False)
        assert activity._interruption_detector is None and activity._turn_detection == "vad"

    asyncio.run(scenario())


class RecordingRealtimeSession:
    def __init__(self):
        self.calls = []

    def commit_audio(self):
        self.calls.append("commit_audio")

    def interrupt(self):
        self.calls.append("interrupt")


class InterruptibleSpeech:
    allow_interruptions, interrupted = True, False

    def __init__(self, calls):
        self.calls = calls

    def interrupt(self, *, source):
        self.calls.append(f"speech interrupted by {source}")
        done = asyncio.get_running_loop().create_future()
        done.set_result(None)
        return done


def ended_turn():
    from livekit.agents.voice.audio_recognition import _EndOfTurnInfo, _EndOfTurnMetrics

    return _EndOfTurnInfo(skip_reply=False, new_transcript="", transcript_confidence=0.0,
                          metrics=_EndOfTurnMetrics(None, None, None, None))


@pytest.mark.parametrize("over_the_interviewer", [False, True])
def test_a_turn_livekit_ends_is_committed_and_cuts_in_but_never_gets_a_reply_of_livekits_own(
        monkeypatch, over_the_interviewer):
    """LiveKit commits the candidate's audio (OpenAI transcribes it), stops an interviewer turn it was
    spoken over, then calls `on_user_turn_completed`: our StopResponse skips LiveKit's own reply."""
    async def scenario():
        _session, activity = livekit_activity(monkeypatch)
        calls = []
        activity._agent._on_turn_ended = lambda: calls.append("turn ended")
        activity._rt_session = RecordingRealtimeSession()
        activity._rt_session.calls = calls
        activity._scheduling_paused = False
        if over_the_interviewer:
            activity._current_speech = InterruptibleSpeech(calls)
        replies = []
        monkeypatch.setattr(activity, "_generate_reply", lambda **options: replies.append(options))
        await activity._user_turn_completed_impl(None, ended_turn())
        cut_in = ["speech interrupted by user_turn", "interrupt"] if over_the_interviewer else []
        assert calls == ["commit_audio", *cut_in, "turn ended"]
        assert replies == []

    asyncio.run(scenario())


def realtime_usage(input_audio_tokens):
    return LLMModelUsage(provider="api.openai.com", model="gpt-realtime-2.1-mini", input_tokens=input_audio_tokens,
                         input_audio_tokens=input_audio_tokens)


def test_a_heartbeat_refused_as_connection_ended_stops_speaking_and_leaves_without_finishing():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        rails.ended = True
        await runner_of(session).heartbeat()
        await settle()
        assert session.interrupted == 1
        assert ctx.shutdown_reason
        replies = len(session.replies)
        await candidate_turn(session, "Hello?")
        assert len(session.replies) == replies

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "heartbeat"]


def test_a_report_refused_as_connection_ended_leaves_and_skips_the_rest():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        rails.ended = True
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "I rebuilt the scheduler.")  # the answer's save is refused
        assert ctx.shutdown_reason and session.interrupted == 1

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "prompt_asked", "answer_finished"]


def test_an_advance_rails_refuses_stops_speaking_and_finishes_as_failed_without_more_reports():
    rails, sessions = FakeRails(), []
    rails.refuse_reports.add("question_advanced")
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("wants_skip")  # no answer: straight on to question 2
        await candidate_turn(session, "Can we skip it?")
        session.emit_item("assistant", "Next: how do you handle conflict?")  # Rails would refuse it
        await settle()
        assert ctx.shutdown_reason and session.interrupted == 1

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "prompt_asked", "question_advanced", "heartbeat", "finish"]
    assert rails.calls[-1] == ("finish", "live", {"reason": "failed", "final_sequence": 1})


def test_the_end_button_after_rails_ended_the_connection_leaves_without_finishing_again():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        rails.ended = True
        assert await ctx.room.local_participant.rpc_methods["interview.choose"](rpc("end")) == "ended"
        await settle()  # leaving waits for the last room state to be published

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "heartbeat"]
    assert ctx.shutdown_reason


def test_a_wrap_up_reply_closes_after_the_current_turn_and_finishes_once_the_closing_has_played():
    rails, sessions = FakeRails(), []
    rails.heartbeat_reply = HeartbeatReply(action="wrap_up", reason="allowance", session_seconds_left=900)
    ctx, go = run_interview(rails, sessions, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        session.current_speech = session.handles[-1]
        session.state("listening", "speaking")
        await settle()
        await runner_of(session).heartbeat()
        assert not any("live practice" in reply for reply in session.replies)
        session.state("speaking", "listening")
        await settle()
        assert "live practice" in session.replies[-1]
        assert phase(ctx) == "closing"
        session.handles[-1].finish()
        await settle()

    asyncio.run(scenario())
    assert rails.calls[-2:] == [("heartbeat", "live", {"sequence": 2, "billed_seconds_delta": 0, "usage": []}),
                                ("finish", "live", {"reason": "allowance", "final_sequence": 2})]
    assert ctx.shutdown_reason


def test_the_session_is_one_trace_with_ids_and_cost_but_no_content():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(ContactSpanProcessor())  # applies telemetry scopes, as in the worker
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions, tracer=provider.get_tracer("test"))

    async def scenario():
        await go()
        session = sessions[0][1]
        session.model_usage = [realtime_usage(2_000)]
        await spoken_reply(session, "Tell me about a project.")
        await candidate_turn(session, "I rebuilt it.")  # a decision: its own spans carry its cost
        for callback in ctx.shutdown_callbacks:
            await callback()

    asyncio.run(scenario())
    (root,) = exporter.get_finished_spans()
    assert root.name == "live_interview.session" and root.parent is None
    assert dict(root.attributes) == {"interview_id": "session", "live_connection_id": "live",
                                     "prompt_version": LIVE_INTERVIEWER_PROMPT_VERSION, "user_id": "owner",
                                     "ai_task_id": "task",
                                     "provider_cost_microdollars": 20_000, "operation.cost": 0.02}


def test_a_candidate_who_drops_is_welcomed_back_or_after_two_minutes_the_interview_finishes_as_disconnected():
    rails, sessions = FakeRails(), []
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        ctx.room.emit("participant_disconnected", SimpleNamespace(identity="agent-x",
                                                                  kind=rtc.ParticipantKind.PARTICIPANT_KIND_AGENT))
        ctx.room.emit("participant_disconnected", candidate())
        await settle()
        now[0] = 60.0
        await settle()
        replies = len(session.replies)
        ctx.room.emit("participant_connected", candidate())
        await settle()
        assert len(session.replies) == replies + 1 and "welcome them back" in session.replies[-1].lower()
        session.handles[-1].finish()
        ctx.decider.plan("still_answering")
        await candidate_turn(session, "I rebuilt the scheduler.")
        ctx.room.emit("participant_disconnected", candidate())
        await settle()
        now[0] = 200.0
        await settle()

    asyncio.run(scenario())
    assert rails.calls[-3:] == [
        ("answer_finished", "live", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."}),
        ("heartbeat", "live", {"sequence": 1, "billed_seconds_delta": 0, "usage": [
            {"model": "gpt-6-luna", "input_tokens": 2_000, "cached_input_tokens": 0, "output_tokens": 60,
             "cost_microdollars": 230}]}),
        ("finish", "live", {"reason": "disconnected", "final_sequence": 1}),
    ]
    assert ctx.shutdown_reason


def test_the_model_hears_the_candidate_only_once_the_opening_question_has_been_asked():
    """Before the first question the model has none to ask, so a "hello" as the room opened got a
    made-up question ahead of the real opening."""
    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        assert session.input.audio_enabled_calls == [False]  # held back from before the session started
        await spoken_reply(session, "Welcome. First, tell me about a project.")
        assert session.input.audio_enabled_calls == [False, True]
        await candidate_turn(session, "I rebuilt the scheduler.")
        assert session.input.audio_enabled_calls == [False, True]  # stays on

    asyncio.run(scenario())


def test_the_model_stops_hearing_the_candidate_once_the_goodbye_starts():
    """The goodbye is the last thing said: a "thanks, bye" back gets no further (paid) reply."""
    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Welcome. First, tell me about a project.")
        await runner_of(session).handle(live_controller.EndRequested())
        await settle()
        assert session.input.audio_enabled_calls == [False, True, False]

    asyncio.run(scenario())


def test_a_resumed_interview_past_its_question_hears_the_candidate_straight_away():
    claim = CLAIM.model_copy(update={"current_prompt_message_id": "opening-0", "current_prompt_kind": "opening"})
    rails, sessions = FakeRails(claim=claim), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        assert sessions[0][1].input.audio_enabled_calls == [False, True]

    asyncio.run(scenario())


def test_a_fresh_agent_resumes_from_the_claim():
    claim = CLAIM.model_copy(update={"heartbeat_sequence": 4, "current_prompt_message_id": "opening-0",
                                     "current_prompt_kind": "opening", "current_prompt_answered": True,
                                     "current_question_answer_count": 1})
    rails, sessions = FakeRails(claim=claim), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        assert "repeat question 1" in session.replies[0].lower()
        await spoken_reply(session, "Welcome back. Tell me about a project.")
        ctx.decider.plan("still_answering")
        await candidate_turn(session, "A fuller answer.")
        await runner_of(session).handle(live_controller.EndRequested())
        await settle()

    asyncio.run(scenario())
    assert rails.calls[1] == ("answer_finished", "live", {"prompt_message_id": "opening-0",
                                                          "transcript": "A fuller answer."})
    assert rails.calls[2][2]["sequence"] == 5


def test_a_fresh_agent_in_an_empty_room_says_nothing_and_finishes_as_disconnected_if_nobody_comes():
    rails, sessions = FakeRails(), []
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)
    ctx.room.remote_participants = {}

    async def scenario():
        await go()
        assert sessions[0][1].replies == []
        now[0] = 120.0
        await settle()

    asyncio.run(scenario())
    assert rails.calls[-1] == ("finish", "live", {"reason": "disconnected", "final_sequence": 1})


def test_the_controller_waits_for_a_late_transcript_and_carries_on_without_one_that_never_comes(caplog):
    """The adapter no longer holds anything for transcripts: the controller decides once every
    ended turn is transcribed, and its watchdog stops waiting for one that never arrives."""
    rails, sessions = FakeRails(), []
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        candidate_starts_speaking(session)
        candidate_stops_speaking(session)
        await candidate_turn_ends(session)  # its transcription fails: no text ever comes
        await candidate_turn(session, "I rebuilt the scheduler.")
        assert ctx.decider.contexts == []  # one ended turn is still owed its transcript
        now[0] = 1.0
        await settle()
        now[0] = 10.0
        await settle()
        assert len(ctx.decider.contexts) == 1 and "I rebuilt the scheduler." in ctx.decider.contexts[0]

    asyncio.run(scenario())
    assert "Live watchdog: a candidate transcript did not arrive" in caplog.text


def test_a_lost_prompt_report_is_resent_and_its_answer_reported_once_rails_records_it():
    rails, sessions = FakeRails(), []
    rails.lose["prompt_asked"] = 1
    ctx, go = run_interview(rails, sessions, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "I rebuilt the scheduler.")
        await runner_of(session).heartbeat()  # reports waiting behind a lost one are resent too

    asyncio.run(scenario())
    opening = ("prompt_asked", "live", {"question_position": 0, "kind": "opening", "text": "Tell me about a project."})
    assert rails.calls[1:4] == [
        opening,
        opening,
        ("answer_finished", "live", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."}),
    ]
    assert rails.calls[4][0] == "heartbeat"


def test_a_rails_call_that_never_answers_does_not_hold_up_decisions_room_choices_or_the_clock():
    rails, sessions = FakeRails(), []
    rails.holds = {"prompt_asked": asyncio.Event(), "heartbeat": asyncio.Event()}  # never set
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        runner = runner_of(session)
        await spoken_reply(session, "Tell me about a project.")  # its prompt report never gets an answer
        await asyncio.wait_for(runner.heartbeat(), 1)  # neither does this heartbeat
        ctx.decider.plan("answer_done", follow_up="What changed?")
        await candidate_turn(session, "I rebuilt the scheduler.")
        assert "What changed?" in session.replies[-1]
        await spoken_reply(session, "What changed for the team?")
        await candidate_turn(session, "Fewer failures.")
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        assert await asyncio.wait_for(choose(rpc("feedback", shown_seq(ctx))), 1) == "accepted"
        await spoken_reply(session, "Quick feedback: good start.")
        replies = len(session.replies)
        now[0] = 300.0  # the clock still runs: the long answer is nudged
        await settle()
        assert len(session.replies) == replies + 1

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "prompt_asked"]  # the rest waits its turn, in order


def test_leaving_waits_for_earlier_reports_and_still_delivers_the_finish_last():
    rails, sessions = FakeRails(), []
    rails.holds = {"prompt_asked": asyncio.Event()}
    ctx, go = run_interview(rails, sessions, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("still_answering")
        await candidate_turn(session, "I rebuilt the scheduler.")
        end = asyncio.create_task(ctx.room.local_participant.rpc_methods["interview.choose"](rpc("end")))
        await settle()
        assert not end.done() and ctx.shutdown_reason is None  # the finish waits behind the slow report
        rails.holds["prompt_asked"].set()
        assert await asyncio.wait_for(end, 1) == "ended"
        await settle()

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "prompt_asked", "answer_finished", "heartbeat", "finish"]
    assert ctx.shutdown_reason


def test_a_finish_refused_as_connection_ended_counts_as_ended():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions, heartbeat_seconds=3600)

    async def finish_ended(connection_id, **values):
        rails.calls.append(("finish", connection_id, values))
        raise LiveConnectionEnded(409, "connection_ended")

    rails.finish = finish_ended

    async def scenario():
        await go()
        assert await ctx.room.local_participant.rpc_methods["interview.choose"](rpc("end")) == "ended"
        await settle()  # leaving waits for the last room state to be published

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "heartbeat", "finish"]
    assert ctx.shutdown_reason


def test_room_attribute_names_and_choose_options_match_the_documented_contract():
    """docs/architecture/interview-sessions.md ("Room contract") lists these literals; the web hook's
    test (apps/web/src/features/interviews/useLiveInterviewRoom.test.tsx) checks the same ones."""
    from live_interviews.agent import MENU_OPTIONS
    from live_interviews.controller import Phase

    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)
    asyncio.run(go())
    assert set(ctx.room.local_participant.attributes[0]) == {
        "cd.question_position", "cd.question_total", "cd.phase", "cd.state_seq", "cd.menu_offered", "cd.seconds_left",
        "cd.time_warning", "cd.answer_heard"}
    assert list(ctx.room.local_participant.rpc_methods) == ["interview.choose"]
    assert MENU_OPTIONS == {"retry", "next", "feedback"}  # plus "end", handled on its own
    assert set(Phase.__args__) == {"asking", "answering", "feedback", "menu", "closing", "ended"}


def test_an_unrecoverable_model_error_mid_interview_saves_the_answer_finishes_as_failed_and_leaves():
    rails, sessions = FakeRails(), []
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("still_answering")
        await candidate_turn(session, "I rebuilt the scheduler.")
        session.close(CloseReason.ERROR)
        await settle()
        assert await ctx.room.local_participant.rpc_methods["interview.choose"](rpc("next", shown_seq(ctx))) == "ignored"
        now[0] = 500.0  # the clock goes on; nothing raises and nothing is said
        await settle()

    asyncio.run(scenario())
    assert rails.calls[-3][0] == "answer_finished" and rails.calls[-3][2]["transcript"] == "I rebuilt the scheduler."
    assert rails.calls[-1] == ("finish", "live", {"reason": "failed", "final_sequence": 1})
    assert ctx.shutdown_reason


@pytest.mark.parametrize("close_reason", [
    CloseReason.JOB_SHUTDOWN, CloseReason.PARTICIPANT_DISCONNECTED, CloseReason.USER_INITIATED])
def test_a_close_we_did_not_cause_and_is_no_model_error_leaves_without_finishing(close_reason):
    """LiveKit shuts the job down when the agent's room connection drops or the room closes. The
    interview stays open for a rejoin or a takeover (recovery ends it after a quiet spell), so the
    agent only delivers what was already on its way to Rails, then leaves."""
    rails, sessions = FakeRails(), []
    rails.holds["prompt_asked"] = asyncio.Event()
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        await candidate_turn(session, "I rebuilt the scheduler.")
        session.close(close_reason)
        await settle()
        now[0] = 2_000.0  # past the session clock: a running clock would wrap up and finish
        await settle()
        shutdown = asyncio.gather(*(callback() for callback in ctx.shutdown_callbacks))
        await settle()
        rails.holds["prompt_asked"].set()  # the report already queued still reaches Rails
        await shutdown

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls] == ["claim", "prompt_asked"]
    assert runner_of(sessions[0][1])._controller._prompt_message_id == "opening-0"  # Rails answered it
    assert ctx.shutdown_reason and rails.closed  # the client closes only after the delivery


def test_our_own_shutdown_closing_the_session_finishes_nothing_twice():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await ctx.room.local_participant.rpc_methods["interview.choose"](rpc("end"))
        session.close(CloseReason.JOB_SHUTDOWN)
        await settle()

    asyncio.run(scenario())
    assert [call[0] for call in rails.calls].count("finish") == 1


def test_the_clock_keeps_ticking_when_one_action_fails(caplog):
    rails, sessions = FakeRails(), []
    now = [0.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0], tick_seconds=0, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        session.closed = True  # speech fails, but LiveKit has not said why yet
        now[0] = 1.0
        await settle()
        ctx.room.local_participant.fail_next = True
        now[0] = 10.0  # the room's clock refresh fails once
        await settle()
        now[0] = 200.0  # the nudge cannot be spoken
        await settle()
        session.closed = False
        ctx.room.emit("participant_disconnected", candidate())
        await settle()
        now[0] = 400.0  # the tick loop is still alive, so the away wait still ends the interview
        await settle()

    asyncio.run(scenario())
    assert rails.calls[-1] == ("finish", "live", {"reason": "disconnected", "final_sequence": 1})
    assert "RuntimeError" in caplog.text and "ConnectionError" in caplog.text and "Tell me" not in caplog.text


def test_a_room_state_publish_that_hangs_holds_up_no_decision_or_heartbeat_and_the_newest_state_wins():
    """LiveKit's set_attributes waits for its reply with no timeout, so publishing never runs under
    the controller's lock: decisions and heartbeats carry on, and once LiveKit answers the room gets
    the newest state, never an older one after it."""
    from live_interviews.controller import InterviewerTurnFinished, Started
    rails, session, room = FakeRails(), FakeSession(), FakeRoom()
    runner = LiveInterviewRunner(session=session, rails=rails, connection_id="live", room=room, leave=lambda: None,
                                 decide_turn=FakeDecider())

    async def scenario():
        room.local_participant.hold = asyncio.Event()
        await asyncio.wait_for(runner.handle(
            Started(question_position=0, question_total=2, answer_cap=2, session_seconds_left=1_500)), 1)
        await settle()  # the first state's publish has started, and hangs
        await asyncio.wait_for(runner.handle(InterviewerTurnFinished("Tell me about a project.",
                                                                     purpose="prompt_opening")), 1)
        await asyncio.wait_for(runner.heartbeat(), 1)
        await settle()
        assert [call[0] for call in rails.calls] == ["prompt_asked", "heartbeat"]
        assert room.local_participant.attributes == []  # the first publish is still waiting
        room.local_participant.hold.set()
        await settle()
        published = [(state["cd.state_seq"], state["cd.phase"]) for state in room.local_participant.attributes]
        assert published == [("1", "asking"), ("2", "answering")]  # the stale states in between were skipped

    asyncio.run(scenario())


def test_a_candidate_join_delivered_before_the_start_is_not_lost():
    """LiveKit can deliver the candidate's join while the agent is still starting, after it found
    the room empty: the interview must greet them rather than wait out the away timer."""
    from live_interviews.controller import CandidateJoined, CandidateLeft, Started, Tick
    rails, session, room = FakeRails(), FakeSession(), FakeRoom()
    runner = LiveInterviewRunner(session=session, rails=rails, connection_id="live", room=room, leave=lambda: None,
                                 decide_turn=FakeDecider())

    async def scenario():
        await runner.handle(CandidateLeft(0.0))
        await runner.handle(CandidateJoined(1.0))
        await runner.handle(Started(question_position=0, question_total=2, answer_cap=2, session_seconds_left=1_500))
        await runner.handle(Tick(500.0))

    asyncio.run(scenario())
    assert session.replies and "question 1" in session.replies[0].lower()
    assert not [call for call in rails.calls if call[0] == "finish"]


def test_the_candidates_silence_length_setting_sets_how_long_a_pause_ends_their_turn():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)
    ctx.room.remote_participants = {"user-owner": candidate(**{"cd.silence_seconds": "4"})}  # set before we joined

    async def scenario():
        await go()
        session = sessions[0][1]
        assert [update["min_delay"] for update in session.endpointing_updates] == [4.0]
        ctx.room.emit("participant_attributes_changed", {"cd.silence_seconds": "1.5"},
                      candidate(**{"cd.silence_seconds": "1.5"}))
        ctx.room.emit("participant_attributes_changed", {"cd.silence_seconds": "60"},
                      candidate(**{"cd.silence_seconds": "60"}))  # not a choice: ignored
        ctx.room.emit("participant_attributes_changed", {"cd.silence_seconds": "1.5"},
                      SimpleNamespace(identity="agent-x", kind=rtc.ParticipantKind.PARTICIPANT_KIND_AGENT,
                                      attributes={"cd.silence_seconds": "2.5"}))  # not the candidate
        ctx.room.emit("participant_connected", candidate(**{"cd.silence_seconds": "1.5"}))  # unchanged on rejoin
        assert session.endpointing_updates == [endpointing(4_000), endpointing(1_500)]

    asyncio.run(scenario())


def test_a_runtime_silence_length_change_reaches_a_running_livekit_session(monkeypatch):
    async def scenario():
        session, _activity = livekit_activity(monkeypatch)
        runner = LiveInterviewRunner(session=session, rails=FakeRails(), connection_id="live", room=FakeRoom(),
                                     leave=lambda: None, decide_turn=FakeDecider())
        runner.use_silence_choice(candidate(**{"cd.silence_seconds": "4"}))
        assert (session.options.endpointing["min_delay"], session.options.endpointing["max_delay"]) == (4.0, 4.0)

    asyncio.run(scenario())


def test_the_interviewers_first_words_log_how_long_each_start_step_took(caplog):
    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        with caplog.at_level("INFO", logger="live_interviews.agent"):
            session.state("listening", "speaking")
            session.state("speaking", "listening")
            session.state("listening", "speaking")  # only the first counts
        await settle()

    asyncio.run(scenario())
    lines = [record.getMessage() for record in caplog.records if "first spoke" in record.getMessage()]
    assert len(lines) == 1
    assert all(f"{step} " in lines[0] for step in ("claim", "inputs", "join_room", "start_session"))


async def first_question_answered_with_feedback_and_menu(session, decider):
    await spoken_reply(session, "Tell me about a project.")
    decider.plan("answer_done", follow_up="What changed?")
    await candidate_turn(session, "I rebuilt the scheduler.")
    await spoken_reply(session, "What changed for the team?")
    decider.plan("answer_done")
    await candidate_turn(session, "Fewer failed runs.")
    await spoken_reply(session, "Quick feedback: clear story. Try again, or move on?")


def test_once_the_next_question_is_asked_the_model_forgets_the_earlier_ones_but_keeps_the_current_one():
    rails, sessions = FakeRails(claim=CLAIM.model_copy(update={"question_total": 3})), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        conversation = session.current_agent
        await first_question_answered_with_feedback_and_menu(session, ctx.decider)
        ctx.decider.plan("choose_next")
        await candidate_turn(session, "Move on.")
        # Within a question nothing is dropped: answers, the follow-up, feedback and the choice.
        assert conversation.updates == []
        assert conversation.texts() == ["Tell me about a project.", "I rebuilt the scheduler.",
                                        "What changed for the team?", "Fewer failed runs.",
                                        "Quick feedback: clear story. Try again, or move on?", "Move on."]
        session.state("listening", "speaking")
        session.emit_item("assistant", "Next: how do you handle conflict?")
        await settle()
        assert conversation.updates == []  # the reply that asked it is still running
        session.handles[-1].finish()
        await settle()
        assert conversation.updates == []  # and the interviewer is still speaking
        session.state("speaking", "listening")
        await settle()
        assert conversation.texts() == ["Next: how do you handle conflict?"]
        assert conversation.updates[-1][1] is False  # LiveKit keeps every item it is given
        await candidate_turn(session, "I listen first and then ask questions.")  # the new question's own turns stay
        assert conversation.texts() == ["Next: how do you handle conflict?", "I listen first and then ask questions."]
        assert len(conversation.updates) == 1

    asyncio.run(scenario())
    assert ("prompt_asked", "live", {"question_position": 1, "kind": "opening",
                                     "text": "Next: how do you handle conflict?"}) in rails.calls


def test_a_retried_question_forgets_the_earlier_attempt_once_it_is_asked_again():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await first_question_answered_with_feedback_and_menu(session, ctx.decider)
        ctx.decider.plan("choose_retry")
        await candidate_turn(session, "Let me try again.")
        assert "question 1" in session.replies[-1].lower()
        await spoken_reply(session, "Let's try again: a project?")
        assert session.current_agent.texts() == ["Let's try again: a project?"]

    asyncio.run(scenario())


BUTTON_NOTE = '[The candidate pressed the "{}" button.]'


def test_a_move_on_button_puts_the_press_in_the_conversation_before_the_next_question():
    """The candidate clicked Move on after feedback. The model's conversation ended with its own
    offer of the choices, so with only the reply's instructions it offered them again. Now the
    press is in the conversation, as the candidate's message, like a spoken choice would be."""
    rails, sessions = FakeRails(claim=CLAIM.model_copy(update={"question_total": 3})), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        conversation = session.current_agent
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "I rebuilt the scheduler.")
        await spoken_reply(session, "Quick feedback: clear story. Try again, or move on?")
        assert await choose(rpc("next", shown_seq(ctx))) == "accepted"
        note = BUTTON_NOTE.format("Move on")
        assert session.replies[-1].startswith('The candidate pressed the "Move on" button.')
        assert "question 2" in session.replies[-1].lower()
        assert session.reply_options[-1] == {"user_input": note, "tool_choice": "none", "allow_interruptions": True}
        await settle()
        assert conversation.texts()[-1] == note  # the model sees the choice before its reply
        await spoken_reply(session, "Next: how do you handle conflict?")
        assert conversation.texts() == ["Next: how do you handle conflict?"]  # forgotten with question 1

    asyncio.run(scenario())
    assert [call[2] for call in rails.calls if call[0] == "answer_finished"] == [
        {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."}]


def test_a_how_was_that_button_note_is_never_part_of_the_answer_or_a_spoken_choice():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        conversation = session.current_agent
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        await spoken_reply(session, "Tell me about a project.")
        await candidate_turn(session, "I rebuilt the scheduler.")
        assert await choose(rpc("feedback", shown_seq(ctx))) == "accepted"
        note = BUTTON_NOTE.format("How was that?")
        assert session.reply_options[-1] == {"user_input": note, "tool_choice": "none", "allow_interruptions": True}
        await settle()
        assert conversation.texts()[-1] == note  # kept: it belongs to the current question
        await spoken_reply(session, "Quick feedback: good start. Carry on.")
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "And it cut failures in half.")
        assert all("pressed" not in context.split("# The candidate's newest turn")[1] for context in ctx.decider.contexts)

    asyncio.run(scenario())
    transcripts = [call[2]["transcript"] for call in rails.calls if call[0] == "answer_finished"]
    assert transcripts and all("pressed" not in transcript for transcript in transcripts)
    assert transcripts[-1] == "I rebuilt the scheduler. And it cut failures in half."


def test_a_failed_forget_is_logged_and_the_interview_goes_on(caplog):
    rails, sessions = FakeRails(claim=CLAIM.model_copy(update={"question_total": 3})), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        conversation = session.current_agent
        await first_question_answered_with_feedback_and_menu(session, ctx.decider)
        ctx.decider.plan("choose_next")
        await candidate_turn(session, "Move on.")
        conversation.fail_next = True
        await spoken_reply(session, "Next: how do you handle conflict?")
        assert "Live earlier questions not forgotten: RealtimeError" in caplog.text
        assert len(conversation.items) == 7  # kept as it was
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "I listen first.")
        await spoken_reply(session, "Quick feedback: good. Again?")
        ctx.decider.plan("choose_next")
        await candidate_turn(session, "Move on.")
        await spoken_reply(session, "Question three: a failure?")
        assert conversation.texts() == ["Question three: a failure?"]  # the next question forgets them all

    asyncio.run(scenario())
    assert "conflict" not in caplog.text and "scheduler" not in caplog.text  # no spoken words in the logs


def test_an_interviewer_that_is_never_quiet_keeps_the_earlier_questions(caplog, monkeypatch):
    monkeypatch.setattr(live_agent, "FORGET_WAIT_SECONDS", 0.05)
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await first_question_answered_with_feedback_and_menu(session, ctx.decider)
        ctx.decider.plan("choose_retry")
        await candidate_turn(session, "Let me try again.")
        session.current_speech = FakeSpeechHandle()  # another reply starts playing and never finishes
        session.emit_item("assistant", "Let's try again: a project?")
        await asyncio.sleep(0.1)
        assert session.current_agent.updates == []
        assert "never quiet" in caplog.text

    asyncio.run(scenario())


def test_noise_and_echo_are_never_decided_and_are_forgotten():
    """Room noise ended a "turn" transcribed as nothing, and a made-up "Thank you." came from the
    interviewer's echo right after it stopped: neither is decided, answered or kept."""
    rails, sessions, now = FakeRails(), [], [100.0]
    ctx, go = run_interview(rails, sessions, clock=lambda: now[0])

    async def scenario():
        await go()
        session = sessions[0][1]
        conversation = session.current_agent
        session.state("listening", "speaking")
        await spoken_reply(session, "Tell me about a project.")
        session.state("speaking", "listening")
        for noise in ("", "  ", "..."):
            await candidate_turn(session, noise)
        now[0] += 0.4
        await candidate_turn(session, "Thank you.")
        assert ctx.decider.contexts == []
        assert conversation.texts() == ["Tell me about a project."]  # the wordless and echo turns are forgotten
        now[0] += 3.0
        await candidate_turn(session, "Yes.")  # a short answer that starts later counts
        assert len(ctx.decider.contexts) == 1

    asyncio.run(scenario())


async def interviewer_speaking(session, text=None):
    """The reply last asked for starts playing (LiveKit's current speech, agent state speaking)."""
    session.current_speech = session.handles[-1]
    session.state("listening", "speaking")
    await settle()
    return session.current_speech


def test_every_interviewer_turn_but_the_closing_can_be_interrupted_by_the_candidate():
    rails, sessions = FakeRails(), []
    rails.heartbeat_reply = HeartbeatReply(action="wrap_up", reason="allowance", session_seconds_left=900)
    ctx, go = run_interview(rails, sessions, heartbeat_seconds=3600)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        await runner_of(session).heartbeat()
        await settle()
        assert phase(ctx) == "closing"
        assert [option["allow_interruptions"] for option in session.reply_options] == [True, False]

    asyncio.run(scenario())


def test_a_real_cut_in_reaches_the_controller_as_an_interrupted_turn_before_the_candidates_words():
    """LiveKit stops the feedback when the candidate really cuts in, adds the words heard so far as
    an interrupted message, then ends the candidate's turn; the transcript comes last."""
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        ctx.decider.plan("answer_done")
        await candidate_turn(session, "I rebuilt the scheduler.")
        feedback = await interviewer_speaking(session)
        candidate_starts_speaking(session)
        candidate_stops_speaking(session)
        # LiveKit's cut-in: the interrupted words, the speech ends, the interviewer stops.
        session.emit_item("assistant", "Quick feedback: you did a great job emphasizing", speech=feedback,
                          interrupted=True)
        feedback.finish()
        session.state("speaking", "listening")
        ctx.decider.plan("asks_interviewer")
        await candidate_turn_ends(session)
        session.emit_item("user", "Sorry, what do you mean by grounding?")
        await settle()
        assert "Answer their question" in session.replies[-1]
        await spoken_reply(session, "Grounding means tying answers to sources.")
        assert "pick up where you left off" in session.replies[-1] and "Quick feedback:" not in session.replies[-1]
        await spoken_reply(session, "One fix: name a metric. Try again, or move on?")

    asyncio.run(scenario())
    assert [call[2]["text"] for call in rails.calls if call[0] == "feedback_given"] == [
        "Quick feedback: you did a great job emphasizing One fix: name a metric. Try again, or move on?"]


def test_pauses_within_a_turn_are_one_turn_and_one_livekit_drops_ends_with_nothing_said(monkeypatch):
    """The VAD stops and starts as the candidate pauses mid-answer; the controller hears one turn,
    ended when LiveKit ends it. A turn LiveKit drops (a backchannel over the interviewer) owes no
    transcript, so the controller does not wait for one."""
    monkeypatch.setattr(live_agent, "TURN_END_GRACE_SECONDS", 0.0)
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        runner = runner_of(session)
        runner._silence_ms = 10  # a short silence length, so the dropped turn closes within the test
        await spoken_reply(session, "Tell me about a project.")
        heard = []
        original_handle = runner.handle

        async def handle(event):
            if (isinstance(event, live_controller.CandidateTurnFinished)
                    or isinstance(event, live_controller.SpeakingChanged) and event.who == "candidate"):
                heard.append(event)
            await original_handle(event)
        runner.handle = handle
        candidate_starts_speaking(session)
        candidate_stops_speaking(session)  # a pause shorter than their silence length
        candidate_starts_speaking(session)
        candidate_stops_speaking(session)
        ctx.decider.plan("answer_done")
        await candidate_turn_ends(session)
        session.emit_item("user", "I rebuilt the scheduler, then measured it.")
        await settle()
        assert [(type(event).__name__, getattr(event, "speaking", None)) for event in heard] == [
            ("SpeakingChanged", True), ("SpeakingChanged", False), ("CandidateTurnFinished", None)]
        assert len(ctx.decider.contexts) == 1
        heard.clear()
        await interviewer_speaking(session)  # the feedback plays; the candidate says "mm-hm"
        candidate_starts_speaking(session)
        candidate_stops_speaking(session)
        await asyncio.sleep(0.05)  # LiveKit never ends the turn
        await settle()
        assert [(type(event).__name__, getattr(event, "speaking", getattr(event, "text", None))) for event in heard] == [
            ("SpeakingChanged", True), ("SpeakingChanged", False), ("CandidateTurnFinished", "")]
        assert runner._controller._transcripts_owed == 0
        assert len(ctx.decider.contexts) == 1  # nothing to decide

    asyncio.run(scenario())


def test_the_input_audio_is_cleared_when_the_interviewer_stops_unless_the_candidate_is_mid_turn():
    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        conversation = session.current_agent
        session.state("listening", "speaking")
        await spoken_reply(session, "Tell me about a project.")
        session.state("speaking", "listening")
        assert conversation.audio_clears == 1  # the quiet while it spoke never reaches the next turn
        await interviewer_speaking(session)
        candidate_starts_speaking(session)  # cutting in: LiveKit pauses the interviewer
        session.state("speaking", "listening")
        assert conversation.audio_clears == 1  # the candidate's words stay

    asyncio.run(scenario())


def test_a_room_choice_still_cuts_the_interviewer_off_at_once():
    rails, sessions = FakeRails(), []
    ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        await spoken_reply(session, "Tell me about a project.")
        await candidate_turn(session, "I rebuilt the scheduler.")
        ctx.decider.plan("wants_hint")
        await candidate_turn(session, "Can I get a hint?")
        await interviewer_speaking(session)  # the hint is playing
        candidate_starts_speaking(session)  # LiveKit may have paused it
        choose = ctx.room.local_participant.rpc_methods["interview.choose"]
        assert await choose(rpc("feedback", shown_seq(ctx))) == "accepted"
        assert session.interrupted == 1

    asyncio.run(scenario())


def test_a_reconnect_mid_opening_asks_the_question_once_more_saves_it_once_and_thanks_nobody(caplog):
    """A real run: the realtime connection dropped while the opening was spoken, LiveKit discarded
    the generation, and the ask-again set off overlapping turns: the question was spoken three more
    times, each starting "Thanks for sharing" though the candidate had said nothing."""
    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        runner = runner_of(session)
        opening = await interviewer_speaking(session)
        with caplog.at_level("INFO", logger="live_interviews"):
            runner.on_realtime_reconnected()  # LiveKit's "session_reconnected", after discarding the generation
            session.emit_item("assistant", "Hi there, let's dive right in. I'd love to hear how you'd organize a basic "
                              "retrieval", speech=opening)
            opening.finish()
            session.state("speaking", "listening")
            await settle()
        assert len(session.replies) == 2
        again = session.replies[-1]
        assert "Sorry, let me start that again" in again and "Acknowledge" not in again
        # OpenAI still answers a request LiveKit already failed, and LiveKit plays it as its own speech.
        stray = session.current_speech = FakeSpeechHandle()
        session.state("listening", "speaking")
        await settle()
        assert stray.interrupts == ["programmatic"]
        session.emit_item("assistant", "Nice, thanks for sharing that. Let's dive in.", speech=stray)
        stray.finish()
        session.state("speaking", "listening")
        await settle()
        await interviewer_speaking(session)
        await spoken_reply(session, "Sorry, let me start that again. How would you organize a simple retrieval workflow?")
        session.state("speaking", "listening")
        await settle()
        assert len(session.replies) == 2  # spoken once more only

    asyncio.run(scenario())
    assert [call for call in rails.calls if call[0] == "prompt_asked"] == [
        ("prompt_asked", "live", {"question_position": 0, "kind": "opening",
                                  "text": "Sorry, let me start that again. How would you organize a simple retrieval "
                                          "workflow?"})]
    assert not any("thank" in reply.lower() and "do not thank" not in reply.lower()
                   for reply in sessions[0][1].replies)
    log = caplog.text
    assert "r1 discarded by a realtime reconnect" in log and "r2 requested: prompt_opening" in log
    assert "retrieval" not in log  # no spoken words in the logs


def test_a_new_request_cuts_off_any_earlier_one_still_unfinished_and_only_the_newest_counts():
    from live_interviews.controller import GenerateReply

    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        runner = runner_of(session)
        first = session.handles[-1]  # the opening, requested and not yet finished
        async with runner._lock:
            await runner._carry_out(GenerateReply("Ask question 1 again.", "prompt_opening", request_id=99))
        assert first.interrupts == ["programmatic"] and len(session.handles) == 2
        session.emit_item("assistant", "Tell me about a project you led.", speech=first)  # the cut-off one's words
        first.finish()
        await settle()
        assert not any(call[0] == "prompt_asked" for call in rails.calls)
        assert runner._speeches == [(session.handles[-1], "prompt_opening", 99)]

    asyncio.run(scenario())


def test_a_reply_spoken_as_two_messages_is_one_turn_and_its_question_is_saved_once():
    """The model spoke one prompt as two messages (a remark, then the question). Judged one by one,
    the remark "asked no question" and the question was asked twice; joined, it is saved once."""
    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        replies = len(session.replies)
        session.emit_item("assistant", "Welcome, glad you're here.", ends=False)
        session.emit_item("assistant", "First, tell me about a project you led.")
        await settle()
        assert len(session.replies) == replies  # nothing asked again

    asyncio.run(scenario())
    assert ("prompt_asked", "live", {"question_position": 0, "kind": "opening",
                                     "text": "Welcome, glad you're here. First, tell me about a project you led."}) in rails.calls


def test_a_reply_the_candidate_cuts_off_before_it_says_a_word_is_cut_off_by_them_not_lost(caplog):
    rails, sessions = FakeRails(), []
    _ctx, go = run_interview(rails, sessions)

    async def scenario():
        await go()
        session = sessions[0][1]
        runner = runner_of(session)
        heard = []
        handle = runner._controller.handle

        def recording(event):
            if isinstance(event, live_controller.InterviewerTurnFinished | live_controller.RequestDiscarded):
                heard.append(event)
            return handle(event)

        runner._controller.handle = recording
        speech = session.handles[-1]
        speech.cut_off = True  # LiveKit interrupted it for the candidate's turn before any audio
        speech.finish()
        await settle()
        assert [(type(event).__name__, getattr(event, "interrupted", None)) for event in heard] == [
            ("InterviewerTurnFinished", True)]

    asyncio.run(scenario())
    assert "ended with nothing said" not in caplog.text
