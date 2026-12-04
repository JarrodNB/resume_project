"""Run one live interview room: the model-led interviewer, its tools, Rails reports and hard limits.

This is the LiveKit adapter. The interviewer model runs the conversation; code records what it does
and enforces the limits Rails and the product set. One `LiveInterviewerAgent` runs the whole
interview. When a question starts (the first, the next, or the same one again) its instructions
are replaced with the shared interview instructions plus only that question, its conversation is
emptied once, and code asks it to ask the question.

The model decides everything conversational: whether the candidate has finished or only paused,
whether to follow up, when to coach, answering the candidate's questions and hints. Its tools
(`keep_listening`, `ask_follow_up`, `give_feedback`, `retry_question`, `next_question`,
`end_interview`) record what it decided and ask for no reply of their own; code then has the model
speak the follow-up, the feedback, the next question or the goodbye with a separate reply that may
call no tool, so a follow-up is saved only once it has been asked. The tools check only structure
and limits (live_interviews/question_state.py) and refuse with a ToolError that says what to do
instead. Code never judges what the candidate meant. The room has no coaching buttons. The session
clock, the live budget (a heartbeat's `wrap_up`), a quiet room, a candidate who stays away and End
interview (the room's only choice, the `interview.choose` RPC) end the interview from code, with a
goodbye when anyone is there to hear it. A quiet room gets one short check-in first.

The tools' steps, and what code says after them, run strictly one at a time in the order the model
called them. Every reply code asks for must start playing within a bound, or is asked for once more
and then fails the interview, so nothing waits forever. While code is about to speak (a question
switch, a reply not started yet), LiveKit's own reply to a candidate turn is skipped; the microphone
itself stays on.

The candidate's answers are their own transcribed words. Each committed turn is stamped, by its
conversation item id, with the prompt open when it was committed, and its transcript joins that
prompt's answer whenever it arrives (see question_state.py); a step waits briefly for transcripts
still coming, so the last words of an answer are not lost. Reports, heartbeats and the finish go to
Rails in order through one delivery task (live_interviews/reporter.py).

LiveKit takes the turns on the worker (client-side turn-taking): a Silero voice activity detector
hears the candidate, their turn ends after the quiet their "Silence length" setting picks, OpenAI's
own turn detection is off, and LiveKit's adaptive interruption tells a listener's "mm-hm" from a
real cut-in. It never records audio and never logs spoken text. The behaviour is described in
docs/architecture/interview-sessions.md, "Live conversation mode".
"""

import asyncio
import contextlib
import json
import logging
import math
import time
from dataclasses import dataclass
from typing import Literal

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentStateChangedEvent,
    CloseEvent,
    ConversationItemAddedEvent,
    RunContext,
    StopResponse,
    ToolError,
    UserStateChangedEvent,
    function_tool,
    inference,
    llm,
    room_io,
)
from livekit.agents.voice.events import CloseReason
from openai.types.realtime import AudioTranscription
from openai.types.realtime.realtime_audio_config_input import NoiseReduction
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict

from live_interviews.client import HeartbeatReply, LiveConnectionClaim
from live_interviews.instructions import (
    build_live_instructions,
    live_question_blocks,
    question_instructions,
)
from live_interviews.question_state import LiveQuestionState, Resume, StepRefused
from live_interviews.reporter import SERVER_ERROR_DELAYS, LiveReporter
from live_interviews.reports import (
    ConnectionEnded,
    FinishReason,
    ProgressNotSaved,
    PromptReceipt,
    ReporterEvent,
    ReportFinish,
    SendHeartbeat,
)
from live_interviews.settings import PERSONA_VOICES, REALTIME_MODEL, TRANSCRIPTION_MODEL
from live_interviews.usage import LiveUsageTotals
from prompts.live_interviewer_instructions import LIVE_INTERVIEWER_PROMPT_VERSION
from prompts.live_interviewer_turns import (
    CHECK_IN,
    CLOSING,
    OPENING_FIRST,
    OPENING_NEXT,
    OPENING_RETRY,
    RESUME_OPENING,
    RESUME_UNHEARD,
    TIME_WARNING,
    WELCOME_BACK,
    ask_follow_up_instructions,
    feedback_instructions,
)
from telemetry.provider_costs import record_provider_cost
from telemetry.tracing import record_prompt_version

logger = logging.getLogger(__name__)


class LiveDispatch(BaseModel):
    """The job metadata Rails puts in the join token: identities only, never content."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    interview_session_id: str
    live_connection_id: str


# The candidate's "Silence length" answer setting (Quick, Normal, Patient), which the browser
# publishes as this participant attribute: how long they stay quiet before their turn ends.
SILENCE_ATTRIBUTE = "cd.silence_seconds"
SILENCE_CHOICES_MS = {"1.5": 1_500, "2.5": 2_500, "4": 4_000}
DEFAULT_SILENCE_MS = 2_500  # Normal, until the browser says otherwise

# Talking over the interviewer (LiveKit's interruption options). Sound from the candidate must last
# this long before it pauses the interviewer, and a pause with no real turn after it (noise, a
# cough) resumes the interviewer this long after the candidate went quiet.
INTERRUPTION_MIN_SECONDS = 0.5
FALSE_INTERRUPTION_SECONDS = 2.0

INTERVIEW_LANGUAGE = "en"  # ISO-639-1: the only language live interviews are held in

# How long leaving (and End interview's RPC answer) waits for reports still on their way to Rails.
# The browser's End wait (LIVE_END_AGENT_TIMEOUT_MS in apps/web useLiveInterviewRoom.ts) must stay
# above it: LiveKit cancels this RPC handler at the caller's response timeout.
DELIVERY_WAIT_SECONDS = 30.0
ROOM_STATE_SLOW_SECONDS = 5.0  # a room state publish this slow is logged (and still awaited)
# A tool that saves an answer waits at most this long for transcripts of candidate turns that have
# ended but not been transcribed yet (the realtime model transcribes each turn after it ends).
TRANSCRIPT_WAIT_SECONDS = 3.0
CLOSING_WAIT_SECONDS = 20.0  # the goodbye may take this long before the interview finishes anyway
AWAY_GRACE_SECONDS = 120  # how long the agent waits for a candidate whose connection dropped
WARNING_SECONDS = 120  # counted seconds left when the interviewer warns once
CLOCK_PUBLISH_SECONDS = 5  # the room's time left is refreshed about this often
# A candidate turn whose transcript has not arrived this long after it ended never will (its
# transcription failed); it is forgotten so later tools do not wait for it.
TURN_STALE_SECONDS = 10.0
# After the candidate goes quiet, LiveKit ends (and commits) their turn after their silence length;
# a turn it has not ended this much later was dropped (a listener's "mm-hm").
TURN_END_GRACE_SECONDS = 1.5
OPENING_RETRY_SECONDS = 1.0  # wait before asking a question again whose opening could not start
AFTER_TOOL_WAIT_SECONDS = 15.0  # longest wait for a tool's own response to end before what follows
SPEECH_SETTLE_SECONDS = 10.0  # longest wait for speech in flight to end before a question switch
REPLY_START_SECONDS = 10.0  # a reply code asks for must start playing within this (candidate quiet time)
REPLY_PLAYOUT_SECONDS = 120.0  # and end within this
ADVANCE_DELIVERY_SECONDS = 5.0  # longest wait for Rails to take a move before the next question is asked
CHECK_IN_SECONDS = 20  # of a quiet room (nobody speaking, nothing pending) before the interviewer checks in once
IDLE_SECONDS = 240  # of a quiet room before the interview closes as idle


def endpointing(silence_ms: int) -> dict:
    """LiveKit's endpointing options: the candidate's turn ends after `silence_ms` of quiet.

    With VAD turn detection and no turn-detector model, LiveKit waits exactly `min_delay` after
    the candidate's last speech before it ends the turn (livekit-agents `voice/audio_recognition.py`,
    `_run_eou_detection`); `max_delay` is only read by a turn-detector model, and is set the same
    so the setting has one meaning. Fixed, not dynamic: the candidate chose the length."""
    seconds = silence_ms / 1000
    return {"mode": "fixed", "min_delay": seconds, "max_delay": seconds}


def live_vad() -> inference.VAD:
    """The Silero voice activity detector that hears the candidate speak.

    LiveKit 1.9 bundles Silero in its native `livekit-local-inference` package, so nothing is
    downloaded. The worker builds it once per process at prewarm; each session opens its own stream.
    It runs on the worker's CPU."""
    return inference.VAD(model="silero")


def agent_session_options(vad) -> dict:
    """Keyword arguments for `AgentSession` beside the model: LiveKit takes the candidate's turns.

    `vad` (from `live_vad`) hears speech and `turn_detection="vad"` ends a turn after the candidate's
    chosen quiet (`endpointing`). With a VAD and VAD turn detection, LiveKit takes turns itself and
    OpenAI's server turn detection stays off (livekit-agents `voice/agent_activity.py`,
    `_resolve_rt_turn_detection_enabled`); the realtime model is also built without it.

    Talking over the interviewer is LiveKit's: sound pauses the interviewer's audio, a pause with no
    real turn after it resumes it, and a real cut-in stops it. `mode: "adaptive"` adds LiveKit's
    interruption model, which tells a listener's "mm-hm" from a cut-in. It runs on LiveKit Cloud,
    signed with LIVEKIT_API_KEY/LIVEKIT_API_SECRET; when it is unavailable LiveKit falls back to
    VAD interruption without failing the session (`_fallback_to_vad_interruption`)."""
    return {"vad": vad, "turn_handling": {
        "turn_detection": "vad",
        "endpointing": endpointing(DEFAULT_SILENCE_MS),
        "interruption": {"mode": "adaptive", "min_duration": INTERRUPTION_MIN_SECONDS,
                         "resume_false_interruption": True, "false_interruption_timeout": FALSE_INTERRUPTION_SECONDS},
    }}


def realtime_model_options(persona: str) -> dict:
    """Keyword arguments for `openai.realtime.RealtimeModel`: model, persona voice, no server turn
    detection, noise reduction and input transcription (for captions and saved answers).

    OpenAI's turn detection is off (`turn_detection=None`): LiveKit ends the candidate's turns on
    the worker and commits each turn's audio. OpenAI still transcribes each committed turn.
    Far-field noise reduction filters room noise and the interviewer's own voice from laptop
    speakers before transcription. Transcription is told the language: without it, noise or echo
    could come back as words in another language."""
    return {
        "model": REALTIME_MODEL,
        "voice": PERSONA_VOICES[persona],
        "turn_detection": None,
        "input_audio_noise_reduction": NoiseReduction(type="far_field"),
        "input_audio_transcription": AudioTranscription(model=TRANSCRIPTION_MODEL, language=INTERVIEW_LANGUAGE),
    }


@dataclass
class _PendingTurn:
    """A candidate turn LiveKit ended whose transcript has not arrived: when it ended, the prompt open
    then (its words join that prompt's answer), and whether a tool already gave up waiting for it."""

    ended_at: float
    prompt: PromptReceipt | None
    waited_out: bool = False


@dataclass(frozen=True)
class Ending:
    """Why the interview is ending (None: Rails ended it, or the session closed, so just leave) and
    whether a goodbye is said first."""

    reason: FinishReason | None
    speak: bool = True


Phase = Literal["starting", "interviewing", "closing", "ended"]


class LiveInterviewRunner:
    """One live interview's state outside the model: the question, the clock, Rails delivery and the room.

    The interviewer agent's `on_enter` calls `start_interview`; after that each question starts when
    a tool (`next_question`, `retry_question`) asks for it. Tools, LiveKit callbacks, the clock and
    the room's RPC all act through this object.
    Nothing here waits for Rails or for LiveKit's room attributes: reports, heartbeats and the
    finish join one ordered delivery queue, and the newest room state is published by its own task.
    """

    def __init__(self, *, session, rails, claim: LiveConnectionClaim, room, leave, base_instructions: str,
                 questions: tuple[str, ...], clock=time.monotonic,
                 delivery_wait_seconds: float = DELIVERY_WAIT_SECONDS,
                 transcript_wait_seconds: float = TRANSCRIPT_WAIT_SECONDS):
        self._session, self._room, self._leave, self._clock = session, room, leave, clock
        self._claim, self._base_instructions, self._questions = claim, base_instructions, questions
        self._delivery_wait_seconds, self._transcript_wait_seconds = delivery_wait_seconds, transcript_wait_seconds
        self.state = LiveQuestionState(question_total=claim.question_total, answer_cap=claim.answer_cap,
                                       position=claim.current_question_position)
        self._phase: Phase = "starting"
        self._ending: Ending | None = None  # set once the interview starts ending; tools refuse from then on
        self._question_open = False  # a question is under way; false while moving to the next one
        self._question_seq = 0  # counts question starts, so a step for an earlier one never applies
        self._close_started = False
        self._finish_started = False
        self.finished = False  # Rails accepted the finish
        self._left = False
        # The clock and heartbeats.
        self._seconds_left = float(claim.session_seconds_left)
        self._counted = 0.0  # counted seconds so far in this connection
        self._billed = 0  # whole counted seconds already sent in heartbeats
        self._sequence = claim.heartbeat_sequence
        self._last_tick: float | None = None
        self._warned = self._warning_due = False
        self._away_since: float | None = None
        self._quiet_since: float | None = None
        self._checked_in = False
        # Speaking and hearing.
        self._interviewer_state = "initializing"
        self._candidate_speaking = False
        self._hearing = False
        self._session.input.set_audio_enabled(False)  # nothing is heard until the first question is asked
        self._silence_ms = DEFAULT_SILENCE_MS
        # Committed candidate turns (their conversation item ids) whose transcripts have not arrived.
        self._pending_items: dict[str, _PendingTurn] = {}
        self._transcript_arrived = asyncio.Event()
        self._candidate_quiet_since: float | None = clock()  # None while the candidate is speaking
        self._uncommitted_speech = False  # the candidate spoke since their last turn was committed
        self._flow_lock = asyncio.Lock()  # the question's start and each tool's step run one at a time, in order
        self._moving = False  # a move to another question (or the end) is queued: tools do nothing meanwhile
        self._reply_waiting = False  # a reply code asked for has not started playing yet
        self._speech_seq: dict[int, int] = {}  # id(SpeechHandle) -> the question it was created for
        self._end_now = False  # End interview: no goodbye, even one already playing
        self._agent: Agent | None = None
        self.on_first_words = None  # called once, when the interviewer first starts speaking
        # The room.
        self._published_seconds = -1
        self._room_state_wanted: dict[str, str] | None = None
        self._room_state_task: asyncio.Task | None = None
        # Rails.
        self._deliveries: asyncio.Queue = asyncio.Queue()
        self._delivery_task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._reporter = LiveReporter(rails, claim.live_connection_id, usage_totals=self.usage_totals,
                                      on_event=self._rails_event)

    def usage_totals(self) -> LiveUsageTotals:
        """The session's running provider usage so far."""
        return LiveUsageTotals.from_model_usage(self._session.usage.model_usage, realtime_model=REALTIME_MODEL,
                                                transcription_model=TRANSCRIPTION_MODEL)

    def _spawn(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ----- Running the questions -----
    # The flow is strictly sequential: the question's start, each tool's step and what code says
    # after it run one at a time, in the order the model called the tools (`_flow_lock`), each to
    # the end of its speech. A tool only checks its step and queues it; it returns nothing, so
    # LiveKit asks the model for no reply of its own (a tool output of None is
    # `reply_required=False`: livekit-agents `voice/generation.py`, `make_tool_output`; then
    # `voice/agent_activity.py`, `_realtime_generation_task_impl`, creates no tool reply, and the
    # OpenAI realtime model never replies to tool output by itself, `auto_tool_reply_generation=False`
    # in `llm/_realtime/openai.py`).

    async def start_interview(self, agent: Agent) -> None:
        """Start the claimed question (from the interviewer's `on_enter`, without waiting for it). A
        fresh agent that takes over a question in progress resumes it: it asks it again if nothing
        was answered, and otherwise (answers it never heard) asks whether the candidate wants
        another go or to move on."""
        self._agent = agent
        claim = self._claim
        opening, resume = OPENING_FIRST, None
        if claim.current_prompt_kind is not None:
            unheard = (claim.current_prompt_kind == "follow_up" or claim.current_prompt_answered
                       or claim.current_question_answer_count > 0 or claim.current_question_feedback_given)
            resume = Resume(retries=claim.current_question_retry_count, answered=claim.current_question_answer_count,
                            unheard=unheard)
            opening = RESUME_UNHEARD if unheard else RESUME_OPENING
        elif claim.current_question_retry_count:
            resume = Resume(retries=claim.current_question_retry_count)
        self._moving = True  # no tool may act, and LiveKit makes no reply of its own, until the opening
        position = claim.current_question_position
        self._spawn(self._in_flow(lambda: self._start_question(position, opening, resume)))

    async def _in_flow(self, step) -> None:
        """Run one step of the flow after the ones queued before it. Any error in it (a realtime
        error, a bug) finishes the interview as `failed` instead of leaving the room silent."""
        async with self._flow_lock:
            try:
                await _awaited(step())
            except Exception as error:  # noqa: BLE001 - Rails must hear about any failure
                logger.error("Live interview step failed: %s", type(error).__name__)
                self.end("failed", speak=False)

    async def _start_question(self, position: int, opening: str, resume: Resume | None = None) -> None:
        """Start a question (the first, the next, or the same one again): give the model only this
        question's instructions, empty its conversation once, then have it ask the question.

        It first waits until no speech is in flight (`AgentSession.current_speech`), so the
        instruction and conversation updates never race a response. LiveKit makes no reply of its
        own meanwhile (`suppress_auto_reply`). The conversation is emptied with one
        `update_chat_ctx`, which LiveKit turns into deletes for exactly the items the realtime
        session holds (`RealtimeSession._create_update_chat_ctx_events` diffs against
        `_remote_chat_ctx`, its copy of the server's conversation), so no delete names an item that
        is gone. The candidate's microphone stays on throughout: their words during the switch are
        stamped with no prompt (the old one is closed) and are dropped."""
        if self._ending is not None or self._left:
            return
        await self._wait_until_nothing_is_spoken()
        state = self.state
        state.start_question(position, resume)
        self._question_seq += 1
        self._phase = "interviewing"
        self._publish_room_state()
        await self._agent.update_instructions(question_instructions(
            self._base_instructions, questions=self._questions, position=position, total=state.question_total,
            answer_cap=state.answer_cap, retries_left=state.retries_left))
        try:
            await self._agent.update_chat_ctx(llm.ChatContext.empty())
        except llm.RealtimeError as error:  # the model just keeps the earlier turns (costlier, still correct)
            logger.warning("Live conversation not emptied for the new question: %s", type(error).__name__)
        if self._ending is not None:
            return
        receipt = state.prompt
        records_opening = opening != RESUME_UNHEARD

        def spoken(speech) -> None:
            if records_opening and receipt is self.state.prompt:
                self._deliver_all(self.state.opening_spoken(_spoken_text(speech)))
            self.hear_the_candidate()

        self._moving, self._question_open = False, True
        await self._speak(opening, on_done=spoken)

    async def _wait_until_nothing_is_spoken(self) -> None:
        """Wait (bounded) until no reply is playing or queued; past the bound, cut it off."""
        deadline = asyncio.get_running_loop().time() + SPEECH_SETTLE_SECONDS
        while self._session.current_speech is not None and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)
        if self._session.current_speech is not None:
            logger.warning("Live speech still playing at a question switch; cut off")
            self._interrupt()

    async def _speak(self, instructions: str, *, on_start=None, on_done=None, tool_choice="none",
                     allow_interruptions: bool = True, fail_interview: bool = True) -> None:
        """Have the model speak one reply code asked for, and wait until it ends.

        Every such reply has a bounded start: if it has not started playing within
        `REPLY_START_SECONDS` of the candidate not speaking (an interruptible reply waits for them
        to be quiet, `_realtime_reply_task`), it is cut off and asked for once more; if that fails
        too, the interview finishes as `failed` (`fail_interview`), so nothing waits forever.
        `on_start()` runs once the reply is playing, `on_done(speech)` once it has ended (with None
        when it never started)."""
        for attempt in range(2):
            if self._left:
                return
            try:
                handle = self._session.generate_reply(instructions=instructions, tool_choice=tool_choice,
                                                      allow_interruptions=allow_interruptions)
            except RuntimeError as error:
                logger.warning("Live reply could not start (attempt %d): %s", attempt + 1, type(error).__name__)
                await asyncio.sleep(OPENING_RETRY_SECONDS)
                continue
            self._speech_seq[id(handle)] = self._question_seq
            self._reply_waiting = True
            try:
                started = await self._wait_started(handle)
            finally:
                self._reply_waiting = False
            if not started:
                logger.warning("Live reply did not start in time (attempt %d)", attempt + 1)
                with contextlib.suppress(RuntimeError):
                    handle.interrupt(force=True)
                continue
            if on_start is not None and (not handle.done() or _spoken_text(handle)):
                on_start()
            with contextlib.suppress(TimeoutError, RuntimeError):
                await asyncio.wait_for(handle.wait_for_playout(), REPLY_PLAYOUT_SECONDS)
            if on_done is not None:
                on_done(handle)
            return
        if on_done is not None:
            on_done(None)
        if fail_interview:
            self.end("failed", speak=False)

    async def _wait_started(self, handle) -> bool:
        """Whether the reply started playing (or already ended) before the bound; the time the
        candidate spends speaking does not count, since the reply waits for them."""
        waited = 0.0
        while waited < REPLY_START_SECONDS:
            if handle.done() or (self._interviewer_state == "speaking" and self._session.current_speech is handle):
                return True
            await asyncio.sleep(0.1)
            if not self._candidate_speaking:
                waited += 0.1
        return handle.done()

    async def _close(self, ending: Ending) -> None:
        """Say goodbye (when someone is there and it fits) and finish with Rails. Once only."""
        if self._close_started:
            return
        self._close_started = True
        reason = ending.reason
        if reason is None or self._reporter.ended:  # Rails ended it, or the session closed: just leave
            self._leave_soon()
            return
        self._phase = "closing"
        self.stop_hearing_the_candidate()
        self._publish_room_state()
        if ending.speak and self._away_since is None and reason in CLOSING and not self._end_now:
            # The goodbye can't be cut off by the candidate, so it never waits for them to be quiet.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._speak(CLOSING[reason], allow_interruptions=False, fail_interview=False),
                                       CLOSING_WAIT_SECONDS + REPLY_START_SECONDS)
        self._finish(reason)

    def _finish(self, reason: FinishReason) -> None:
        """Report the final heartbeat and the finish, then leave once they are delivered. Once only."""
        if self._finish_started:
            return
        self._finish_started = True
        heartbeat = self._heartbeat(final=True)
        self._phase = "ended"
        self.stop_hearing_the_candidate()
        self._deliver(heartbeat)
        self._deliver(ReportFinish(reason, final_sequence=heartbeat.sequence))
        self._publish_room_state()
        self._leave_soon()

    def end(self, reason: FinishReason, *, speak: bool) -> None:
        """End the interview from code (a limit, End interview, Rails, a failure): save what was
        heard, stop the interviewer, say goodbye when it fits and finish."""
        if self._ending is not None or self._finish_started or self._left:
            return
        ending = self._ending = Ending(reason, speak)  # tools do nothing from now on
        self._question_open = False
        self._deliver_all(self.state.stop())
        self._interrupt()
        self._spawn(self._close(ending))

    def suppress_auto_reply(self) -> bool:
        """LiveKit replies to each ended candidate turn by itself, except while the next words are
        code's: a question switch, a reply code asked for that has not started yet, or the end."""
        return self._moving or self._reply_waiting or self._ending is not None or self._phase != "interviewing"

    # ----- The interviewer's tools -----

    def _tool_seq(self, handle) -> int | None:
        """The question this tool call belongs to, or None when it no longer applies: it came from a
        response started for an earlier question (`speech_created` recorded which), the interview
        is moving to another question or ending. A stale call does nothing and asks for no reply."""
        seq = self._speech_seq.get(id(handle), self._question_seq) if handle is not None else self._question_seq
        if seq != self._question_seq or self._moving or self._ending is not None or not self._question_open:
            logger.info("Live tool call ignored: its question is over")
            return None
        return seq

    def _check(self, check) -> None:
        try:
            check()
        except StepRefused as refusal:
            logger.info("Live tool refused")
            raise ToolError(str(refusal)) from None

    def follow_up(self, handle, question: str, answered: bool) -> None:
        if (seq := self._tool_seq(handle)) is None:
            return
        pending = self._awaited_turns_pending()
        self._check(lambda: self.state.check_follow_up(question, answered=answered, transcripts_pending=pending))

        async def run() -> None:
            reports, receipt = self.state.follow_up(question, answered=answered)
            self._deliver_all(reports)

            def done(speech) -> None:
                self._deliver_all(self.state.follow_up_spoken(receipt, _spoken_text(speech) if speech else ""))

            await self._speak(ask_follow_up_instructions(question.strip()),
                              on_start=lambda: self._deliver_all(self.state.follow_up_started(receipt)), on_done=done)

        self._queue(handle, seq, run)

    def feedback(self, handle, strength: str, fix: str, answered: bool) -> None:
        if (seq := self._tool_seq(handle)) is None:
            return
        pending = self._awaited_turns_pending()
        self._check(lambda: self.state.check_feedback(strength, fix, answered=answered, transcripts_pending=pending))

        async def run() -> None:
            self._deliver_all(self.state.feedback(strength, fix, answered=answered))
            reported = []

            def started() -> None:
                if not reported:
                    reported.append(True)
                    self._deliver_all(self.state.feedback_spoken(strength, fix))

            def done(speech) -> None:  # a reply that ended with words but was never seen playing
                if speech is not None and _spoken_text(speech):
                    started()

            await self._speak(feedback_instructions(strength.strip(), fix.strip(),
                                                    last_question=self.state.last_question),
                              on_start=started, on_done=done)

        self._queue(handle, seq, run)

    def retry(self, handle) -> None:
        if (seq := self._tool_seq(handle)) is None:
            return
        self._check(self.state.check_retry)
        self._moving = True

        async def run() -> None:
            self._deliver_all(self.state.retry())
            await self._start_question(self.state.position, OPENING_RETRY)

        self._queue(handle, seq, run)

    def advance(self, handle, answered: bool) -> None:
        if (seq := self._tool_seq(handle)) is None:
            return
        self._moving = True

        async def run() -> None:
            self._deliver_all(self.state.advance(answered=answered))
            await self._advance_delivered()  # Rails may refuse it (or have ended the connection)
            if self.state.last_question:
                self._ending = Ending("completed")
                await self._close(self._ending)
            else:
                await self._start_question(self.state.position + 1, OPENING_NEXT)

        self._queue(handle, seq, run)

    async def _advance_delivered(self) -> None:
        """Wait (briefly) for the reports just queued to reach Rails before the next question is
        asked: a refused advance or an ended connection must stop the interview, not be talked over."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._deliveries.join(), ADVANCE_DELIVERY_SECONDS)

    def end_by_model(self, handle, answered: bool) -> None:
        if (seq := self._tool_seq(handle)) is None:
            return
        self._moving = True

        async def run() -> None:
            self._deliver_all(self.state.stop(answered=answered))
            self._ending = Ending("ended_by_candidate")
            await self._close(self._ending)

        self._queue(handle, seq, run, ending=True)

    def _queue(self, handle, seq: int, run, *, ending: bool = False) -> None:
        """Run a tool's step after the steps queued before it, once the tool's own response has
        ended, after the candidate's ended turns are transcribed, and only if the question is still
        the same and nothing has started ending the interview meanwhile."""
        async def step() -> None:
            if handle is not None:
                with contextlib.suppress(TimeoutError, RuntimeError):
                    await asyncio.wait_for(handle.wait_for_playout(), AFTER_TOOL_WAIT_SECONDS)
            await self.wait_for_transcripts()
            if self._left or seq != self._question_seq or (self._ending is not None and not ending):
                return
            try:
                await run()
            except StepRefused:  # an earlier step in the same response changed what is allowed
                logger.info("Live tool step no longer allowed; skipped")
                self._moving = False

        self._spawn(self._in_flow(step))

    # ----- Hearing the candidate -----

    def candidate_turn_ended(self) -> None:
        """LiveKit ended a candidate turn and committed its audio (its transcript comes later)."""
        self._uncommitted_speech = False

    def on_remote_item_added(self, event) -> None:
        """Realtime callback (`RealtimeSession` "remote_item_added"): OpenAI added a conversation item.
        A user item is a committed candidate turn; its transcript arrives later as a conversation
        item with the same id (livekit-agents `llm/_realtime/openai.py`, `_handle_conversion_item_added`
        and `_handle_conversion_item_input_audio_transcription_completed`; `voice/agent_activity.py`,
        `_on_input_audio_transcription_completed` builds the message with `id=ev.item_id`). The turn is
        stamped here with the prompt open now, so its words join that prompt whatever order the
        transcript, the reply and any tool arrive in."""
        item = getattr(event, "item", None)
        if isinstance(item, llm.ChatMessage) and item.role == "user":
            self._pending_items[item.id] = _PendingTurn(self._clock(), self._stamp())
            self._transcript_arrived.clear()

    def _stamp(self) -> PromptReceipt | None:
        """The prompt a candidate turn committed now belongs to: none once the model has decided to
        move on (or the interview is ending), so words said during a switch are never an answer."""
        return None if self._moving or self._ending is not None else self.state.open_prompt()

    def _forget_stale_turns(self) -> None:
        """Turns whose transcripts never came (their transcription failed) stop being waited for."""
        now = self._clock()
        for item_id in [item_id for item_id, turn in self._pending_items.items()
                        if now - turn.ended_at > TURN_STALE_SECONDS]:
            del self._pending_items[item_id]

    async def wait_for_transcripts(self) -> None:
        """Wait (briefly) until every committed candidate turn's transcript has arrived. Turns still
        missing at the end of the wait are no longer waited for, but keep their stamp, so a
        transcript that comes later still goes to its own (by then closed) prompt."""
        self._forget_stale_turns()
        if self._awaited_turns_pending():
            try:
                async with asyncio.timeout(self._transcript_wait_seconds):
                    while self._awaited_turns_pending():
                        self._transcript_arrived.clear()
                        await self._transcript_arrived.wait()
            except TimeoutError:
                logger.warning("Live candidate transcript did not arrive; saving without it")
                for turn in self._pending_items.values():
                    turn.waited_out = True

    def _awaited_turns_pending(self) -> bool:
        return any(not turn.waited_out for turn in self._pending_items.values())

    def on_conversation_item_added(self, event: ConversationItemAddedEvent) -> None:
        """LiveKit callback: a final candidate transcript joins the answer of the prompt that was
        open when its turn was committed (matched by item id). A transcript with no committed turn
        on record (a text turn, or one whose item event was missed) joins the prompt open now."""
        item = event.item
        if not (isinstance(item, llm.ChatMessage) and item.role == "user"):
            return
        pending = self._pending_items.pop(item.id, None)
        prompt = pending.prompt if pending is not None else self._stamp()
        self._transcript_arrived.set()
        if self._phase == "interviewing":
            self.state.heard(item.text_content or "", prompt)

    def on_speech_created(self, event) -> None:
        """LiveKit callback: a reply was created; remember which question it belongs to, so a tool it
        calls after the interview moved on does nothing (`_tool_seq`)."""
        handle = getattr(event, "speech_handle", None)
        if handle is not None:
            self._speech_seq.setdefault(id(handle), self._question_seq)
            if len(self._speech_seq) > 200:  # keep only recent replies
                for key in list(self._speech_seq)[:100]:
                    del self._speech_seq[key]

    def hear_the_candidate(self) -> None:
        """Pass the candidate's microphone to the model once the first question has been asked.
        Until then the model hears nothing: a "hello" as the room opened once got a made-up question."""
        if not self._hearing:
            self._session.input.set_audio_enabled(True)
            self._hearing = True

    def stop_hearing_the_candidate(self) -> None:
        """From the closing on, the model hears nothing: the goodbye is the last thing said."""
        if self._hearing:
            self._session.input.set_audio_enabled(False)
            self._hearing = False

    # ----- LiveKit and room callbacks -----

    def on_agent_state_changed(self, event: AgentStateChangedEvent) -> None:
        """LiveKit callback: keep the interviewer's state for quiet-room timing and report the first
        words. (The input audio is never cleared here: a clear could drop the first words of a
        candidate who had just started speaking, before the VAD reported it.)"""
        if event.new_state == "speaking" and self.on_first_words is not None:
            first_words, self.on_first_words = self.on_first_words, None
            first_words()
        self._interviewer_state = event.new_state
        self._quiet_since = None

    def on_user_state_changed(self, event: UserStateChangedEvent) -> None:
        """LiveKit callback: the VAD heard the candidate start or stop speaking."""
        self._candidate_speaking = event.new_state == "speaking"
        if self._candidate_speaking:
            self._uncommitted_speech, self._candidate_quiet_since = True, None
        elif self._candidate_quiet_since is None:
            self._candidate_quiet_since = self._clock()
        self._quiet_since = None
        self._checked_in = False

    def _candidate_settled(self, now: float) -> bool:
        """The candidate is not mid-turn: quiet, and any speech since their last turn was committed
        by LiveKit, or they have been quiet long enough that LiveKit ended or dropped that turn."""
        if self._candidate_speaking or self._candidate_quiet_since is None:
            return False
        settle = self._silence_ms / 1000 + TURN_END_GRACE_SECONDS
        return not self._uncommitted_speech or now - self._candidate_quiet_since >= settle

    def on_participant_connected(self, participant: rtc.RemoteParticipant) -> None:
        """Room callback: the candidate (any participant that is not an agent) joined or rejoined."""
        if participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
            return
        self.use_silence_choice(participant)
        if self._away_since is None:
            return
        self._away_since, self._last_tick, self._quiet_since = None, self._clock(), None
        if self._phase == "interviewing":
            self._reply(WELCOME_BACK)

    def on_participant_disconnected(self, participant: rtc.RemoteParticipant) -> None:
        """Room callback: the candidate left; the agent waits for them (the clock stops)."""
        if participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT and self._away_since is None:
            self._away_since = self._clock()

    def candidate_absent(self) -> None:
        """A fresh agent joined a room with nobody in it: wait for the candidate as if they had left."""
        self._away_since = self._clock()

    def use_silence_choice(self, participant) -> None:
        """Apply the candidate's "Silence length" setting from their participant attribute. Values
        outside the three choices are ignored."""
        if participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
            return
        silence_ms = SILENCE_CHOICES_MS.get(participant.attributes.get(SILENCE_ATTRIBUTE, ""))
        if silence_ms is None or silence_ms == self._silence_ms:
            return
        try:
            self._session.update_options(endpointing_opts=endpointing(silence_ms))
            self._silence_ms = silence_ms
        except Exception as error:  # noqa: BLE001 - the interview goes on with the earlier setting
            logger.warning("Live silence setting not applied: %s", type(error).__name__)

    def on_participant_attributes_changed(self, _changed: dict[str, str], participant) -> None:
        self.use_silence_choice(participant)

    def on_session_close(self, event: CloseEvent) -> None:
        """LiveKit callback: the AgentSession closed. Only an unrecoverable model error finishes the
        interview (as `failed`). Any other close we did not cause (the job shutting down when the
        agent's room connection drops) leaves without finishing, so the candidate can rejoin or a
        fresh agent can take over; Rails' recovery ends it if nobody comes back."""
        if self._left:
            return
        logger.warning("Live AgentSession closed: %s %s", event.reason.value,
                       type(event.error).__name__ if event.error else "")
        if event.reason == CloseReason.ERROR:
            self._deliver_all(self.state.stop())
            self._finish("failed")
            return
        self._leave_soon()

    async def choose(self, data: rtc.RpcInvocationData) -> str:
        """The room's `interview.choose` RPC, used only for End interview (`{"option": "end"}`): it
        saves what was heard and finishes, and answers `ended` once Rails accepted the finish."""
        try:
            choice = json.loads(data.payload)
            option = choice.get("option")
        except (ValueError, AttributeError):
            option = None
        if option != "end":
            raise rtc.RpcError(2001, "Unknown interview option")
        if self._ending is not None:  # already ending (the model ended it, or a limit): stop the goodbye now
            self._end_now = True
            self._interrupt()
        self.end("ended_by_candidate", speak=False)
        await self._finish_queued()
        await self.delivered()  # the finish answers this choice
        if not self.finished and not self._reporter.ended:
            raise rtc.RpcError(2002, "The interview could not be finished")
        return "ended"

    async def _finish_queued(self) -> None:
        """Wait (bounded) until the finish is queued for Rails (the question loop queues it)."""
        deadline = asyncio.get_running_loop().time() + self._delivery_wait_seconds
        while not self._finish_started and not self._reporter.ended and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)

    def _reply(self, instructions: str) -> None:
        """Have the model reply now (a time warning, a check-in, a welcome back); it may call tools.
        Bounded like every reply code asks for, but optional: one that never starts is just logged."""
        self._spawn(self._speak(instructions, tool_choice="auto", fail_interview=False))

    def _interrupt(self) -> None:
        try:
            self._session.interrupt(force=True)
        except RuntimeError as error:
            logger.warning("Live interrupt skipped: %s", type(error).__name__)

    # ----- The clock and heartbeats -----

    async def tick_forever(self, seconds: float = 1.0) -> None:
        while not self._left:
            await asyncio.sleep(seconds)
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 - one failed tick must not stop the clock
                logger.warning("Live tick failed: %s", type(error).__name__)

    def tick(self) -> None:
        """Count session time (not while the candidate is away) and enforce the time limits."""
        now = self._clock()
        if self._phase in ("closing", "ended"):
            return
        if self._away_since is not None:
            self._last_tick = now
            if now - self._away_since >= AWAY_GRACE_SECONDS:
                self.end("disconnected", speak=False)
            return
        elapsed = 0.0 if self._last_tick is None else max(now - self._last_tick, 0.0)
        self._last_tick = now
        if self._phase != "interviewing":
            return
        self._counted += elapsed
        self._seconds_left -= elapsed
        if self._seconds_left <= 0:
            self.end("time_limit", speak=True)
            return
        if self._seconds_left <= WARNING_SECONDS and not self._warned:
            self._warned = self._warning_due = True
            self._publish_room_state()
        quiet = self._interviewer_state not in ("thinking", "speaking") and not self._candidate_speaking
        # Quiet for the check-in and the warning only when nothing is under way: the candidate's turn
        # is over and transcribed, no tool is running and no reply is playing or waiting.
        settled = (quiet and self._candidate_settled(now) and not self._awaited_turns_pending()
                   and not self._flow_lock.locked() and self._question_open and not self._moving
                   and self._session.current_speech is None)
        if not settled or not self._hearing:
            self._quiet_since = None
        elif self._quiet_since is None:
            self._quiet_since = now
        if settled and self._warning_due and self._hearing:
            self._warning_due = False
            self._reply(TIME_WARNING)
        elif self._quiet_since is not None and now - self._quiet_since >= IDLE_SECONDS:
            self.end("idle", speak=True)
            return
        elif self._quiet_since is not None and now - self._quiet_since >= CHECK_IN_SECONDS and not self._checked_in:
            self._checked_in = True
            self._reply(CHECK_IN)
        if abs(self._published_seconds - self._shown_seconds()) >= CLOCK_PUBLISH_SECONDS:
            self._publish_room_state()

    async def heartbeat_forever(self, seconds: float = 30.0) -> None:
        while not self._left:
            await asyncio.sleep(seconds)
            if not self._finish_started:
                self._deliver(self._heartbeat())

    def _heartbeat(self, *, final: bool = False) -> SendHeartbeat:
        counted = math.ceil(self._counted) if final else math.floor(self._counted)
        delta, self._billed = max(counted - self._billed, 0), max(counted, self._billed)
        self._sequence += 1
        return SendHeartbeat(self._sequence, delta, final=final)

    def _heartbeat_replied(self, reply: HeartbeatReply) -> None:
        if reply.action == "wrap_up":
            self.end("time_limit" if reply.reason == "time_limit" else "allowance", speak=True)

    # ----- Rails delivery -----

    def _deliver_all(self, reports: list) -> None:
        for report in reports:
            self._deliver(report)

    def _deliver(self, action) -> None:
        """Queue a report, heartbeat or finish for Rails behind the ones before it; never waits."""
        self._deliveries.put_nowait(action)
        if self._delivery_task is None:
            self._delivery_task = asyncio.create_task(self._deliver_forever())

    async def _deliver_forever(self) -> None:
        """The one task that talks to Rails, so reports, heartbeats and the finish keep their order."""
        while True:
            action = await self._deliveries.get()
            try:
                await self._deliver_one(action)
            except Exception as error:  # noqa: BLE001 - one failed delivery must not stop the rest
                logger.warning("Live delivery failed: %s", type(error).__name__)
            finally:
                self._deliveries.task_done()

    async def _deliver_one(self, action) -> None:
        if isinstance(action, SendHeartbeat):
            reply = await self._reporter.heartbeat(action)
            if reply is not None and not action.final:
                self._heartbeat_replied(reply)
        elif isinstance(action, ReportFinish):
            if not self._reporter.ended:  # Rails already ended it while this waited: nothing to finish
                self.finished = await self._reporter.finish(action)
        else:
            await self._reporter.send(action)

    async def _rails_event(self, event: ReporterEvent) -> None:
        """Rails ended the connection (leave without finishing), or refused a move so this agent is
        out of step with it (finish as failed). Called by the delivery task."""
        if isinstance(event, ConnectionEnded):
            self._interrupt()
            self._ending = Ending(None, speak=False)  # no next question starts
            self._question_open, self._phase = False, "ended"
            self._leave_soon()
        elif isinstance(event, ProgressNotSaved):
            self.end("failed", speak=False)

    async def delivered(self) -> None:
        """Wait (a bounded time) until everything queued for Rails so far has been delivered or given up."""
        try:
            await asyncio.wait_for(self._deliveries.join(), self._delivery_wait_seconds)
        except TimeoutError:
            logger.warning("Live reports were still on their way to Rails when the wait ended")

    def stop_delivering(self) -> None:
        if self._delivery_task is not None:
            self._delivery_task.cancel()

    def _leave_soon(self) -> None:
        if self._left:
            return
        self._left = True
        self._spawn(self._leave_after_deliveries())

    async def _leave_after_deliveries(self) -> None:
        await self.delivered()
        await self._room_state_published()
        self._leave()

    # ----- The room's view -----

    def _shown_seconds(self) -> int:
        return max(math.ceil(self._seconds_left), 0)

    def _publish_room_state(self) -> None:
        """Show the browser where the interview is: the question, the phase and the time left."""
        self._published_seconds = self._shown_seconds()
        self._room_state_wanted = {
            "cd.question_position": str(self.state.position),
            "cd.question_total": str(self.state.question_total),
            "cd.phase": self._phase,
            "cd.seconds_left": str(self._published_seconds),
            "cd.time_warning": "true" if self._warned else "false",
        }
        if self._room_state_task is None or self._room_state_task.done():
            self._room_state_task = asyncio.create_task(self._publish_room_states())

    async def _publish_room_states(self) -> None:
        """Publish the newest wanted state, one at a time; states in between are skipped, so the room
        never sees an older state after a newer one. LiveKit's `set_attributes` has no timeout."""
        while self._room_state_wanted is not None:
            attributes, self._room_state_wanted = self._room_state_wanted, None
            publish = asyncio.ensure_future(self._room.local_participant.set_attributes(attributes))
            try:
                done, _pending = await asyncio.wait({publish}, timeout=ROOM_STATE_SLOW_SECONDS)
                if not done:
                    logger.warning("Live room state is slow to publish; still waiting for LiveKit")
                await publish
            except Exception as error:  # noqa: BLE001 - the next state still goes out
                logger.warning("Live room state could not be published: %s", type(error).__name__)

    async def _room_state_published(self) -> None:
        if self._room_state_task is not None and not self._room_state_task.done():
            done, _pending = await asyncio.wait({self._room_state_task}, timeout=self._delivery_wait_seconds)
            if not done:
                logger.warning("Live room state was still on its way when the wait ended")


async def _awaited(result) -> None:
    """Await `result` if it is a coroutine (steps after a tool are plain calls or coroutines)."""
    if asyncio.iscoroutine(result):
        await result


def _spoken_text(speech) -> str:
    """The words a speech actually said: its assistant messages, joined."""
    messages = [item for item in speech.chat_items if isinstance(item, llm.ChatMessage) and item.role == "assistant"]
    return " ".join(part for part in ((message.text_content or "").strip() for message in messages) if part)


class LiveInterviewerAgent(Agent):
    """The realtime interviewer: one agent for the whole interview. Its instructions are replaced
    at each question (`LiveInterviewRunner._start_question`), and its tools record what the model
    decides. Every tool returns nothing, so LiveKit asks for no reply after it."""

    def __init__(self, *, instructions: str, runner: LiveInterviewRunner):
        super().__init__(instructions=instructions)
        self._runner = runner

    async def on_enter(self) -> None:
        await self._runner.start_interview(self)

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        """LiveKit ended a candidate turn. LiveKit then asks the model for a reply, except while the
        next words are code's (a question switch, a reply code asked for, the end): then
        `StopResponse` skips it (`voice/agent_activity.py`, `_user_turn_completed_impl`)."""
        self._runner.candidate_turn_ended()
        if self._runner.suppress_auto_reply():
            raise StopResponse()

    @function_tool()
    async def keep_listening(self) -> None:
        """The candidate paused but has not finished their answer or point. Call this and say
        nothing; they carry on. It records nothing."""

    @function_tool()
    async def ask_follow_up(self, context: RunContext, question: str, answered: bool) -> None:
        """Have one follow-up asked, once the candidate has clearly finished answering and one
        important detail is missing. Say nothing yourself: the follow-up is asked for you.

        Args:
            question: The follow-up question, as it should be asked.
            answered: Whether the candidate actually answered the current question (or your last
                follow-up), not just asked you something.
        """
        self._runner.follow_up(context.speech_handle, question, answered)

    @function_tool()
    async def give_feedback(self, context: RunContext, strength: str, fix: str, answered: bool) -> None:
        """Give quick feedback on the candidate's answer to this question, when the answer is clearly
        done or they ask how they did. Say nothing yourself: the feedback and the offer of another go
        or moving on are spoken for you.

        Args:
            strength: One specific strength of the answer, in one sentence.
            fix: One specific thing to improve, in one sentence.
            answered: Whether the candidate actually answered the current question (or your last
                follow-up) since it was asked, not just asked you something such as how they did.
        """
        self._runner.feedback(context.speech_handle, strength, fix, answered)

    @function_tool()
    async def retry_question(self, context: RunContext) -> None:
        """Start this question over because the candidate wants another go at it. Say nothing: the
        question is asked again for you."""
        self._runner.retry(context.speech_handle)

    @function_tool()
    async def next_question(self, context: RunContext, answered: bool) -> None:
        """Move on from this question because the candidate wants to move on or skip it (on the last
        question this finishes the interview). Say nothing: the next question follows for you.

        Args:
            answered: Whether the candidate actually gave an answer to the question since it (or the
                last follow-up) was asked, not just questions or requests to you.
        """
        self._runner.advance(context.speech_handle, answered)

    @function_tool()
    async def end_interview(self, context: RunContext, answered: bool) -> None:
        """End the whole interview now because the candidate wants to stop. Say nothing: the goodbye
        follows for you.

        Args:
            answered: Whether the candidate actually gave an answer to the current question since it
                (or the last follow-up) was asked, not just questions or requests to you.
        """
        self._runner.end_by_model(context.speech_handle, answered)


async def _finish_failed_start(rails, connection_id: str) -> None:
    """Tell Rails a claimed connection could not start, so it finishes the interview now. It gets the
    same server-error retries as every finish; if it still fails, Rails' recovery finishes the
    connection once its heartbeat is overdue."""
    async def nothing_to_do(_event) -> None:
        return None

    reporter = LiveReporter(rails, connection_id, usage_totals=LiveUsageTotals, on_event=nothing_to_do,
                            server_error_delays=SERVER_ERROR_DELAYS)
    if not await reporter.finish(ReportFinish("failed")) and not reporter.ended:
        logger.warning("Live interview failed start was not recorded")


async def run_live_interview(ctx, *, rails, read_inputs, make_session, clock=time.monotonic,
                             tick_seconds: float = 1.0, heartbeat_seconds: float = 30.0, tracer=None,
                             transcript_wait_seconds: float = TRANSCRIPT_WAIT_SECONDS) -> None:
    """Run one dispatched live interview job.

    `rails` is a RailsLiveInterviewClient, `read_inputs(interview_id=, user_id=, connection_id=)`
    loads LiveInterviewInputs, and `make_session(persona)` builds the AgentSession. `clock`,
    `tick_seconds` and `heartbeat_seconds` drive the clock and heartbeats (tests pass a fake clock).
    `tracer` makes the job's root span (the global tracer by default).

    The agent joins the room only after the claim and the input read succeed, so the browser never
    sees an interviewer that cannot start. A refused claim ends the job without joining. Anything
    that fails after a successful claim finishes the connection as `failed` before the job ends.
    """
    tracer = tracer or trace.get_tracer("live_interviews")
    span = claim = None
    began, start_seconds = time.monotonic(), {}

    def step(name: str) -> None:
        start_seconds[name] = round(time.monotonic() - began - sum(start_seconds.values()), 2)

    try:
        dispatch = LiveDispatch.model_validate_json(ctx.job.metadata)
        with record_prompt_version(LIVE_INTERVIEWER_PROMPT_VERSION):
            span = tracer.start_span("live_interview.session", attributes={
                "interview_id": dispatch.interview_session_id, "live_connection_id": dispatch.live_connection_id})
        with trace.use_span(span, end_on_exit=False):
            claim = await rails.claim(dispatch.live_connection_id, room_name=ctx.job.room.name)
            step("claim")
            if claim.interview_session_id != dispatch.interview_session_id:
                raise ValueError("Live claim belongs to another interview")
            span.set_attributes({"user_id": claim.user_id, **({"ai_task_id": claim.ai_task_id} if claim.ai_task_id else {})})
            inputs = await asyncio.to_thread(read_inputs, interview_id=claim.interview_session_id,
                                             user_id=claim.user_id, connection_id=claim.live_connection_id)
            instructions = build_live_instructions(inputs)
            questions = live_question_blocks(inputs)
            if len(questions) < claim.question_total:
                raise ValueError("Live interview is missing prepared questions")
            for position in range(claim.current_question_position, claim.question_total):  # fail now, not mid-interview
                question_instructions(instructions, questions=questions, position=position, total=claim.question_total,
                                      answer_cap=claim.answer_cap, retries_left=0)
            step("inputs")
            await ctx.connect()
            step("join_room")
            session = make_session(inputs.setup.interviewer)
            runner = LiveInterviewRunner(session=session, rails=rails, claim=claim, room=ctx.room,
                                         leave=lambda: ctx.shutdown(reason="live interview finished"),
                                         base_instructions=instructions, questions=questions, clock=clock,
                                         transcript_wait_seconds=transcript_wait_seconds)
            session.on("conversation_item_added", runner.on_conversation_item_added)
            session.on("agent_state_changed", runner.on_agent_state_changed)
            session.on("user_state_changed", runner.on_user_state_changed)
            session.on("close", runner.on_session_close)
            session.on("speech_created", runner.on_speech_created)
            ctx.room.local_participant.register_rpc_method("interview.choose", runner.choose)
            ctx.room.on("participant_connected", runner.on_participant_connected)
            ctx.room.on("participant_disconnected", runner.on_participant_disconnected)
            ctx.room.on("participant_attributes_changed", runner.on_participant_attributes_changed)
            for participant in ctx.room.remote_participants.values():
                runner.use_silence_choice(participant)  # a candidate already here published it before we joined
            if not any(participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                       for participant in ctx.room.remote_participants.values()):
                runner.candidate_absent()  # a fresh agent in an emptied room waits for the candidate

            def first_words() -> None:
                timings = {**start_seconds, "first_words": round(time.monotonic() - began, 2)}
                span.set_attributes({f"start_seconds.{name}": value for name, value in timings.items()})
                logger.info("Live interviewer first spoke %.1fs after the job started (%s)", timings["first_words"],
                            ", ".join(f"{name} {value}s" for name, value in start_seconds.items()))
            runner.on_first_words = first_words
            # Voice only: room text input (LiveKit's `lk.chat` topic) would reach the model as the
            # candidate's words without passing through a spoken turn.
            room_options = room_io.RoomOptions(close_on_disconnect=False, text_input=False)
            await session.start(LiveInterviewerAgent(instructions=instructions, runner=runner),
                                room=ctx.room, record=False, room_options=room_options)
            step("start_session")
            try:  # committed candidate turns, by conversation item id (realtime model only)
                session.current_agent.realtime_llm_session.on("remote_item_added", runner.on_remote_item_added)
            except RuntimeError:
                logger.info("Live interview has no realtime session; transcripts follow the open prompt")
            background = [asyncio.create_task(runner.tick_forever(tick_seconds)),
                          asyncio.create_task(runner.heartbeat_forever(heartbeat_seconds))]
    except Exception as error:  # noqa: BLE001 - any start failure ends the job; a claimed one is finished first
        logger.warning("Live interview could not start: %s", type(error).__name__)
        if claim is not None:
            await _finish_failed_start(rails, claim.live_connection_id)
        if span is not None:
            span.set_status(trace.Status(trace.StatusCode.ERROR, type(error).__name__))
            span.end()
        ctx.add_shutdown_callback(rails.aclose)
        ctx.shutdown(reason="live interview unavailable")
        return

    async def stop_and_record_cost() -> None:
        for task in background:
            task.cancel()
        cost = runner.usage_totals().cost_microdollars()
        record_provider_cost(span, cost, provider="openai", model=REALTIME_MODEL)
        span.end()  # before any wait, so the tracing flush callback that runs beside this one sees it
        await runner.delivered()  # a shutdown we did not ask for still delivers what was queued (bounded)
        runner.stop_delivering()
        await rails.aclose()  # only now: shutdown callbacks run side by side

    ctx.add_shutdown_callback(stop_and_record_cost)
