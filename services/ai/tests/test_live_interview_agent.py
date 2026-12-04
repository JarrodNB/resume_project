"""Drive the live interviewer through a real LiveKit AgentSession in text mode.

The model is scripted (tests/live_interview_fakes.py); Rails and the room are fakes. These prove the
wiring: question tasks, tools and their limits, what reaches Rails, room buttons and hard limits.
They say nothing about how well the real model interviews (evals/run_live_interviewer_evals.py
checks its tool choices).
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from livekit import rtc
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from live_interviews.agent import (
    LiveDispatch,
    agent_session_options,
    endpointing,
    realtime_model_options,
    run_live_interview,
)
from live_interviews.client import HeartbeatReply, LiveConnectionEnded
from live_interviews.settings import PERSONA_VOICES
from prompts.live_interviewer_turns import (
    CHECK_IN,
    CLOSING,
    OPENING_RETRY,
    RESUME_OPENING,
    RESUME_UNHEARD,
)
from tests.live_interview_fakes import (
    CLAIM,
    Call,
    FakeContext,
    FakeRails,
    FakeRoom,
    Say,
    ScriptedLLM,
    TextSession,
    candidate,
    fake_inputs,
)

FOLLOW_UP = Call("ask_follow_up", {"question": "What changed after that?", "answered": True})
FEEDBACK = Call("give_feedback", {"strength": "Clear result.", "fix": "Say what you did yourself.", "answered": True})


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Interview:
    """One interview job on a real AgentSession driven by the scripted model."""

    def __init__(self, claim=CLAIM, rails=None, room=None, **options):
        self.rails = rails or FakeRails(claim=claim)
        self.llm, self.clock = ScriptedLLM(), Clock()
        self.ctx, self.session, self.options = FakeContext(room), None, options

    def make_session(self, persona):
        self.session = TextSession(llm=self.llm)
        return self.session

    async def start(self):
        await run_live_interview(self.ctx, rails=self.rails, read_inputs=fake_inputs, make_session=self.make_session,
                                 clock=self.clock, tick_seconds=3600, heartbeat_seconds=3600,
                                 transcript_wait_seconds=0.2, **self.options)
        if self.session is not None and self.ctx.room.local_participant.rpc_methods:
            await self.idle()
        else:
            await settle()

    async def say(self, text, *plan):
        """The candidate says `text`; the model replies with the planned steps."""
        self.llm.plan.extend(plan)
        await self.session.run(user_input=text)
        await self.idle()

    async def idle(self, timeout=3.0):
        """Let the interview's flow run until nothing is queued, being spoken or running."""
        await settle()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            runner = self.runner
            busy = (runner._flow_lock.locked() or runner._reply_waiting
                    or (self.session is not None and self.session.current_speech is not None))
            if not busy:
                break
            await asyncio.sleep(0.02)
        await settle()

    @property
    def runner(self):
        return self.ctx.room.local_participant.rpc_methods["interview.choose"].__self__

    @property
    def room_state(self):
        return self.ctx.room.local_participant.attributes[-1]

    async def say_late(self, text, *plan, delay=0.1):
        """Realtime ordering: LiveKit ends the candidate's turn and the model replies (and may call
        a tool) before the turn's transcript arrives, `delay` seconds later."""
        runner = self.runner
        self.llm.plan.extend(plan)
        item_id = turn_committed(runner)
        runner.candidate_turn_ended()
        asyncio.get_running_loop().call_later(delay, transcript_arrives, runner, text, item_id)
        self.session.generate_reply()
        await settle()
        await asyncio.sleep(delay + 0.3)
        await self.idle()

    async def model_calls(self, *plan):
        """The model replies (and calls tools) with no new candidate words, as after a pause."""
        self.llm.plan.extend(plan)
        self.session.generate_reply()
        await self.idle()

    async def press_end(self):
        """The room's End interview button (the only room choice)."""
        result = await self.runner.choose(SimpleNamespace(payload=json.dumps({"option": "end"})))
        await settle()
        return result

    def calls(self, *names):
        return [(name, body) for name, _connection, body in self.rails.calls if not names or name in names]

    async def close(self):
        if self.session is not None:
            await self.session.aclose()


_items = [0]


def turn_committed(runner):
    """Realtime: OpenAI added the committed turn's (still empty) user item; returns its id."""
    from livekit.agents import llm

    _items[0] += 1
    item_id = f"item_{_items[0]}"
    runner.on_remote_item_added(SimpleNamespace(item=llm.ChatMessage(id=item_id, role="user", content=[])))
    return item_id


def transcript_arrives(runner, text, item_id=None):
    """The realtime model's input transcription of a turn arrives as a user conversation item with
    the committed item's id."""
    from livekit.agents import ConversationItemAddedEvent, llm

    message = llm.ChatMessage(role="user", content=[text], **({"id": item_id} if item_id else {}))
    runner.on_conversation_item_added(ConversationItemAddedEvent(item=message))


async def settle():
    for _ in range(60):
        await asyncio.sleep(0)
    await asyncio.sleep(0.05)


def scenario(test, **interview_options):
    """Run `test(interview)` against a started interview and close the session afterwards."""
    async def go():
        interview = Interview(**interview_options)
        await interview.start()
        try:
            await test(interview)
        finally:
            await interview.close()
    asyncio.run(go())


def test_a_whole_question_reaches_rails_in_order_and_the_next_question_starts_fresh():
    async def test(interview):
        await interview.say("I rebuilt the job scheduler.", FOLLOW_UP)
        await interview.say("Throughput doubled.", FEEDBACK)
        await interview.say("Let's move on.", Call("next_question", {"answered": True}))
        assert interview.calls() == [
            ("claim", "interview-session-room"),
            ("prompt_asked", {"question_position": 0, "kind": "opening",
                              "text": "Here is the question: what did you build?"}),
            ("answer_finished", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the job scheduler."}),
            ("prompt_asked", {"question_position": 0, "kind": "follow_up", "text": "So, What changed after that?",
                              "prompt_key": "q0-r0-f1"}),
            ("answer_finished", {"prompt_message_id": "follow_up-0-q0-r0-f1", "transcript": "Throughput doubled."}),
            ("feedback_given", {"question_position": 0, "text": "Clear result. Say what you did yourself."}),
            ("question_advanced", {"question_position": 0}),
            ("prompt_asked", {"question_position": 1, "kind": "opening",
                              "text": "Here is the question: what did you build?"}),
        ]
        # The second question starts with an empty conversation: nothing said about the first
        # question reaches the model.
        assert interview.llm.requests[-1]["candidate_said"] == []
        assert interview.room_state["cd.question_position"] == "1"
        assert not interview.runner.state.answer_heard
        await interview.say("We cut costs by a third.", Call("next_question", {"answered": True}))  # the last question
        assert interview.llm.requests[-1]["last"] == CLOSING["completed"]
        assert interview.calls("finish") == [("finish", {"reason": "completed", "final_sequence": 1})]
        assert interview.room_state["cd.phase"] == "ended"
        assert interview.ctx.shutdown_reason == "live interview finished"

    scenario(test)


def test_a_follow_up_is_refused_once_the_answer_cap_is_used_up():
    async def test(interview):
        await interview.say("I rebuilt the scheduler.", FOLLOW_UP)
        await interview.say("Throughput doubled.", Call("ask_follow_up", {"question": "And then?", "answered": True}))
        follow_ups = [body for name, body in interview.calls("prompt_asked") if body["kind"] == "follow_up"]
        assert len(follow_ups) == 1  # the cap is 2 answers: the opening's and one follow-up's
        assert interview.llm.requests[-1]["last"] == "function_call_output"
        error = interview.session.current_agent.chat_ctx.items[-2]
        assert error.type == "function_call_output" and error.is_error
        assert "No follow-ups are left for this question" in error.output

    scenario(test)


def test_feedback_before_any_answer_is_refused_and_nothing_is_saved():
    async def test(interview):
        await interview.model_calls(FEEDBACK)  # coaching before the candidate has said anything
        error = interview.session.current_agent.chat_ctx.items[-2]
        assert error.is_error and "has not answered this question yet" in error.output
        assert interview.calls("prompt_asked", "answer_finished", "feedback_given") == [
            ("prompt_asked", {"question_position": 0, "kind": "opening",
                              "text": "Here is the question: what did you build?"})]

    scenario(test)


def test_a_question_can_be_retried_twice_and_a_third_retry_is_refused():
    async def test(interview):
        await interview.say("Hmm, I said that badly.", Call("retry_question"))
        assert interview.llm.requests[-1]["last"] == OPENING_RETRY
        assert interview.runner.state.retries_left == 1
        await interview.say("Again please.", Call("retry_question"))
        await interview.say("One more time?", Call("retry_question"))
        assert interview.calls("question_retried") == [
            ("question_retried", {"question_position": 0, "retry_number": 1}),
            ("question_retried", {"question_position": 0, "retry_number": 2})]
        error = interview.session.current_agent.chat_ctx.items[-2]
        assert error.is_error and "no retries left" in error.output
        assert interview.calls("answer_finished") == []  # a retried attempt's words are never saved

    scenario(test)


def test_a_candidate_question_changes_no_record_or_count():
    async def test(interview):
        before = list(interview.rails.calls)
        await interview.say("What do you mean by a scheduler here?", Say("Any system that plans work."))
        assert interview.rails.calls == before
        state = interview.runner.state
        assert (state.answered, state.retries) == (0, 0)  # Rails' counts: nothing was saved

    scenario(test)


def test_end_interview_is_the_only_room_choice():
    """Coaching (feedback, another go, moving on) is asked for out loud; the RPC takes only End."""
    async def test(interview):
        for payload in ('{"option": "next", "state_seq": 1}', '{"option": "retry"}', '{"option": "feedback"}', "x"):
            with pytest.raises(rtc.RpcError):
                await interview.runner.choose(SimpleNamespace(payload=payload))
        assert interview.calls("question_advanced", "question_retried", "feedback_given") == []

    scenario(test)


def test_end_interview_saves_what_was_heard_and_finishes_without_a_goodbye():
    async def test(interview):
        await interview.say("I rebuilt the scheduler.", Say("Mm-hm."))
        assert await interview.press_end() == "ended"
        assert interview.calls("answer_finished", "finish") == [
            ("answer_finished", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."}),
            ("finish", {"reason": "ended_by_candidate", "final_sequence": 1})]

    scenario(test)


def test_the_model_can_end_the_interview_with_a_goodbye():
    async def test(interview):
        await interview.say("I have to stop here, sorry.", Call("end_interview", {"answered": False}))
        assert interview.llm.requests[-1]["last"] == CLOSING["ended_by_candidate"]
        assert interview.calls("finish")[0][1]["reason"] == "ended_by_candidate"

    scenario(test)


def test_running_out_of_time_says_goodbye_and_finishes_with_the_time_limit():
    async def test(interview):
        runner = interview.runner
        await interview.say("I rebuilt the scheduler.", Say("Mm-hm."))
        runner.tick()
        interview.clock.now = 30.0
        runner.tick()  # the 25-minute clock: 10 counted seconds were left
        await interview.idle()
        assert interview.llm.requests[-1]["last"] == CLOSING["time_limit"]
        assert interview.calls("answer_finished", "heartbeat", "finish") == [
            ("answer_finished", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."}),
            ("heartbeat", {"sequence": 1, "billed_seconds_delta": 30, "usage": []}),
            ("finish", {"reason": "time_limit", "final_sequence": 1})]

    scenario(test, claim=CLAIM.model_copy(update={"session_seconds_left": 10}))


def test_the_live_budget_running_out_closes_the_interview():
    rails = FakeRails()
    rails.heartbeat_reply = HeartbeatReply(action="wrap_up", reason="allowance", session_seconds_left=900)

    async def test(interview):
        interview.runner._deliver(interview.runner._heartbeat())
        await interview.idle()
        await interview.idle()
        assert interview.llm.requests[-1]["last"] == CLOSING["allowance"]
        assert interview.calls("finish")[0][1]["reason"] == "allowance"

    scenario(test, rails=rails)


def test_a_fresh_agent_resumes_at_the_claimed_question():
    claim = CLAIM.model_copy(update={"current_question_position": 1, "current_prompt_message_id": "opening-1",
                                     "current_prompt_kind": "opening", "current_question_retry_count": 1})

    async def test(interview):
        assert interview.llm.requests[0]["last"] == RESUME_OPENING
        assert interview.room_state["cd.question_position"] == "1"
        assert interview.runner.state.retries_left == 1
        await interview.say("I would shard by tenant.", Call("next_question", {"answered": True}))
        assert interview.calls("prompt_asked", "answer_finished", "question_advanced") == [
            ("prompt_asked", {"question_position": 1, "kind": "opening",
                              "text": "Here is the question: what did you build?"}),
            ("answer_finished", {"prompt_message_id": "opening-1", "transcript": "I would shard by tenant."}),
            ("question_advanced", {"question_position": 1})]

    scenario(test, claim=claim)


def test_a_resumed_question_with_answers_this_agent_never_heard_gives_no_feedback_until_retried():
    claim = CLAIM.model_copy(update={"current_prompt_message_id": "follow-up", "current_prompt_kind": "follow_up",
                                     "current_question_answer_count": 1})

    async def test(interview):
        assert interview.llm.requests[0]["last"] == RESUME_UNHEARD
        await interview.say("How did I do?", FEEDBACK)
        await interview.say("Okay.", FOLLOW_UP)
        assert interview.calls("prompt_asked", "answer_finished", "feedback_given") == []
        await interview.say("Let me try again.", Call("retry_question"))
        assert interview.calls("question_retried", "prompt_asked") == [
            ("question_retried", {"question_position": 0, "retry_number": 1}),
            ("prompt_asked", {"question_position": 0, "kind": "opening",
                              "text": "Here is the question: what did you build?"})]

    scenario(test, claim=claim)


def test_an_advance_rails_refuses_finishes_the_interview_as_failed():
    rails = FakeRails()
    rails.refuse_reports.add("question_advanced")

    async def test(interview):
        await interview.say("Skip it.", Call("next_question", {"answered": True}))
        await interview.idle()
        assert interview.calls("finish")[0][1]["reason"] == "failed"

    scenario(test, rails=rails)


def test_a_connection_rails_ended_is_left_without_finishing():
    async def test(interview):
        interview.rails.ended = True
        await interview.say("I rebuilt the scheduler.", FEEDBACK)
        await interview.idle()
        assert interview.calls("finish") == []
        assert interview.ctx.shutdown_reason == "live interview finished"

    scenario(test)


def test_a_candidate_who_stays_away_two_minutes_finishes_as_disconnected():
    async def test(interview):
        runner = interview.runner
        interview.ctx.room.emit("participant_disconnected", candidate())
        interview.clock.now = 119.0
        runner.tick()
        assert interview.calls("finish") == []
        interview.clock.now = 121.0
        runner.tick()
        await interview.idle()
        assert interview.calls("finish") == [("finish", {"reason": "disconnected", "final_sequence": 1})]

    scenario(test)


def test_the_time_warning_shows_and_is_said_once():
    async def test(interview):
        runner = interview.runner
        runner.tick()
        interview.clock.now = 5.0
        runner.tick()
        await interview.idle()
        assert interview.room_state["cd.time_warning"] == "true"
        warnings = [request for request in interview.llm.requests if "two minutes left" in str(request["last"])]
        assert len(warnings) == 1
        interview.clock.now = 6.0
        runner.tick()
        await interview.idle()
        assert len([request for request in interview.llm.requests if "two minutes left" in str(request["last"])]) == 1

    scenario(test, claim=CLAIM.model_copy(update={"session_seconds_left": 122}))


def test_the_room_state_names_where_the_interview_is_and_what_buttons_apply():
    async def test(interview):
        assert set(interview.room_state) == {
            "cd.question_position", "cd.question_total", "cd.phase", "cd.seconds_left", "cd.time_warning"}
        assert interview.room_state["cd.phase"] == "interviewing"
        assert interview.room_state["cd.question_total"] == "2"
        assert "interview.choose" in interview.ctx.room.local_participant.rpc_methods

    scenario(test)


def test_a_refused_claim_ends_the_job_without_joining_the_room():
    interview = Interview(rails=FakeRails(refuse=True))
    asyncio.run(interview.start())
    assert not interview.ctx.connected and interview.session is None
    assert interview.ctx.shutdown_reason == "live interview unavailable"


def test_a_failure_after_the_claim_finishes_the_connection_as_failed():
    rails = FakeRails()

    def broken_inputs(**_ids):
        raise RuntimeError("database down")

    async def go():
        ctx = FakeContext()
        await run_live_interview(ctx, rails=rails, read_inputs=broken_inputs, make_session=lambda persona: None)
        return ctx

    ctx = asyncio.run(go())
    assert [call[0] for call in rails.calls] == ["claim", "finish"]
    assert rails.calls[-1][2] == {"reason": "failed", "final_sequence": None}
    assert not ctx.connected and ctx.shutdown_reason == "live interview unavailable"


def test_a_fresh_agent_in_an_empty_room_waits_for_the_candidate():
    async def test(interview):
        interview.clock.now = 121.0
        interview.runner.tick()
        await interview.idle()
        assert interview.calls("finish")[0][1]["reason"] == "disconnected"

    scenario(test, room=FakeRoom(with_candidate=False))


def test_the_session_is_one_trace_with_ids_and_cost_but_no_content():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    async def go():
        interview = Interview(tracer=provider.get_tracer("test"))
        await interview.start()
        for callback in interview.ctx.shutdown_callbacks:
            await callback()
        await interview.close()

    asyncio.run(go())
    (span,) = [span for span in exporter.get_finished_spans() if span.name == "live_interview.session"]
    assert span.attributes["interview_id"] == "session" and span.attributes["user_id"] == "owner"
    assert span.attributes["ai_task_id"] == "task"
    assert "Prepared question" not in json.dumps(dict(span.attributes))


def test_dispatch_metadata_holds_only_the_two_ids():
    assert LiveDispatch.model_validate_json('{"interview_session_id": "s", "live_connection_id": "c"}')
    with pytest.raises(ValueError):
        LiveDispatch.model_validate_json('{"interview_session_id": "s", "live_connection_id": "c", "text": "x"}')


def test_realtime_options_use_the_persona_voice_no_server_turn_detection_and_transcription():
    options = realtime_model_options("maya")
    assert options["voice"] == PERSONA_VOICES["maya"] and options["turn_detection"] is None
    assert options["input_audio_transcription"].language == "en"


def test_session_options_take_client_side_turns_with_adaptive_interruptions():
    options = agent_session_options("vad")
    assert options["vad"] == "vad" and options["turn_handling"]["turn_detection"] == "vad"
    assert options["turn_handling"]["interruption"]["mode"] == "adaptive"
    assert endpointing(4_000) == {"mode": "fixed", "min_delay": 4.0, "max_delay": 4.0}


def test_an_answer_waits_for_the_transcript_of_a_turn_that_has_just_ended():
    """The realtime model transcribes a turn after it ends, so a tool can run before the answer's last
    words arrive; it waits for them (briefly) so they are saved with the answer."""
    from livekit.agents import ConversationItemAddedEvent, llm

    async def test(interview):
        runner = interview.runner
        await interview.say("I rebuilt the scheduler.", Say("Mm-hm."))
        item_id = turn_committed(runner)  # LiveKit committed a turn; its transcript is still coming

        def late_transcript():
            item = llm.ChatMessage(id=item_id, role="user", content=["It cut the backlog in half."])
            runner.on_conversation_item_added(ConversationItemAddedEvent(item=item))

        asyncio.get_running_loop().call_later(0.05, late_transcript)
        await interview.model_calls(Call("next_question", {"answered": True}))
        await asyncio.sleep(0.1)
        await interview.idle()
        assert interview.calls("answer_finished") == [("answer_finished", {
            "prompt_message_id": "opening-0",
            "transcript": "I rebuilt the scheduler. It cut the backlog in half."})]

    scenario(test)


def test_a_question_only_turn_then_moving_on_saves_no_answer_and_the_question_is_skipped():
    async def test(interview):
        await interview.say("Could you repeat the question?", Say("Sure: what did you build?"))
        await interview.say("Actually let's skip it.", Call("next_question", {"answered": False}))
        assert interview.calls("answer_finished") == []
        assert interview.calls("question_advanced") == [("question_advanced", {"question_position": 0})]

    scenario(test)


@pytest.mark.parametrize("delay", [0.1, 0.35])
def test_a_retry_request_transcribed_after_the_retry_never_becomes_the_new_attempts_answer(delay):
    """0.1 s: the retry waits for the transcript. 0.35 s: it arrives after the tool gave up waiting
    (0.2 s here) and the new attempt began; its turn is stamped with the old opening, so it is dropped."""
    async def test(interview):
        await interview.say_late("Hmm, let me try that again.", Call("retry_question"), delay=delay)
        assert interview.calls("question_retried")
        assert not interview.runner.state.answer_heard
        await interview.say("I rebuilt the scheduler with locks.", Call("next_question", {"answered": True}))
        assert interview.calls("answer_finished") == [("answer_finished", {
            "prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler with locks."})]

    scenario(test)


def test_a_follow_up_waits_for_the_last_answer_turn_transcribed_after_the_tool_call():
    async def test(interview):
        await interview.say_late("I rebuilt the scheduler.", FOLLOW_UP)
        assert interview.calls("answer_finished", "prompt_asked")[1:] == [
            ("answer_finished", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."}),
            ("prompt_asked", {"question_position": 0, "kind": "follow_up", "text": "So, What changed after that?",
                              "prompt_key": "q0-r0-f1"})]

    scenario(test)


def test_a_tool_waiting_for_a_transcript_is_refused_if_the_interview_ends_meanwhile():
    async def test(interview):
        await interview.say("I rebuilt the scheduler.", Say("Mm-hm."))
        turn_committed(interview.runner)  # a turn whose transcript never comes
        interview.llm.plan.append(Call("next_question", {"answered": True}))
        interview.session.generate_reply()
        await asyncio.sleep(0.05)  # the tool is waiting for the transcript
        assert await interview.press_end() == "ended"
        await asyncio.sleep(0.3)
        await interview.idle()
        assert interview.calls("question_advanced") == []
        assert [name for name, _body in interview.calls()][-2:] == ["heartbeat", "finish"]
        assert interview.calls("finish")[0][1]["reason"] == "ended_by_candidate"

    scenario(test)


def test_a_turn_whose_transcript_never_comes_stops_being_waited_for():
    async def test(interview):
        runner = interview.runner
        turn_committed(runner)  # transcription failed
        interview.clock.now = 20.0  # long after
        await asyncio.wait_for(runner.wait_for_transcripts(), 0.05)  # no wait at all
        item_id = turn_committed(runner)
        transcript_arrives(runner, "A transcript with no committed item on record joins the open prompt.")
        transcript_arrives(runner, "First words.", item_id)
        await asyncio.wait_for(runner.wait_for_transcripts(), 0.05)
        assert runner.state.answer_heard

    scenario(test)


def test_rails_ending_the_connection_between_questions_starts_no_next_question():
    """Rails refuses the advance as `connection_ended` after the task already finished: the next
    question must not be asked while the job shuts down."""
    async def test(interview):
        async def advanced_then_ended(connection_id, **values):
            interview.rails.calls.append(("question_advanced", connection_id, values))
            raise LiveConnectionEnded(409, "connection_ended")

        interview.rails.question_advanced = advanced_then_ended
        interview.rails.holds["prompt_asked"] = asyncio.Event()  # nothing else reaches Rails meanwhile
        openings = [request for request in interview.llm.requests if request["tool_choice"] == "none"]
        await interview.say("Skip please.", Call("next_question", {"answered": False}))
        await interview.idle()
        assert [request for request in interview.llm.requests if request["tool_choice"] == "none"] == openings
        assert interview.calls("finish") == []
        assert interview.ctx.shutdown_reason == "live interview finished"

    scenario(test)


def test_an_error_while_switching_questions_finishes_the_interview_as_failed():
    async def test(interview):
        async def broken_update(_instructions):
            raise RuntimeError("bug")

        interview.runner._agent.update_instructions = broken_update
        await interview.say("Done here.", Call("next_question", {"answered": True}))
        await interview.idle()
        assert interview.calls("finish")[0][1]["reason"] == "failed"

    scenario(test)


def test_an_opening_that_cannot_start_is_tried_again_then_the_interview_fails(monkeypatch):
    import live_interviews.agent as live_agent

    monkeypatch.setattr(live_agent, "OPENING_RETRY_SECONDS", 0.01)

    class BrokenOpenings(Interview):
        def make_session(self, persona):
            super().make_session(persona)
            self.session.failing_openings = 2
            return self.session

    async def go():
        interview = BrokenOpenings()
        await interview.start()
        await settle()
        assert interview.calls("finish") == [("finish", {"reason": "failed", "final_sequence": 1})]
        await interview.close()

    asyncio.run(go())


def test_the_time_warning_waits_until_the_candidate_has_finished_their_turn():
    async def test(interview):
        runner = interview.runner
        runner.tick()
        interview.clock.now = 4.0
        runner.on_user_state_changed(SimpleNamespace(new_state="speaking"))
        runner.on_user_state_changed(SimpleNamespace(new_state="listening"))  # a short pause mid-answer
        interview.clock.now = 5.0
        runner.tick()
        await interview.idle()
        assert interview.room_state["cd.time_warning"] == "true"
        assert not [r for r in interview.llm.requests if "two minutes left" in str(r["last"])]
        interview.clock.now = 9.0  # quiet (since 4.0) longer than the 2.5 s silence length plus LiveKit's grace
        runner.tick()
        await interview.idle()
        assert [r for r in interview.llm.requests if "two minutes left" in str(r["last"])]

    scenario(test, claim=CLAIM.model_copy(update={"session_seconds_left": 122}))


def openings(interview):
    """The replies code asked for with `tool_choice="none"` that asked a question."""
    return [request for request in interview.llm.requests
            if request["tool_choice"] == "none" and "Ask the current question now" in str(request["last"])]


def test_a_follow_up_is_saved_only_once_spoken_with_the_words_spoken():
    async def test(interview):
        await interview.say("I rebuilt the scheduler.", FOLLOW_UP)
        tool_turn = [request for request in interview.llm.requests if request["last"] == "I rebuilt the scheduler."]
        assert len(tool_turn) == 1  # the model replied once (the tool call); no reply of its own after it
        assert interview.llm.requests[-1]["tool_choice"] == "none"  # code asked for the follow-up
        assert interview.calls("prompt_asked")[-1][1]["text"] == "So, What changed after that?"

    scenario(test)


def test_a_follow_up_never_spoken_is_never_saved():
    async def test(interview):
        interview.llm.unspoken_follow_ups = True
        await interview.say("I rebuilt the scheduler.", FOLLOW_UP)
        await interview.say("And then?", Call("next_question", {"answered": True}))
        # No follow-up was saved, and words said before a follow-up is spoken stay with the answer.
        assert [body["kind"] for _name, body in interview.calls("prompt_asked")][:2] == ["opening", "opening"]
        assert interview.calls("answer_finished")[-1] == (
            "answer_finished", {"prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler. And then?"})

    scenario(test)


def test_feedback_is_spoken_by_code_after_the_tool():
    async def test(interview):
        await interview.say("I rebuilt the scheduler.", FEEDBACK)
        assert interview.llm.requests[-1]["tool_choice"] == "none"
        assert "Quick feedback:" in interview.llm.requests[-1]["last"]
        assert "Say what you did yourself." in interview.llm.requests[-1]["last"]

    scenario(test)


def test_keep_listening_saves_nothing_and_asks_for_no_reply():
    async def test(interview):
        before = list(interview.rails.calls)
        await interview.say("So first I looked at the logs, and then, um,", Call("keep_listening"))
        assert interview.rails.calls == before
        assert interview.llm.requests[-1]["last"] == "So first I looked at the logs, and then, um,"

    scenario(test)


def test_a_mid_answer_pause_does_not_split_the_answer():
    async def test(interview):
        await interview.say_late("So first I looked at the logs,", Call("keep_listening"))
        await interview.say("and found a race in the scheduler.", Call("next_question", {"answered": True}))
        assert interview.calls("answer_finished") == [("answer_finished", {
            "prompt_message_id": "opening-0",
            "transcript": "So first I looked at the logs, and found a race in the scheduler."})]

    scenario(test)


def test_moving_on_asks_exactly_one_opening_for_the_next_question():
    async def test(interview):
        before = len(openings(interview))
        await interview.say("Done.", Call("next_question", {"answered": True}))
        assert len(openings(interview)) == before + 1
        assert [body["question_position"] for _name, body in interview.calls("prompt_asked")] == [0, 1]

    scenario(test)


def test_a_retry_asks_exactly_one_opening():
    async def test(interview):
        before = [request for request in interview.llm.requests if request["tool_choice"] == "none"]
        await interview.say("Let me start again.", Call("retry_question"))
        after = [request for request in interview.llm.requests if request["tool_choice"] == "none"]
        assert len(after) == len(before) + 1 and after[-1]["last"] == OPENING_RETRY

    scenario(test)


def test_a_quiet_room_gets_one_check_in_after_twenty_seconds_but_not_while_something_is_pending():
    def check_ins(interview):
        return [request for request in interview.llm.requests if request["last"] == CHECK_IN]

    async def test(interview):
        runner = interview.runner
        runner.tick()
        item_id = turn_committed(runner)  # a transcript is still coming
        interview.clock.now = 25.0
        runner.tick()
        interview.clock.now = 46.0
        runner.tick()
        await interview.idle()
        assert check_ins(interview) == []
        transcript_arrives(runner, "I would cache it.", item_id)
        async with runner._flow_lock:  # a tool step is running
            interview.clock.now = 70.0
            runner.tick()
            interview.clock.now = 95.0
            runner.tick()
        await interview.idle()
        assert check_ins(interview) == []
        interview.clock.now = 100.0
        runner.tick()
        interview.clock.now = 121.0
        runner.tick()
        await interview.idle()
        interview.clock.now = 150.0
        runner.tick()
        await interview.idle()
        assert len(check_ins(interview)) == 1

    scenario(test)


def test_a_transcript_arriving_before_livekit_reports_the_turn_still_joins_its_own_prompt():
    async def test(interview):
        runner = interview.runner
        item_id = turn_committed(runner)
        transcript_arrives(runner, "I rebuilt the scheduler.", item_id)  # before on_user_turn_completed
        runner.candidate_turn_ended()
        await interview.model_calls(Call("next_question", {"answered": True}))
        assert interview.calls("answer_finished") == [("answer_finished", {
            "prompt_message_id": "opening-0", "transcript": "I rebuilt the scheduler."})]

    scenario(test)


def test_a_turn_that_ends_during_a_question_switch_gets_no_reply_and_is_not_an_answer():
    from livekit.agents import StopResponse, llm

    async def test(interview):
        runner = interview.runner
        runner.advance(None, True)  # the model moved on; the switch is queued
        item_id = turn_committed(runner)
        with pytest.raises(StopResponse):  # LiveKit's own reply to the turn is skipped
            await runner._agent.on_user_turn_completed(llm.ChatContext.empty(), llm.ChatMessage(role="user", content=[]))
        transcript_arrives(runner, "Wait, one more thing.", item_id)
        await interview.idle()
        assert interview.calls("answer_finished") == []
        assert [body["question_position"] for _name, body in interview.calls("prompt_asked")] == [0, 1]

    scenario(test)


def test_a_candidate_still_speaking_when_a_switch_starts_keeps_the_microphone_and_gets_the_opening():
    async def test(interview):
        runner = interview.runner
        runner.on_user_state_changed(SimpleNamespace(new_state="speaking"))
        await interview.model_calls(Call("next_question", {"answered": False}))
        assert runner._hearing  # the input is never detached at a switch
        assert [body["question_position"] for _name, body in interview.calls("prompt_asked")] == [0, 1]

    scenario(test)


def test_feedback_then_moving_on_in_one_response_run_in_order():
    async def test(interview):
        await interview.say("I rebuilt the scheduler.", [FEEDBACK, Call("next_question", {"answered": True})])
        assert [name for name, _body in interview.calls()][-4:] == [
            "answer_finished", "feedback_given", "question_advanced", "prompt_asked"]
        spoken = [request["last"] for request in interview.llm.requests if request["tool_choice"] == "none"]
        assert "Quick feedback:" in spoken[-2] and "Ask the current question now" in spoken[-1]

    scenario(test)


def test_feedback_cut_off_before_a_word_is_never_saved():
    async def test(interview):
        interview.llm.unspoken_feedback = True
        await interview.say("I rebuilt the scheduler.", FEEDBACK)
        assert interview.calls("feedback_given") == []
        assert interview.calls("answer_finished")  # the answer itself is saved

    scenario(test)


def test_end_interview_after_the_model_already_ended_answers_promptly():
    async def test(interview):
        interview.llm.plan.append(Call("end_interview", {"answered": False}))
        interview.session.generate_reply()
        await asyncio.sleep(0.05)
        assert await asyncio.wait_for(interview.press_end(), 5) == "ended"
        assert [body["reason"] for _name, body in interview.calls("finish")] == ["ended_by_candidate"]

    scenario(test)


def test_a_tool_call_after_the_interview_started_ending_does_nothing():
    async def test(interview):
        await interview.say("I rebuilt the scheduler.", Say("Mm-hm."))
        interview.runner.end("time_limit", speak=False)
        assert interview.runner.follow_up(None, "What changed?", True) is None  # no ToolError, no reply
        assert interview.runner.advance(None, True) is None
        await interview.idle()
        assert interview.calls("question_advanced") == []

    scenario(test)
