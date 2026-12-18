"""Run one voice demo guide room: code leads a fixed tour, a model answers questions, Rails gets reports.

This is the LiveKit adapter for the demo guide (docs/architecture/demo-guide.md, "Phase 2 contract").
The guide is a cascade of three models (demo_guide/settings.py): a transcription model hears the
visitor, a text model answers them, and a speech model reads every line aloud in one voice. Code
keeps the tour's place (demo_guide/tour_state.py), moves the visitor's screen, counts time, reports
to Rails and ends the tour.

Code leads the tour, and almost everything the guide says is a fixed line read word for word
(`session.say`, prompts/demo_guide_instructions.py). At each stop code opens the page (`_show_stop`)
and walks through it (`_walk`, steps from STOP_WALKTHROUGHS): it highlights or presses one part on
the visitor's screen over RPC (`guide.highlight`, `guide.press`), then says that step's line, so
what is shown and what is said always match and nothing is skipped or reworded. Each step waits for
a quiet moment, so a visitor's question in between is answered first. The demo's real AI work runs
this way through the app's own buttons: writing and saving a tailored resume, and setting up a short
practice interview, whose first question the model answers as Maya (`answer_as_maya`,
`guide.answer`). A visitor who only watches never has to click anything: once a stop's walkthrough
is done and nobody has talked for AUTO_ADVANCE_SECONDS (with no AI work running), code moves the
tour on.

The text model replies only to the visitor's words (and once, to answer as Maya). A turn with no
real words (a cough, echo of the guide's own voice, "okay") gets no reply, and while the guide is
talking only a turn of at least INTERRUPTION_MIN_WORDS words cuts it off, so noise never does. Its
tools: `go_to`, `highlight` and `describe_screen` (the contract's `guide.navigate`,
`guide.highlight`, `guide.describe_screen` payloads, checked against the page and anchor lists here
too, demo_guide/screen_tools.py), `show_me` (one of a few short demos a visitor can ask for, such
as the career chat answering a question: code walks it like a stop, with fixed lines, and the tour
keeps its place), `answer_as_maya`, `next_stop` (move on or skip ahead when asked:
records the stop with Rails, swaps in that stop's instructions and starts its walkthrough) and
`end_tour` (code says the goodbye). Every tool answers the model with one short plain sentence,
never JSON; a screen call that fails or times out becomes a sentence and the tour goes on.

The browser connects as soon as a demo link opens, before the visitor has clicked anything, and
browsers play no sound until they do. So the opening waits for `guide.sound_on`, which the browser
calls once it may play the guide's voice; with no click in SOUND_WAIT_SECONDS the tour ends quietly.

The visitor may pause the tour to click around on their own: the bar's Pause button, or a click of
their own on the app, calls `guide.pause` (demo_guide/visitor_controls.py). The guide falls silent,
stops hearing them and leaves their screen alone: walkthroughs hold, work updates are recorded and
their lines held, and the tour doesn't move on by itself. `guide.resume` reopens the stop's page if
they wandered off, says it is picking up where it left off and lets the held walkthrough carry on;
Next while paused resumes and moves on. Time counts while paused, and a pause longer than
PAUSE_LIMIT_SECONDS ends the tour as `idle`.

The visitor's browser can call two more methods on the agent. `guide.next` is the bar's Next button:
code moves to the next stop (or ends the tour at the last one) and starts its walkthrough.
`guide.work_update` (phase 3) reports that real AI work on the visitor's screen changed
(demo_guide/work_updates.py): finished work gets its own walkthrough (show the draft and save it,
enter the interview room), a question on screen has the model answer it as Maya, and other news a
fixed line (the work failed). In the practice interview the guide stops hearing the visitor, whose
microphone would pick up the interviewer's voice. Once the answer's feedback is on screen
(`reviewed`), code highlights it, says a line about it and moves the tour on; nobody presses
Continue. A further question (an interview from before the feedback step) moves the tour on too.
No visitor text reaches the model through any of these methods, which is why room text input stays off.

Cost stays bounded: the model reads only the current stop's instructions, and its conversation is
cut back to the last few items at each new stop and whenever it grows past a cap, at a moment when
nothing is being said. The tour ends on Rails' heartbeat `wrap_up` (15 counted minutes or the guide's
spend cap), on a local copy of the clock, on a wall-clock cap, when the visitor leaves and does not
come back, on `end_tour`, on Rails ending the connection, or on an unrecoverable model error. A
session close or job shutdown the guide did not ask for still sends the final heartbeat and a finish
(`visitor_left` when the visitor is away, else `failed`). Every finish names its final heartbeat's
sequence, and an agent taking over a connection continues from the sequence Rails last applied.
LiveKit takes the visitor's turns on the worker (Silero VAD, then the transcript). It never records
audio.
"""

import asyncio
import contextlib
import logging
import math
import time
from typing import Annotated, Literal, NamedTuple

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentStateChangedEvent,
    CloseEvent,
    RunContext,
    StopResponse,
    ToolError,
    UserStateChangedEvent,
    function_tool,
    llm,
    room_io,
)
from livekit.agents.voice.events import CloseReason
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field

from demo_guide.client import GuideHeartbeatReply
from demo_guide.reporter import (
    DELIVERY_WAIT_SECONDS,
    Finish,
    GuideReporter,
    RecordStop,
    SendHeartbeat,
    finish_failed_start,
)
from demo_guide.screen_tools import (
    ANCHORS,
    ANSWER,
    ASK_CHAT,
    DESCRIBE_SCREEN,
    HIGHLIGHT,
    JOB_PAGES,
    MAX_JOB_TITLE,
    NAVIGATE,
    NO_ANSWER,
    NO_SCREEN,
    PAGES,
    PAUSED,
    PRESS,
    TIMED_OUT,
    ScreenRequestRefused,
    answer_payload,
    answer_result,
    browser_text,
    describe_result,
    encode,
    highlight_payload,
    highlight_result,
    navigate_payload,
    navigate_result,
    press_payload,
    press_result,
    read_answer,
)
from demo_guide.settings import ANSWER_MODEL, VISITOR_IDENTITY_PREFIX
from demo_guide.tour_state import STOPS, StopRefused, TourState
from demo_guide.usage import GuideUsageTotals
from demo_guide.visitor_controls import PAUSE, RESUME, ControlRefused, read_pause, read_resume
from demo_guide.work_updates import WORK_UPDATE, WorkLog, WorkUpdateRefused, read_work_update
from live_interviews.agent import FALSE_INTERRUPTION_SECONDS, INTERRUPTION_MIN_SECONDS, endpointing
from prompts.demo_guide_instructions import (
    ANSWER_AS_MAYA,
    DEMO_GUIDE_PROMPT_VERSION,
    DEMO_UNAVAILABLE,
    EXTRA_DEMOS,
    GOODBYES,
    INTERVIEW_SHOWN,
    OPENING,
    RESUMED,
    STEP_FAILED,
    STOP_SECTIONS,
    STOP_WALKTHROUGHS,
    WORK_LINES,
    WORK_WALKTHROUGHS,
    guide_instructions,
    moment_instructions,
)
from telemetry.provider_costs import record_provider_cost
from telemetry.tracing import record_prompt_version

logger = logging.getLogger(__name__)

FinishReason = Literal["completed", "ended_by_visitor", "visitor_left", "idle", "time_limit", "allowance", "failed"]


class GuideDispatch(BaseModel):
    """The job metadata Rails puts in the join token: only the connection's ID."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    demo_guide_connection_id: str


GUIDE_LANGUAGE = "en"
SILENCE_MS = 1_500  # the visitor's turn ends after this much quiet (a tour is quicker talk than an interview)
# While the guide talks, the visitor cuts it off only with at least this many transcribed words, so
# a cough, a click or the guide's own voice echoing back through their microphone never does.
INTERRUPTION_MIN_WORDS = 2
MAX_TOOL_STEPS = 6  # tool calls the model may chain in one turn (open a page, read it, highlight, ...)
RPC_TIMEOUT_SECONDS = 5.0  # longest wait for the visitor's browser to answer a screen call
VISITOR_NEXT = "guide.next"  # the visitor's browser calls this on the agent when Next is pressed
SOUND_ON = "guide.sound_on"  # the visitor's browser calls this once it may play the guide's voice
SOUND_WAIT_SECONDS = 120.0  # how long the opening waits for the visitor's first click before the tour ends
AWAY_GRACE_SECONDS = 60  # how long the guide waits for a visitor whose connection dropped
WALL_CLOCK_SECONDS = 25 * 60  # hard cap from the claim, whatever Rails' counted clock says
REPLY_SECONDS = 60.0  # longest wait for a line or a reply code asked for to finish
AUTO_ADVANCE_SECONDS = 5.0  # quiet after a stop's walkthrough (and no AI work running) before the tour moves on
WALK_GAP_SECONDS = 0.3  # pause between walkthrough steps
VISITOR_SETTLE_SECONDS = 2.0  # after the visitor talked, wait this long (longer than SILENCE_MS) before a step
WALK_WAIT_SECONDS = 120.0  # longest a walkthrough waits for a quiet moment before it gives up
PAUSE_LIMIT_SECONDS = 5 * 60  # a pause this long ends the tour as idle (its time counts all the while)
GUIDE_ANSWERS = 1  # practice interview questions the guide answers as Maya before the tour moves on
CLOSING_WAIT_SECONDS = 20.0  # the goodbye may take this long before the tour finishes anyway
AFTER_TOOL_WAIT_SECONDS = 15.0  # longest wait for end_tour's own response to end before the goodbye
SPEECH_SETTLE_SECONDS = 10.0  # longest wait for speech in flight to end before the goodbye
SHUTDOWN_DELIVERY_SECONDS = 5.0  # longest wait at a job shutdown for the final heartbeat and finish
# The model's conversation is cut back to the last KEEP_CONTEXT_ITEMS items at each new stop, and
# whenever it holds more than MAX_CONTEXT_ITEMS, so a long tour does not grow its cost without bound.
KEEP_CONTEXT_ITEMS = 8
MAX_CONTEXT_ITEMS = 24
TRIM_SETTLE_SECONDS = 2.0  # longest wait for the reply that just ended to let go before a trim

STOP_WORDS = {"welcome": "welcome", "library": "career library", "saved_job": "saved job",
              "job_resume": "tailored resume", "interview_prep": "interview preparation", "wrap_up": "wrap-up"}

Phase = Literal["starting", "touring", "closing", "ended"]


def guide_session_options(vad) -> dict:
    """Keyword arguments for `AgentSession` beside the three models (demo_guide/worker.py).

    The voice detector hears the visitor and their turn ends after SILENCE_MS of quiet; the
    transcription model then writes it down. Sound while the guide talks cuts it off only once the
    transcript has INTERRUPTION_MIN_WORDS words: the transcription model sends each turn as one
    finished transcript, so the guide keeps talking until then, and noise or echo (no words) never
    stops a line. LiveKit's interruption model runs on LiveKit Cloud only, so plain voice detection is
    asked for."""
    return {"vad": vad, "max_tool_steps": MAX_TOOL_STEPS, "turn_handling": {
        "turn_detection": "vad",
        "endpointing": endpointing(SILENCE_MS),
        "interruption": {"mode": "vad", "min_duration": INTERRUPTION_MIN_SECONDS, "min_words": INTERRUPTION_MIN_WORDS,
                         "resume_false_interruption": True, "false_interruption_timeout": FALSE_INTERRUPTION_SECONDS},
    }}


# Words that alone are no question or request: backchannel ("okay", "mm-hm") and what transcription
# makes of a cough or a fan ("you", "thank you"). A turn of only these gets no reply.
FILLER_WORDS = {"ah", "alright", "bye", "cool", "great", "hm", "hmm", "mhm", "mm", "mm-hm", "nice", "no", "oh", "ok",
                "okay", "right", "so", "sure", "thank", "thanks", "uh", "uh-huh", "um", "wow", "yeah", "yep",
                "yes", "you"}


def _word_count(text: str) -> int:
    """Words in a visitor turn that could carry meaning: filler and noise words don't count."""
    words = (word.strip(".,!?;:'\"").lower() for word in text.split())
    return sum(1 for word in words if any(c.isalnum() for c in word) and word not in FILLER_WORDS)


def is_visitor(participant) -> bool:
    return (participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
            and participant.identity.startswith(VISITOR_IDENTITY_PREFIX))


class Shown(NamedTuple):
    """What showing a stop's start did: the page opened, its part was highlighted, and the words for the model."""

    opened: bool
    highlighted: bool
    said: str


class DemoGuideRunner:
    """One tour's state outside the model: its place, the clock, the visitor's screen and Rails."""

    def __init__(self, *, session, rails, connection_id: str, seconds_left: int, room, leave,
                 heartbeat_sequence: int = 0, clock=time.monotonic, rpc_timeout_seconds: float = RPC_TIMEOUT_SECONDS,
                 delivery_wait_seconds: float = DELIVERY_WAIT_SECONDS,
                 auto_advance_seconds: float = AUTO_ADVANCE_SECONDS, walk_gap_seconds: float = WALK_GAP_SECONDS,
                 visitor_settle_seconds: float = VISITOR_SETTLE_SECONDS):
        self._session, self._room, self._leave, self._clock = session, room, leave, clock
        self._rpc_timeout_seconds = rpc_timeout_seconds
        self.tour = TourState()
        self.phase: Phase = "starting"
        self._ending: str | None = None  # set once the tour starts ending; tools do nothing from then on
        self._finish_started = self._left = False
        # The clock and heartbeats.
        self._started_at = clock()
        self._seconds_left = float(seconds_left)
        self._counted = 0.0
        self._billed = 0
        self._sequence = heartbeat_sequence  # the last heartbeat Rails applied; a takeover continues after it
        self._last_tick: float | None = None
        # The visitor and the model.
        self._visitor: str | None = None
        self._away_since: float | None = None
        self._agent: Agent | None = None
        self._hearing = False
        self._session.input.set_audio_enabled(False)  # nothing is heard until the opening has been said
        self._trim_wanted = self._trimming = False
        self._moving_on = False  # a Next press is moving the tour on
        self._code_replies = 0  # lines or replies code asked for (a work update, the interview handover) now under way
        self._sound_on = asyncio.Event()  # the visitor's browser may play sound (they clicked or typed on the page)
        self._job_title: str | None = None  # the saved job the tour shows, once one has been opened
        self._resume_exists = False  # the resume stop found the job already has a resume
        self.screen_moves: list[tuple[str, dict]] = []  # screen moves code made at stop starts that worked (evals read it)
        # In the practice interview the visitor's microphone is off for the guide (it would hear the
        # interviewer's voice as the visitor); the guide still answers as Maya when code asks it to.
        self._in_interview = False
        self._answers_shown = 0  # practice interview answers submitted on this tour
        self._work = WorkLog()
        # Moving on by itself: armed when the guide falls silent, cancelled when anyone talks.
        self._auto_advance_seconds = auto_advance_seconds
        self._advance_timer: asyncio.TimerHandle | None = None
        # Walkthroughs: code shows one part at a time and the model says a line about each.
        self._walking = 0  # walkthroughs under way
        self._walk_gap_seconds, self._visitor_settle_seconds = walk_gap_seconds, visitor_settle_seconds
        self._visitor_spoke_at = -math.inf  # when the visitor last stopped talking (loop time)
        self._agent_state = "initializing"
        self._visitor_talking = False
        # Paused: the visitor is clicking around on their own (the bar's Pause, or a click of their own).
        self._paused_at: float | None = None  # when the pause began (clock time); None when not paused
        self._pauses = 0  # pauses so far: a walkthrough step a pause cut off is done again after it
        self._opened = False  # the opening has been said (or skipped): a resume before it says nothing
        self._screen_owed = False  # a screen move code made was refused while paused: the stop is shown again on resume
        self._pressed_at: str | None = None  # the stop where a walkthrough last pressed a button (the screen moved on from its start)
        self._walk_epoch = 0  # bumped when a resume restarts the stop's walkthrough; the held one then gives way
        self._held: tuple[str, str] | None = None  # ("say" | "answer" | "move_on", text) for a work update while paused
        self._tasks: set[asyncio.Task] = set()
        self._reporter = GuideReporter(rails, connection_id, usage_totals=self.usage_totals,
                                       on_heartbeat=self._heartbeat_replied, on_ended=self._rails_ended,
                                       delivery_wait_seconds=delivery_wait_seconds)

    def usage_totals(self) -> GuideUsageTotals:
        return GuideUsageTotals.from_model_usage(self._session.usage.model_usage)

    @property
    def end_reason(self) -> str | None:
        return self._ending

    @property
    def closing(self) -> bool:
        return self._ending is not None or self.phase != "touring"

    def _spawn(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ----- The tour -----

    def start(self, agent: Agent) -> None:
        """Begin at the welcome stop (from the agent's `on_enter`, without waiting for the opening)."""
        self._agent = agent
        self.phase = "touring"
        self._last_tick = self._clock()  # the clock counts from here
        self._reporter.deliver(RecordStop(self.tour.stop))
        self._spawn(self._open())

    async def _open(self) -> None:
        """Say the opening once the visitor can hear it. The browser connects as soon as the demo opens,
        before the visitor has clicked, and browsers play no sound until they do. A tour paused first
        opens once the visitor resumes."""
        try:
            await self._say_opening()
        finally:
            self._opened = True

    async def _say_opening(self) -> None:
        while True:  # a pause before or during the opening says it again once the visitor resumes
            if not await self._wait_for_sound() or not await self._until_resumed():
                return
            if self.closing or self.tour.stop != "welcome" or self._code_replies:
                self._hear_the_visitor()  # a Next press already moved the tour on and is being answered
                return
            pauses = self._pauses
            await self._rpc(NAVIGATE, navigate_payload("home", None))
            if self._pauses != pauses:
                continue
            spoken = await self._say(OPENING)
            if self._pauses != pauses and self.tour.stop == "welcome":
                continue
            break
        # A Next press cuts the opening short.
        if not spoken and not self.closing and self.tour.stop == "welcome":
            logger.warning("Demo guide opening did not play")
            self.end("failed", speak=False)
            return
        self._hear_the_visitor()

    async def _wait_for_sound(self) -> bool:
        try:
            await asyncio.wait_for(self._sound_on.wait(), SOUND_WAIT_SECONDS)
        except TimeoutError:
            logger.info("Demo guide visitor never turned sound on; leaving")
            self.end("visitor_left", speak=False)
            return False
        return not self.closing

    def visitor_turned_sound_on(self, caller: str) -> str:
        """`guide.sound_on` from the visitor's browser: it may play the guide's voice now. Returns its JSON answer."""
        if caller != self._visitor:
            return encode({"ok": False, "error": "Only the visitor can turn sound on."})
        self._sound_on.set()
        return encode({"ok": True})

    async def _say(self, line: str, *, allow_interruptions: bool = True, wait_seconds: float = REPLY_SECONDS) -> bool:
        """Say one fixed line word for word in the guide's voice (it joins the model's conversation as the
        guide's own words) and wait (bounded) until it ends. False when it could not be said."""
        if self._left:
            return False
        try:
            handle = self._session.say(line, allow_interruptions=allow_interruptions)
        except RuntimeError as error:
            logger.warning("Demo guide line could not start: %s", type(error).__name__)
            return False
        return await self._until_spoken(handle, wait_seconds)

    async def _reply(self, instructions: str) -> bool:
        """Have the model act on something code tells it (answering as Maya) and wait (bounded) until its
        reply and tool calls end."""
        if self._left:
            return False
        try:
            handle = self._session.generate_reply(instructions=instructions)
        except RuntimeError as error:
            logger.warning("Demo guide reply could not start: %s", type(error).__name__)
            return False
        return await self._until_spoken(handle, REPLY_SECONDS)

    async def _until_spoken(self, handle, wait_seconds: float) -> bool:
        try:
            await asyncio.wait_for(handle.wait_for_playout(), wait_seconds)
        except (TimeoutError, RuntimeError) as error:
            logger.warning("Demo guide speech did not end in time: %s", type(error).__name__)
            with contextlib.suppress(RuntimeError):
                handle.interrupt(force=True)
            return False
        if handle.interrupted:
            logger.info("Demo guide was cut off before it finished")
        return True

    def _tool_allowed(self) -> bool:
        if self.closing:
            logger.info("Demo guide tool call ignored: the tour is ending")
            return False
        return True

    async def navigate(self, page: str, job_title: str | None) -> str:
        if not self._tool_allowed():
            return ENDING
        try:
            payload = navigate_payload(page, job_title)
        except ScreenRequestRefused as error:
            raise ToolError(str(error)) from None
        answer = await self._rpc(NAVIGATE, payload)
        if isinstance(answer, dict) and answer.get("ok") is True and page in JOB_PAGES:
            self._job_title = payload["jobTitle"]  # later stops show the same job
        return answer if isinstance(answer, str) else navigate_result(answer, page)

    async def highlight(self, anchor: str) -> str:
        if not self._tool_allowed():
            return ENDING
        try:
            payload = highlight_payload(anchor)
        except ScreenRequestRefused as error:
            raise ToolError(str(error)) from None
        answer = await self._rpc(HIGHLIGHT, payload)
        return answer if isinstance(answer, str) else highlight_result(answer, anchor)

    async def describe_screen(self) -> str:
        if not self._tool_allowed():
            return ENDING
        answer = await self._rpc(DESCRIBE_SCREEN, {})
        return answer if isinstance(answer, str) else describe_result(answer)

    async def answer_as_maya(self, text: str) -> str:
        """The model's `answer_as_maya`: the browser types the answer into the practice interview and
        submits it. The text is the model's own (written for Maya), never the visitor's."""
        if not self._tool_allowed():
            return ENDING
        try:
            payload = answer_payload(text)
        except ScreenRequestRefused as error:
            raise ToolError(str(error)) from None
        answer = await self._rpc(ANSWER, payload)
        submitted = isinstance(answer, dict) and answer.get("ok") is True
        logger.info("Demo guide answer as Maya %s", "submitted" if submitted else "not submitted")  # never its text
        return answer if isinstance(answer, str) else answer_result(answer)

    async def show_me(self, demo: str) -> "str | llm.ToolResult":
        """The model's `show_me`: walk one of EXTRA_DEMOS on the visitor's screen, with its fixed lines. The
        tour keeps its stop; the stop's own walkthrough, if still running, gives way to the demo. Refused
        while AI work runs on screen, since its news would then be shown on the wrong page."""
        if not self._tool_allowed():
            return ENDING
        if demo not in EXTRA_DEMOS:
            raise ToolError("There is no demo called " + demo + ". The demos are " + ", ".join(EXTRA_DEMOS) + ".")
        if self._work_running():
            raise ToolError("Something is still running on the visitor's screen. Say you'll show it once that "
                            "finishes, and call show_me again then.")
        if demo in ("resume_export", "gap_answers"):
            self._job_title = self._job_title or await self._first_saved_job()
            if self._job_title is None:
                raise ToolError("Maya has no saved job to show this with. Explain it in words instead.")
        logger.info("Demo guide showing the %s demo at the %s stop", demo, self.tour.stop)
        self._walk_epoch += 1  # a stop walkthrough still running stops; the demo's lines follow
        self._cancel_auto_advance()
        self._spawn(self._walk(EXTRA_DEMOS[demo], self.tour.stop, failed_line=DEMO_UNAVAILABLE))
        # No reply: the demo's own lines follow, said by code.
        return llm.ToolResult("The demo is starting on the visitor's screen. Say nothing: its lines are said for "
                              "you.", reply_required=False)

    async def _rpc(self, method: str, payload: dict) -> dict | None | str:
        """Call the visitor's browser; returns its answer, or a plain sentence when the call failed."""
        if self._visitor is None:
            return NO_SCREEN
        if self.paused and method in SCREEN_MOVES:
            self._screen_owed = self._screen_owed or method in (NAVIGATE, HIGHLIGHT)
            return PAUSED
        try:
            raw = await self._room.local_participant.perform_rpc(
                destination_identity=self._visitor, method=method, payload=encode(payload),
                response_timeout=self._rpc_timeout_seconds)
        except rtc.RpcError as error:
            logger.warning("Demo guide screen call %s failed: %s", method, error.code)
            if error.code in (rtc.RpcError.ErrorCode.RESPONSE_TIMEOUT, rtc.RpcError.ErrorCode.CONNECTION_TIMEOUT):
                return TIMED_OUT
            if error.code in (rtc.RpcError.ErrorCode.RECIPIENT_DISCONNECTED, rtc.RpcError.ErrorCode.RECIPIENT_NOT_FOUND):
                return NO_SCREEN
            return NO_ANSWER
        except Exception as error:  # noqa: BLE001 - a broken screen call never stops the tour
            logger.warning("Demo guide screen call %s failed: %s", method, type(error).__name__)
            return NO_ANSWER
        answer = read_answer(raw)
        if answer is None:
            logger.warning("Demo guide screen call %s got an unreadable answer", method)
        return answer

    async def next_stop(self, skip_to: str | None) -> "str | llm.ToolResult":
        """The model's `next_stop`, for a visitor who asked to move on or skip ahead. In a reply code asked
        for (to a work update, or after code already moved the tour) it changes nothing: otherwise the
        visitor could lose a stop they never saw."""
        if not self._tool_allowed():
            return ENDING
        if self._code_replies:
            return (f"The tour stays at the {STOP_WORDS[self.tour.stop]} stop; it moves on by itself. Carry on "
                    "with what you were asked to say.")
        # No reply after a move: the stop's first line, said by code, introduces it. Left to the model, it
        # sometimes walked the stop itself, repeating the walkthrough's lines and highlights.
        return llm.ToolResult(await self._move_on(skip_to), reply_required=False)

    async def _move_on(self, skip_to: str | None, *, walk: bool = True) -> str:
        """Move the tour on (or skip ahead), record it with Rails, give the model that stop's instructions,
        move the visitor's screen to where the stop starts and (with `walk`) start the stop's walkthrough,
        which waits for what is being said to end. Returns what to tell the model."""
        try:
            stop = self.tour.advance(skip_to)
        except StopRefused as error:
            raise ToolError(str(error)) from None
        self._reporter.deliver(RecordStop(stop))
        logger.info("Demo guide moved to the %s stop", stop)
        self._trim_wanted = True  # at the next quiet moment, the earlier stops' talk is dropped
        moved = f"The tour is now at the {STOP_WORDS[stop]} stop."
        guidance = "Say nothing: the stop's first line, said for you right after, introduces it."
        try:
            await self._agent.update_instructions(guide_instructions(stop))
        except Exception as error:  # noqa: BLE001 - the stop's guidance goes in the tool result instead
            logger.warning("Demo guide instructions not updated for the new stop: %s", type(error).__name__)
            guidance = STOP_SECTIONS[stop].split("\n", 1)[1] + " " + guidance
        self._resume_exists = False
        self._pressed_at = None
        shown = await self._show_stop(stop)
        if walk:
            # A job that already has a resume shows it instead of writing another.
            key = "job_resume_existing" if self._resume_exists else stop
            self._spawn(self._walk(STOP_WALKTHROUGHS.get(key, ()), stop))
        return " ".join(part for part in (moved, shown, guidance) if part)

    async def _show_stop(self, stop: str) -> str:
        """Move the visitor's screen to where `stop` starts: code does it, so it happens every time and the
        model only talks. Returns plain sentences on what the screen now shows ("" when nothing moved)."""
        if stop == "library":
            return (await self._show("library", None, "library-summary")).said
        if stop in ("saved_job", "job_resume", "interview_prep"):
            # One saved job for all three stops: the one already shown, else the first one (a skip ahead).
            title = self._job_title or await self._first_saved_job()
            if title is None:
                return (await self._show("jobs", None, "jobs-list")).said
            if stop == "saved_job":
                # It starts on the jobs list, to show how a job is added; its walkthrough then opens the job.
                self._job_title = title
                return (await self._show("jobs", None, "jobs-add")).said
            if stop == "job_resume":
                write = await self._show("job_resume_write", title, "resume-start-writing")
                if write.highlighted:
                    return write.said
                # The write page shows no Start writing button (or doesn't open) when the job already has a
                # resume; then the stop shows that resume instead.
                existing = await self._show("job_resume", title, "resume-draft")
                self._resume_exists = existing.opened
                return existing.said if existing.opened else write.said
            return (await self._show("job_interview", title, "interview-setup-conversation")).said
        if stop == "wrap_up":
            return (await self._show("home", None, "nav-chat")).said
        return ""

    async def _show(self, page: str, title: str | None, anchor: str) -> "Shown":
        """Open `page` (for the saved job `title`) and highlight `anchor` on it. Returns whether the page
        opened, whether the part was there to highlight, and what to tell the model: what the screen
        shows, or why it didn't move (for example the page asked the visitor about unsaved changes)."""
        said = []
        if page is not None:
            answer = await self._rpc(NAVIGATE, navigate_payload(page, title))
            if not (isinstance(answer, dict) and answer.get("ok") is True):
                return Shown(False, False, answer if isinstance(answer, str) else navigate_result(answer, page))
            self.screen_moves.append((NAVIGATE, navigate_payload(page, title)))
            said.append(navigate_result(answer, page))
            if title is not None:
                self._job_title = title
                said.append(f'It is for Maya\'s saved job "{title}".')
        answer = await self._rpc(HIGHLIGHT, highlight_payload(anchor))
        highlighted = isinstance(answer, dict) and answer.get("ok") is True and answer.get("visible") is True
        if highlighted:
            self.screen_moves.append((HIGHLIGHT, highlight_payload(anchor)))
        if isinstance(answer, dict):
            said.append(highlight_result(answer, anchor))
        return Shown(True, highlighted, " ".join(said))

    async def _first_saved_job(self) -> str | None:
        """The first of the visitor's saved job titles, from the screen's answer (data, not page text)."""
        answer = await self._rpc(DESCRIBE_SCREEN, {})
        titles = answer.get("jobTitles") if isinstance(answer, dict) else None
        if not isinstance(titles, list):
            return None
        title = next((title for title in titles if isinstance(title, str) and title.strip()), None)
        return browser_text(title, MAX_JOB_TITLE) if title is not None else None

    async def visitor_pressed_next(self, caller: str) -> str:
        """`guide.next` from the visitor's browser: stop what is being said, move to the next stop (or end
        the tour at the last one) and have the model carry on. Returns the browser's JSON answer."""
        if caller != self._visitor:
            return encode({"ok": False, "error": "Only the visitor can move the tour on."})
        if self.closing:
            return encode({"ok": False, "error": "The tour is ending."})
        if self._moving_on:
            return encode({"ok": False, "error": "The tour is already moving on."})
        self._sound_on.set()  # pressing Next was a click, so the browser plays sound now
        self._unpause()  # Next while paused resumes the tour at the next stop
        await self._move_on_by_code()
        return encode({"ok": True})

    async def _move_on_by_code(self, line: str | None = None) -> None:
        """Stop what is being said, say `line` if given, then move to the next stop (or end the tour at the
        last one) and let the new stop's walkthrough run. For a Next press, a visitor who stayed quiet
        after a walkthrough, and a practice interview the guide has shown enough of."""
        if self.closing or self._moving_on:
            return
        self._moving_on = True
        self._cancel_auto_advance()
        self._in_interview = False  # moving on always leaves the practice interview
        try:
            self._interrupt()
            if line is not None:
                await self._say(line)
                if self.closing:
                    return
            if self.tour.at_last_stop:
                self.end("completed", speak=True)
                return
            await self._move_on(None)
        finally:
            self._moving_on = False
        self._hear_the_visitor()

    async def _code_line(self, line: str) -> None:
        """Say a fixed line about something that happened (a work update, a resume). While it is said, the
        model's next_stop changes nothing: code already moved the tour, or it stays put for the work."""
        self._code_replies += 1
        try:
            await self._say(line)
        finally:
            self._code_replies -= 1

    async def _answer_as_maya_now(self) -> None:
        """Have the model read the practice interview question on screen and answer it as Maya."""
        self._code_replies += 1
        try:
            await self._reply(moment_instructions(ANSWER_AS_MAYA))
        finally:
            self._code_replies -= 1

    @property
    def in_interview(self) -> bool:
        return self._in_interview

    async def work_changed(self, caller: str, payload: str) -> str:
        """`guide.work_update` from the visitor's browser: real AI work changed. A new status becomes a
        walkthrough (finished work: show the draft and save it, enter the interview room), the model
        answering the question on screen as Maya, or a fixed line (the work failed). In the
        practice interview the guide stops hearing the visitor; after GUIDE_ANSWERS answers, the next
        question moves the tour on instead. Returns the browser's JSON answer."""
        if caller != self._visitor:
            return encode({"ok": False, "error": "Only the visitor can report work."})
        if self.closing:
            return encode({"ok": False, "error": "The tour is ending."})
        try:
            work, status = read_work_update(payload)
        except WorkUpdateRefused as error:
            return encode({"ok": False, "error": str(error)})
        if not self._work.record(work, status):
            return encode({"ok": True})  # a repeat: already said
        logger.info("Demo guide work update %s/%s at the %s stop", work, status, self.tour.stop)
        self._cancel_auto_advance()
        if (work, status) == ("interview", "active"):
            self._enter_interview()
            if self._answers_shown >= GUIDE_ANSWERS:
                self._after_pause("move_on", INTERVIEW_SHOWN)
            else:
                self._after_pause("answer", ANSWER_AS_MAYA)
        elif (work, status) == ("interview", "answered"):
            self._answers_shown += 1  # the feedback or the interviewer's reply follows; nothing to say
        elif (work, status) == ("interview", "reviewed"):
            self._spawn(self._show_feedback_and_move_on())
        elif work == "interview" and status in ("left", "failed"):
            was_in_interview = self._in_interview
            self._leave_interview()
            # Leaving because the tour moved on (Next, or code after the guide's answers) needs no line.
            if was_in_interview or status == "failed":
                self._after_pause("say", WORK_LINES[work, status])
        elif (work, status) in WORK_WALKTHROUGHS:
            self._spawn(self._walk(WORK_WALKTHROUGHS[work, status], self.tour.stop))  # it holds while paused
        elif (work, status) in WORK_LINES:
            self._after_pause("say", WORK_LINES[work, status])
        return encode({"ok": True})

    async def _show_feedback_and_move_on(self) -> None:
        """The answer's feedback is on screen: walk through it, then leave the interview for the next stop."""
        stop = self.tour.stop
        await self._walk(WORK_WALKTHROUGHS["interview", "reviewed"], stop)
        if not self.closing and self.tour.stop == stop and self._in_interview:
            self._after_pause("move_on", INTERVIEW_SHOWN)

    def _after_pause(self, kind: str, text: str) -> None:
        """Act on a work update now, or hold it until the visitor resumes (the latest one wins, and moving
        the tour on wins over the rest): "say" its line, "answer" as Maya, or "move_on" after its line."""
        if not self.paused:
            self._spawn(self._act_on(kind, text))
        elif self._held is None or self._held[0] != "move_on":
            self._held = (kind, text)

    async def _act_on(self, kind: str, text: str) -> None:
        if kind == "move_on":
            await self._move_on_by_code(text)
        elif kind == "answer":
            await self._answer_as_maya_now()
        else:
            await self._code_line(text)

    # ----- Pause and take-over -----

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    async def visitor_paused(self, caller: str, payload: str) -> str:
        """`guide.pause` from the visitor's browser: the bar's Pause, or a click of their own on the app.
        The guide falls silent, stops hearing them and leaves their screen alone until they resume."""
        if caller != self._visitor:
            return encode({"ok": False, "error": "Only the visitor can pause the tour."})
        if self.closing:
            return encode({"ok": False, "error": "The tour is ending."})
        try:
            reason = read_pause(payload)
        except ControlRefused as error:
            return encode({"ok": False, "error": str(error)})
        self._sound_on.set()  # a click, so the browser plays sound now
        if self.paused:
            return encode({"ok": True})
        self._paused_at = self._clock()
        self._pauses += 1
        logger.info("Demo guide paused (%s) at the %s stop", reason, self.tour.stop)
        self._cancel_auto_advance()
        self._stop_hearing_the_visitor()
        self._interrupt()
        return encode({"ok": True})

    async def visitor_resumed(self, caller: str, payload: str) -> str:
        """`guide.resume` from the visitor's browser: reopen the stop's page if they wandered off, hear them
        again and have the model say it is picking up where it left off; a held walkthrough then carries on,
        and a work update held during the pause is said (or moves the tour on)."""
        if caller != self._visitor:
            return encode({"ok": False, "error": "Only the visitor can resume the tour."})
        if self.closing:
            return encode({"ok": False, "error": "The tour is ending."})
        try:
            wandered = read_resume(payload)
        except ControlRefused as error:
            return encode({"ok": False, "error": str(error)})
        if not self.paused:
            return encode({"ok": True})
        held, owed = self._held, self._screen_owed
        self._unpause()
        logger.info("Demo guide resumed at the %s stop", self.tour.stop)
        if not self._opened:
            return encode({"ok": True})  # the opening, held by the pause, follows and turns hearing on
        if held is not None and held[0] == "move_on":
            self._spawn(self._move_on_by_code(held[1]))
            return encode({"ok": True})
        stop = self.tour.stop
        # Put the stop's page back when the visitor left it, or a move code made while paused never
        # happened. Not once this stop's walkthrough has pressed a button: that moved the screen on
        # (into the interview room, say), and going back to the stop's first page would undo it.
        restart = (wandered or owed) and not self._in_interview and self._pressed_at != stop
        walking = self._walking > 0
        if restart:
            self._walk_epoch += 1  # the held walkthrough gives way to a fresh one from its first step
            self._code_replies += 1  # nothing else starts while the screen is put back
            try:
                await self._show_stop(stop)
            finally:
                self._code_replies -= 1
            if self.paused or self.closing or self.tour.stop != stop:  # paused again, or the tour moved on
                if self.paused and self._held is None:
                    self._held = held
                return encode({"ok": True})
        self._hear_the_visitor()
        self._spawn(self._welcome_back(held))
        if restart and walking:  # a finished walkthrough isn't walked again; the tour just moves on
            key = "job_resume_existing" if self._resume_exists else stop
            self._spawn(self._walk(STOP_WALKTHROUGHS.get(key, ()), stop))
        return encode({"ok": True})

    async def _welcome_back(self, held: tuple[str, str] | None) -> None:
        """Say the tour is picking up again, then act on a work update held during the pause."""
        await self._code_line(RESUMED)
        if held is not None and not self.closing and not self.paused:
            await self._act_on(*held)

    def _unpause(self) -> None:
        self._paused_at = None
        self._held = None
        self._screen_owed = False

    async def _until_resumed(self) -> bool:
        """Wait while the tour is paused. False when it is ending."""
        while self.paused and not self.closing:
            await asyncio.sleep(0.05)
        return not self.closing

    def _enter_interview(self) -> None:
        self._in_interview = True
        self._stop_hearing_the_visitor()

    def _leave_interview(self) -> None:
        self._in_interview = False
        self._hear_the_visitor()

    def _work_running(self) -> bool:
        """AI work is under way on the visitor's screen, so the tour should not move on by itself."""
        return (self._in_interview or self._work.last("tailor_resume") == "started"
                or self._work.last("interview") in ("preparing", "ready") or self._work.last("chat") == "answering")

    # ----- Walkthroughs -----

    async def _walk(self, steps, stop: str, *, failed_line: str = STEP_FAILED) -> None:
        """Walk through `steps` at `stop`, one at a time: wait for a quiet moment (the visitor may ask
        something in between, and the model answers), do the screen step, then say its line word for
        word. Ends early when the tour moves on or ends, or another walkthrough takes over; a screen step
        that doesn't work ends it with `failed_line` (the browser's words are logged). A pause holds it; the step the pause cut off is
        done again once the visitor resumes."""
        self._walking += 1
        index, pressed, epoch = 0, False, self._walk_epoch
        try:
            while index < len(steps):
                action, anchor, line = steps[index]
                if not await self._wait_for_a_quiet_moment(stop) or self._walk_epoch != epoch:
                    return
                pauses = self._pauses
                # A step a pause cut off is done again after it; a press that went through is never repeated.
                if action != "say" and not pressed:
                    failure = await self._screen_step(action, anchor)
                    logger.info("Demo guide step %s %s at the %s stop: %s", action, anchor, stop, failure or "done")
                    pressed = action in ("press", "ask_chat") and failure is None
                    if pressed:
                        self._pressed_at = stop
                    if self._pauses != pauses or failure == PAUSED:  # the browser saw the pause first
                        continue
                    if failure is not None:
                        await self._say(failed_line)
                        return
                if line:  # a press with no line just moves the screen on
                    logger.info("Demo guide saying the line for step %d at the %s stop", index + 1, stop)
                    await self._say(line)
                    logger.info("Demo guide finished the line for step %d at the %s stop", index + 1, stop)
                if self._pauses != pauses:
                    continue
                index, pressed = index + 1, False
        finally:
            self._walking -= 1
            if self._agent_state == "listening" and not self._visitor_talking:
                self._arm_auto_advance()

    async def _wait_for_a_quiet_moment(self, stop: str) -> bool:
        """Wait until nothing is being said, the visitor isn't talking (nor just finished, since their turn
        may still be ending) and code isn't moving the tour. False when the tour left `stop` or is ending."""
        loop = asyncio.get_running_loop()
        deadline, quiet_since = loop.time() + WALK_WAIT_SECONDS, None
        while loop.time() < deadline:
            if self.closing or self.tour.stop != stop:
                return False
            if self.paused:  # held, however long the pause: the wait starts again once it ends
                deadline, quiet_since = loop.time() + WALK_WAIT_SECONDS, None
                await asyncio.sleep(0.05)
                continue
            busy = (self._session.current_speech is not None or self._visitor_talking or self._moving_on
                    or self._code_replies or loop.time() - self._visitor_spoke_at < self._visitor_settle_seconds)
            quiet_since = None if busy else (quiet_since or loop.time())
            if quiet_since is not None and loop.time() - quiet_since >= self._walk_gap_seconds:
                return True
            await asyncio.sleep(0.05)
        return False

    async def _screen_step(self, action: str, anchor: str | None) -> str | None:
        """Open a page (for "open", `anchor` is the page, of the tour's saved job), highlight, point at or
        press `anchor` on the visitor's screen, or send the chat demo's question ("ask_chat"). Returns None
        when it worked (a highlight of a part that isn't shown still counts: the line is said anyway; a
        "point" doesn't), else what went wrong in plain words."""
        if action == "open":
            try:
                payload = navigate_payload(anchor, self._job_title)
            except ScreenRequestRefused as error:  # no saved job to open
                return str(error)
            answer = await self._rpc(NAVIGATE, payload)
            if isinstance(answer, dict) and answer.get("ok") is True:
                self.screen_moves.append((NAVIGATE, payload))
                return None
            return answer if isinstance(answer, str) else navigate_result(answer, anchor)
        if action in ("highlight", "point"):
            payload = highlight_payload(anchor)
            answer = await self._rpc(HIGHLIGHT, payload)
            if isinstance(answer, dict) and answer.get("ok") is True and answer.get("visible") is True:
                self.screen_moves.append((HIGHLIGHT, payload))
                return None
            if action == "highlight":
                return None
            return answer if isinstance(answer, str) else highlight_result(answer, anchor)
        method, payload = (ASK_CHAT, {}) if action == "ask_chat" else (PRESS, press_payload(anchor))
        answer = await self._rpc(method, payload)
        if isinstance(answer, dict) and answer.get("ok") is True:
            self.screen_moves.append((method, payload))
            return None
        if isinstance(answer, dict) and answer.get("paused") is True:
            return PAUSED  # the visitor paused the tour before the click: done again once they resume
        if isinstance(answer, str):
            return answer
        return press_result(answer, anchor) if method == PRESS else press_result(answer, "chat send message")

    # ----- Moving on by itself -----

    def _arm_auto_advance(self) -> None:
        """The guide just fell silent: once a stop's walkthrough is done, unless someone talks or AI work
        is running, move on in a few seconds, so a visitor who only watches never has to do anything."""
        self._cancel_auto_advance()
        if self.closing or not self._hearing or self._walking or self.paused:
            return  # before the opening, in a practice interview, mid-walkthrough, paused, or ending
        self._advance_timer = asyncio.get_running_loop().call_later(self._auto_advance_seconds, self._auto_advance)

    def _cancel_auto_advance(self) -> None:
        if self._advance_timer is not None:
            self._advance_timer.cancel()
            self._advance_timer = None

    def _auto_advance(self) -> None:
        self._advance_timer = None
        if (self.closing or self.paused or self._moving_on or self._code_replies or self._walking
                or self._visitor_talking or not self._hearing or self._agent_state != "listening"
                or self._session.current_speech is not None or self._work_running()):
            return
        self._spawn(self._move_on_by_code())

    def end_by_model(self, handle) -> None:
        """`end_tour`: the goodbye follows once the tool's own response has ended."""
        if not self._tool_allowed():
            return
        self.end("completed" if self.tour.at_last_stop else "ended_by_visitor", speak=True, after=handle)

    # ----- Ending -----

    def end(self, reason: FinishReason, *, speak: bool, after=None) -> None:
        """End the tour from code: stop listening, say goodbye when it fits, then finish with Rails."""
        if self._ending is not None or self._finish_started or self._left:
            return
        self._ending = reason
        self.phase = "closing"
        self._stop_hearing_the_visitor()
        if after is None:  # a limit or a failure: what is being said now is cut off
            self._interrupt()
        self._spawn(self._close(reason, speak, after))

    async def _close(self, reason: FinishReason, speak: bool, after) -> None:
        if after is not None:
            with contextlib.suppress(TimeoutError, RuntimeError):
                await asyncio.wait_for(after.wait_for_playout(), AFTER_TOOL_WAIT_SECONDS)
        await self._wait_until_nothing_is_spoken()
        if speak and reason in GOODBYES and self._visitor is not None and not self._reporter.ended:
            await self._say(GOODBYES[reason], allow_interruptions=False, wait_seconds=CLOSING_WAIT_SECONDS)
        self._finish(reason)

    async def _wait_until_nothing_is_spoken(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + SPEECH_SETTLE_SECONDS
        while self._session.current_speech is not None and loop.time() < deadline:
            await asyncio.sleep(0.05)
        if self._session.current_speech is not None:
            self._interrupt()

    def _finish(self, reason: FinishReason) -> None:
        """Send the final heartbeat and the finish, then leave once they are delivered. Once only."""
        self._queue_finish(reason)
        self._leave_soon()

    def _queue_finish(self, reason: FinishReason) -> None:
        """Queue the final heartbeat and the finish naming it (so Rails can tell whether the bill is
        complete). Once only; nothing is queued once Rails has ended the connection."""
        if self._finish_started:
            return
        self._finish_started = True
        self._ending = self._ending or reason
        self.phase = "ended"
        self._stop_hearing_the_visitor()
        if not self._reporter.ended:
            heartbeat = self._heartbeat(final=True)
            self._reporter.deliver(heartbeat)
            self._reporter.deliver(Finish(reason, final_sequence=heartbeat.sequence))

    def _unrequested_end_reason(self) -> FinishReason:
        """Why the tour is over when it ended without the guide finishing it: the ending already under
        way, the visitor having left, or else a failure."""
        if self._ending is not None and self._ending != "ended":
            return self._ending
        return "visitor_left" if self._away_since is not None else "failed"

    def finish_on_shutdown(self) -> None:
        """The job is shutting down without the guide having finished (LiveKit closed the room or the
        process): queue the final heartbeat and the finish now, so usage so far is billed and Rails need
        not wait for its quiet-connection job. Does nothing once the finish has started or Rails ended it."""
        if self._finish_started or self._reporter.ended:
            return
        self._queue_finish(self._unrequested_end_reason())
        self._left = True  # the job is already ending: nothing else to leave

    def _rails_ended(self) -> None:
        """Rails ended the connection (End, the quiet-connection job, an expired demo): leave at once."""
        self._interrupt()
        self._ending = self._ending or "ended"
        self.phase = "ended"
        self._stop_hearing_the_visitor()
        self._leave_soon()

    def _leave_soon(self) -> None:
        if self._left:
            return
        self._left = True
        self._spawn(self._leave_after_deliveries())

    async def _leave_after_deliveries(self) -> None:
        await self._reporter.delivered()
        self._leave()

    async def delivered(self, wait_seconds: float | None = None) -> None:
        await self._reporter.delivered(wait_seconds)

    def stop_delivering(self) -> None:
        self._reporter.stop()

    @property
    def finished(self) -> bool:
        return self._reporter.finished

    def _interrupt(self) -> None:
        try:
            self._session.interrupt(force=True)
        except RuntimeError as error:
            logger.info("Demo guide interrupt skipped: %s", type(error).__name__)

    # ----- The clock and heartbeats -----

    async def tick_forever(self, seconds: float = 1.0) -> None:
        while not self._left:
            await asyncio.sleep(seconds)
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 - one failed tick must not stop the clock
                logger.warning("Demo guide tick failed: %s", type(error).__name__)

    def tick(self) -> None:
        """Count tour time while the visitor is here (paused too) and enforce the time and pause limits."""
        now = self._clock()
        if self.phase != "touring" or self._ending is not None:
            return
        if now - self._started_at >= WALL_CLOCK_SECONDS:
            self.end("time_limit", speak=True)
            return
        if self._away_since is not None:
            self._last_tick = now
            if now - self._away_since >= AWAY_GRACE_SECONDS:
                self.end("visitor_left", speak=False)
            return
        elapsed = 0.0 if self._last_tick is None else max(now - self._last_tick, 0.0)
        self._last_tick = now
        self._counted += elapsed
        self._seconds_left -= elapsed
        if self._seconds_left <= 0:
            self.end("time_limit", speak=True)
        elif self._paused_at is not None and now - self._paused_at >= PAUSE_LIMIT_SECONDS:
            logger.info("Demo guide pause ran past its limit; ending the tour")
            self.end("idle", speak=False)  # the visitor is exploring on their own: no goodbye over them

    async def heartbeat_forever(self, seconds: float = 30.0) -> None:
        while not self._left:
            await asyncio.sleep(seconds)
            if not self._finish_started:
                self._reporter.deliver(self._heartbeat())

    def _heartbeat(self, *, final: bool = False) -> SendHeartbeat:
        counted = math.ceil(self._counted) if final else math.floor(self._counted)
        delta, self._billed = max(counted - self._billed, 0), max(counted, self._billed)
        self._sequence += 1
        return SendHeartbeat(self._sequence, delta, final=final)

    def _heartbeat_replied(self, reply: GuideHeartbeatReply) -> None:
        if reply.action == "wrap_up":
            self.end("time_limit" if reply.reason == "time_limit" else "allowance", speak=True)

    # ----- Hearing the visitor and keeping the conversation small -----

    def _hear_the_visitor(self) -> None:
        if not self._hearing and not self.closing and not self._in_interview and not self.paused:
            self._session.input.set_audio_enabled(True)
            self._hearing = True
            logger.info("Demo guide is listening to the visitor")
            if self._agent_state == "listening" and not self._visitor_talking:
                self._arm_auto_advance()  # the guide already fell silent before it could hear

    def _stop_hearing_the_visitor(self) -> None:
        if self._hearing:
            self._session.input.set_audio_enabled(False)
            self._hearing = False
            logger.info("Demo guide stopped listening to the visitor")
        if self._visitor_talking:  # with the input off, LiveKit may never say they stopped
            self._visitor_talking = False
            self._visitor_spoke_at = asyncio.get_running_loop().time()

    def on_agent_state_changed(self, event: AgentStateChangedEvent) -> None:
        """LiveKit callback: once the guide is listening again, cut its conversation back if needed and
        start the wait before the tour moves on by itself."""
        self._agent_state = event.new_state
        if event.new_state == "listening":
            self.trim_if_needed()
            if not self._visitor_talking:
                self._arm_auto_advance()
        else:
            self._cancel_auto_advance()

    @staticmethod
    def visitor_said_words(heard: str) -> bool:
        """Whether the visitor turn that just ended had words in it. The voice detector takes any sound (a
        click, a cough, the guide's own voice echoing back) as speech, and transcription makes noise into
        filler ("you", "thank you"); a turn with only that gets no reply, or the model would answer it
        ("Hi there!") as if the visitor had spoken."""
        words = _word_count(heard)
        logger.info("Demo guide visitor turn had %d words", words)
        return words > 0

    def on_user_state_changed(self, event: UserStateChangedEvent) -> None:
        """LiveKit callback: the visitor talking stops the tour moving on; their falling silent with no
        reply (a cough, a word to someone else) starts the wait again."""
        talking = event.new_state == "speaking"
        if talking != self._visitor_talking:
            logger.info("Demo guide heard the visitor %s talking (hearing=%s)", "start" if talking else "stop", self._hearing)
        if self._visitor_talking and not talking:
            self._visitor_spoke_at = asyncio.get_running_loop().time()
        self._visitor_talking = talking
        if self._visitor_talking:
            self._cancel_auto_advance()
        elif self._agent_state == "listening":
            self._arm_auto_advance()

    def trim_if_needed(self) -> None:
        if self._agent is None or self._trimming or self.closing:
            return
        if not self._trim_wanted and len(self._agent.chat_ctx.items) <= MAX_CONTEXT_ITEMS:
            return
        self._trimming = True
        self._spawn(self._trim())

    async def _trim(self) -> None:
        """Keep only the last few conversation items, while nothing is being said. LiveKit turns the
        update into deletes for exactly the items the realtime session holds."""
        try:
            # "listening" comes just before the finished reply lets go of the session; wait for that.
            loop = asyncio.get_running_loop()
            deadline = loop.time() + TRIM_SETTLE_SECONDS
            while self._session.current_speech is not None and loop.time() < deadline:
                await asyncio.sleep(0.05)
            if self._session.current_speech is not None or self.closing:
                return  # the next quiet moment tries again
            chat_ctx = self._agent.chat_ctx.copy().truncate(max_items=KEEP_CONTEXT_ITEMS)
            await self._agent.update_chat_ctx(chat_ctx)
            self._trim_wanted = False
        except Exception as error:  # noqa: BLE001 - the model keeps the longer conversation (costlier, still correct)
            logger.warning("Demo guide conversation not trimmed: %s", type(error).__name__)
        finally:
            self._trimming = False

    # ----- Room and session callbacks -----

    def on_participant_connected(self, participant) -> None:
        if not is_visitor(participant):
            return
        self._visitor = participant.identity
        if self._away_since is not None:
            self._away_since, self._last_tick = None, self._clock()

    def on_participant_disconnected(self, participant) -> None:
        if participant.identity != self._visitor:
            return
        self._visitor = None
        if self._away_since is None:
            self._away_since = self._clock()
        if not self._finish_started:  # ask Rails now whether the visitor ended the tour
            self._reporter.deliver(self._heartbeat())

    def visitor_absent(self) -> None:
        """The agent joined a room the visitor is not in (yet): wait for them as if they had left."""
        self._away_since = self._clock()

    def on_session_close(self, event: CloseEvent) -> None:
        """LiveKit callback: the AgentSession closed without the guide leaving. A model error finishes
        the tour as `failed`; any other close finishes it with the ending already under way, as
        `visitor_left` when the visitor is away, or else as `failed`. Either way the final heartbeat
        goes first, so usage up to now is billed."""
        if self._left:
            return
        logger.warning("Demo guide AgentSession closed: %s", event.reason.value)
        self._finish("failed" if event.reason == CloseReason.ERROR else self._unrequested_end_reason())


ENDING = "The tour is ending; say nothing more."
SCREEN_MOVES = (NAVIGATE, HIGHLIGHT, PRESS, ANSWER, ASK_CHAT)  # browser calls that change the visitor's screen

PageName = Annotated[str, Field(description="The page to open.", json_schema_extra={"enum": list(PAGES)})]
AnchorName = Annotated[str, Field(description="The part of the current page to highlight.",
                                  json_schema_extra={"enum": list(ANCHORS)})]
# The stops a skip can go to (every stop after welcome). An enum, so the model can't send a page name
# such as job_interview; the runner still refuses a stop that isn't ahead of the current one.
SkipStopName = Annotated[str, Field(description="The stop the visitor asked for.",
                                    json_schema_extra={"enum": list(STOPS[1:])})]
DemoName = Annotated[str, Field(description="The demo to show.", json_schema_extra={"enum": list(EXTRA_DEMOS)})]


class DemoGuideAgent(Agent):
    """The guide: one agent for the whole tour. Its instructions are replaced at each stop."""

    def __init__(self, *, runner: DemoGuideRunner):
        super().__init__(instructions=guide_instructions(runner.tour.stop))
        self._runner = runner

    async def on_enter(self) -> None:
        self._runner.start(self)

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        """No reply of LiveKit's own once the tour is ending (the goodbye is the last thing said) or while
        the guide isn't hearing the visitor (in a practice interview, or paused)."""
        if self._runner.closing or self._runner.in_interview or self._runner.paused:
            raise StopResponse()
        if not self._runner.visitor_said_words(new_message.text_content or ""):
            raise StopResponse()

    @function_tool()
    async def go_to(self, page: PageName, job_title: str | None = None) -> str:
        """Open a page on the visitor's screen.

        Args:
            page: The page to open.
            job_title: For job, job_resume, job_resume_write and job_interview only: the saved job's exact title, as
                describe_screen read it on the jobs page.
        """
        return await self._runner.navigate(page, job_title)

    @function_tool()
    async def highlight(self, anchor: AnchorName) -> str:
        """Outline one part of the current page on the visitor's screen, while you talk about it.

        Args:
            anchor: The part of the current page to highlight.
        """
        return await self._runner.highlight(anchor)

    @function_tool()
    async def describe_screen(self) -> str:
        """Find out what the visitor's screen shows now: the page, the parts you can highlight on it and
        any saved job titles shown."""
        return await self._runner.describe_screen()

    @function_tool()
    async def show_me(self, demo: DemoName) -> "str | llm.ToolResult":
        """Show the visitor a short demo of something they asked to see, on their screen, with its lines said
        for you. Say nothing yourself.

        Args:
            demo: career_chat (the career chat answering a question), practice_questions, resume_export
                (downloading a resume) or gap_answers (answering a job's gaps).
        """
        return await self._runner.show_me(demo)

    @function_tool()
    async def answer_as_maya(self, answer: str) -> str:
        """Type an answer to the practice interview question on screen, as Maya, and submit it.

        Args:
            answer: Maya's answer in the first person: three to five plain sentences.
        """
        return await self._runner.answer_as_maya(answer)

    @function_tool()
    async def next_stop(self, skip_to: SkipStopName | None = None) -> "str | llm.ToolResult":
        """Move the tour on to the next stop once the current one is covered, or skip ahead when the
        visitor asks. Then carry on with the new stop.

        Args:
            skip_to: Only to skip ahead: the stop the visitor asked for. Practice interviews, spoken or
                typed, are interview_prep. Leave empty to go to the next stop.
        """
        return await self._runner.next_stop(skip_to)

    @function_tool()
    async def end_tour(self, context: RunContext) -> None:
        """End the tour because the visitor is done or wants to stop. Say nothing: the goodbye is spoken for you."""
        self._runner.end_by_model(context.speech_handle)


async def run_demo_guide(ctx, *, rails, make_session, clock=time.monotonic, tick_seconds: float = 1.0,
                         heartbeat_seconds: float = 30.0, tracer=None,
                         rpc_timeout_seconds: float = RPC_TIMEOUT_SECONDS,
                         delivery_wait_seconds: float = DELIVERY_WAIT_SECONDS,
                         auto_advance_seconds: float = AUTO_ADVANCE_SECONDS,
                         walk_gap_seconds: float = WALK_GAP_SECONDS,
                         visitor_settle_seconds: float = VISITOR_SETTLE_SECONDS) -> None:
    """Run one dispatched demo guide job.

    `rails` is a RailsDemoGuideClient and `make_session()` builds the AgentSession. The agent joins the
    room only after Rails accepted the claim; a refused claim ends the job without joining. Anything that
    fails after a successful claim finishes the connection as `failed` before the job ends.
    """
    tracer = tracer or trace.get_tracer("demo_guide")
    span = claimed_id = None
    try:
        dispatch = GuideDispatch.model_validate_json(ctx.job.metadata)
        connection_id = dispatch.demo_guide_connection_id
        with record_prompt_version(DEMO_GUIDE_PROMPT_VERSION):
            span = tracer.start_span("demo_guide.session", attributes={"demo_guide_connection_id": connection_id})
        with trace.use_span(span, end_on_exit=False):
            claim = await rails.claim(connection_id, room_name=ctx.job.room.name)
            claimed_id = connection_id
            await ctx.connect()
            session = make_session()
            runner = DemoGuideRunner(session=session, rails=rails, connection_id=connection_id,
                                     seconds_left=claim.seconds_left, heartbeat_sequence=claim.heartbeat_sequence,
                                     room=ctx.room,
                                     leave=lambda: ctx.shutdown(reason="demo guide finished"), clock=clock,
                                     rpc_timeout_seconds=rpc_timeout_seconds,
                                     delivery_wait_seconds=delivery_wait_seconds,
                                     auto_advance_seconds=auto_advance_seconds, walk_gap_seconds=walk_gap_seconds,
                                     visitor_settle_seconds=visitor_settle_seconds)

            async def visitor_turned_sound_on(data: rtc.RpcInvocationData) -> str:
                return runner.visitor_turned_sound_on(data.caller_identity)

            # Registered at once: the browser says so as soon as the agent joins, often before the session starts.
            ctx.room.local_participant.register_rpc_method(SOUND_ON, visitor_turned_sound_on)
            session.on("agent_state_changed", runner.on_agent_state_changed)
            session.on("user_state_changed", runner.on_user_state_changed)
            session.on("close", runner.on_session_close)
            ctx.room.on("participant_connected", runner.on_participant_connected)
            ctx.room.on("participant_disconnected", runner.on_participant_disconnected)
            for participant in ctx.room.remote_participants.values():
                runner.on_participant_connected(participant)
            if not any(is_visitor(participant) for participant in ctx.room.remote_participants.values()):
                runner.visitor_absent()
            # Voice only: room text (LiveKit's `lk.chat` topic) would reach the model as visitor words.
            room_options = room_io.RoomOptions(close_on_disconnect=False, text_input=False)
            await session.start(DemoGuideAgent(runner=runner), room=ctx.room, record=False, room_options=room_options)

            async def visitor_pressed_next(data: rtc.RpcInvocationData) -> str:
                return await runner.visitor_pressed_next(data.caller_identity)

            async def work_changed(data: rtc.RpcInvocationData) -> str:
                return await runner.work_changed(data.caller_identity, data.payload)

            async def visitor_paused(data: rtc.RpcInvocationData) -> str:
                return await runner.visitor_paused(data.caller_identity, data.payload)

            async def visitor_resumed(data: rtc.RpcInvocationData) -> str:
                return await runner.visitor_resumed(data.caller_identity, data.payload)

            ctx.room.local_participant.register_rpc_method(VISITOR_NEXT, visitor_pressed_next)
            ctx.room.local_participant.register_rpc_method(PAUSE, visitor_paused)
            ctx.room.local_participant.register_rpc_method(RESUME, visitor_resumed)
            ctx.room.local_participant.register_rpc_method(WORK_UPDATE, work_changed)
            background = [asyncio.create_task(runner.tick_forever(tick_seconds)),
                          asyncio.create_task(runner.heartbeat_forever(heartbeat_seconds))]
    except Exception as error:  # noqa: BLE001 - any start failure ends the job; a claimed one is finished first
        logger.warning("Demo guide could not start: %s", type(error).__name__)
        if claimed_id is not None:
            await finish_failed_start(rails, claimed_id)
        if span is not None:
            span.set_status(trace.Status(trace.StatusCode.ERROR, type(error).__name__))
            span.end()
        ctx.add_shutdown_callback(rails.aclose)
        ctx.shutdown(reason="demo guide unavailable")
        return

    async def stop_and_record_cost() -> None:
        for task in background:
            task.cancel()
        runner.finish_on_shutdown()  # a shutdown the guide did not ask for still sends the final heartbeat and finish
        span.set_attributes({"tour_stop": runner.tour.stop, "end_reason": runner.end_reason or "shutdown"})
        record_provider_cost(span, runner.usage_totals().cost_microdollars(), provider="openai", model=ANSWER_MODEL)
        span.end()  # before any wait, so the tracing flush callback that runs beside this one sees it
        await runner.delivered(SHUTDOWN_DELIVERY_SECONDS)  # what is queued gets a short bounded wait
        runner.stop_delivering()
        await rails.aclose()

    ctx.add_shutdown_callback(stop_and_record_cost)
