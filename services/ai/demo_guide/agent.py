"""Run one voice demo guide room: the model-led guide, its screen tools, Rails reports and hard limits.

This is the LiveKit adapter for the demo guide (docs/architecture/demo-guide.md, "Phase 2 contract").
One `DemoGuideAgent` runs the whole tour on OpenAI's realtime model. The model leads the talk; code
keeps the tour's place (demo_guide/tour_state.py), moves the visitor's screen when the model asks,
counts time, reports to Rails and ends the tour.

The model's tools: `go_to`, `highlight` and `describe_screen` call the visitor participant's LiveKit
RPC methods (`guide.navigate`, `guide.highlight`, `guide.describe_screen`) with the contract's exact
payloads, after checking the contract's page and anchor lists here too (demo_guide/screen_tools.py).
`next_stop` moves the tour on (or skips ahead), records the stop with Rails and swaps in that stop's
instructions. `end_tour` hands the goodbye to code. Every tool answers the model with one short plain
sentence, never JSON; a screen call that fails or times out becomes a sentence and the tour goes on.

The visitor's browser can call two methods on the agent. `guide.next` is the bar's Next button: how a
visitor without a microphone moves the tour on. Code (not the model) moves to the next stop, or ends
the tour at the last one, then tells the model to carry on. `guide.work_update` (phase 3) reports that
real AI work the visitor started with the app's own button changed (demo_guide/work_updates.py); code
turns each new status into a fixed sentence and the model says a short line about it. While a typed
practice interview question is on screen (`interview`/`active`) the guide is quiet: it stops what it is
saying, stops hearing the visitor and starts no replies, not even after a submitted answer (the
interviewer's next question follows within seconds). It hears the visitor and carries on again when
they leave the interview, it fails, or they press Next. Each stop's starting screen is opened by code
(`_show_stop`), not the model, and only the visitor moves the tour on: in a reply code asked for, the
model's next_stop changes nothing. Quiet time is still tour time on the clock, and endings (limits, goodbyes) still happen.
No visitor text reaches the model through either method, which is why room text input stays off.

Cost stays bounded: the model reads only the current stop's instructions, and its conversation is
cut back to the last few items at each new stop and whenever it grows past a cap, at a moment when
nothing is being said. The tour ends on Rails' heartbeat `wrap_up` (15 counted minutes or the guide's
spend cap), on a local copy of the clock, on a wall-clock cap, when the visitor leaves and does not
come back, on `end_tour`, on Rails ending the connection, or on an unrecoverable model error. A
session close or job shutdown the guide did not ask for still sends the final heartbeat and a finish
(`visitor_left` when the visitor is away, else `failed`). Every finish names its final heartbeat's
sequence, and an agent taking over a connection continues from the sequence Rails last applied.
LiveKit takes the visitor's turns on the worker as for live interviews (Silero VAD, adaptive
interruption, OpenAI's turn detection off). It never records audio and never logs what was said.
"""

import asyncio
import contextlib
import logging
import math
import time
from typing import Annotated, Literal

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentStateChangedEvent,
    CloseEvent,
    RunContext,
    StopResponse,
    ToolError,
    function_tool,
    llm,
    room_io,
)
from livekit.agents.voice.events import CloseReason
from openai.types.realtime import AudioTranscription
from openai.types.realtime.realtime_audio_config_input import NoiseReduction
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
    DESCRIBE_SCREEN,
    HIGHLIGHT,
    JOB_PAGES,
    MAX_JOB_TITLE,
    NAVIGATE,
    NO_ANSWER,
    NO_SCREEN,
    PAGES,
    TIMED_OUT,
    ScreenRequestRefused,
    browser_text,
    describe_result,
    encode,
    highlight_payload,
    highlight_result,
    navigate_payload,
    navigate_result,
    read_answer,
)
from demo_guide.settings import REALTIME_MODEL, TRANSCRIPTION_MODEL, VISITOR_IDENTITY_PREFIX, VOICE
from demo_guide.tour_state import StopRefused, TourState
from demo_guide.work_updates import WORK_UPDATE, WorkLog, WorkUpdateRefused, read_work_update
from live_interviews.agent import agent_session_options, endpointing
from live_interviews.usage import LiveUsageTotals
from prompts.demo_guide_instructions import (
    DEMO_GUIDE_PROMPT_VERSION,
    GOODBYES,
    OPENING,
    STOP_SECTIONS,
    VISITOR_PRESSED_NEXT,
    WORK_UPDATES,
    guide_instructions,
    moment_instructions,
)
from telemetry.provider_costs import record_provider_cost
from telemetry.tracing import record_prompt_version

logger = logging.getLogger(__name__)

FinishReason = Literal["completed", "ended_by_visitor", "visitor_left", "time_limit", "allowance", "failed"]


class GuideDispatch(BaseModel):
    """The job metadata Rails puts in the join token: only the connection's ID."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    demo_guide_connection_id: str


GUIDE_LANGUAGE = "en"
SILENCE_MS = 1_500  # the visitor's turn ends after this much quiet (a tour is quicker talk than an interview)
MAX_TOOL_STEPS = 6  # tool calls the model may chain in one turn (open a page, read it, highlight, ...)
RPC_TIMEOUT_SECONDS = 5.0  # longest wait for the visitor's browser to answer a screen call
VISITOR_NEXT = "guide.next"  # the one RPC method the visitor's browser calls on the agent (the Next button)
AWAY_GRACE_SECONDS = 60  # how long the guide waits for a visitor whose connection dropped
WALL_CLOCK_SECONDS = 25 * 60  # hard cap from the claim, whatever Rails' counted clock says
REPLY_SECONDS = 60.0  # longest wait for a reply code asked for (the opening) to finish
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
    """Keyword arguments for `AgentSession` beside the model: LiveKit takes the visitor's turns as in
    live interviews (live_interviews/agent.py, `agent_session_options`), with a shorter fixed silence."""
    options = agent_session_options(vad)
    options["turn_handling"] = {**options["turn_handling"], "endpointing": endpointing(SILENCE_MS)}
    return {**options, "max_tool_steps": MAX_TOOL_STEPS}


def guide_realtime_options() -> dict:
    """Keyword arguments for `openai.realtime.RealtimeModel`: the live interview models (Rails prices
    their usage), one voice, no server turn detection, noise reduction and English input transcription."""
    return {
        "model": REALTIME_MODEL,
        "voice": VOICE,
        "turn_detection": None,
        "input_audio_noise_reduction": NoiseReduction(type="far_field"),
        "input_audio_transcription": AudioTranscription(model=TRANSCRIPTION_MODEL, language=GUIDE_LANGUAGE),
    }


def is_visitor(participant) -> bool:
    return (participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
            and participant.identity.startswith(VISITOR_IDENTITY_PREFIX))


class DemoGuideRunner:
    """One tour's state outside the model: its place, the clock, the visitor's screen and Rails."""

    def __init__(self, *, session, rails, connection_id: str, seconds_left: int, room, leave,
                 heartbeat_sequence: int = 0, clock=time.monotonic, rpc_timeout_seconds: float = RPC_TIMEOUT_SECONDS,
                 delivery_wait_seconds: float = DELIVERY_WAIT_SECONDS):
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
        self._code_replies = 0  # replies code asked for (a Next press, a work update) now under way
        self._job_title: str | None = None  # the saved job the tour shows, once one has been opened
        self.screen_moves: list[tuple[str, dict]] = []  # screen moves code made at stop starts that worked (evals read it)
        self._quiet = False  # a practice interview question is on screen: say nothing, hear nothing
        self._work = WorkLog()
        self._tasks: set[asyncio.Task] = set()
        self._reporter = GuideReporter(rails, connection_id, usage_totals=self.usage_totals,
                                       on_heartbeat=self._heartbeat_replied, on_ended=self._rails_ended,
                                       delivery_wait_seconds=delivery_wait_seconds)

    def usage_totals(self) -> LiveUsageTotals:
        return LiveUsageTotals.from_model_usage(self._session.usage.model_usage, realtime_model=REALTIME_MODEL,
                                                transcription_model=TRANSCRIPTION_MODEL)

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
        spoken = await self._speak(OPENING, tool_choice="auto")
        # A Next press cuts the opening short, and a practice interview on screen silences it.
        if not spoken and not self.closing and not self._quiet and self.tour.stop == "welcome":
            logger.warning("Demo guide opening did not play")
            self.end("failed", speak=False)
            return
        self._hear_the_visitor()

    async def _speak(self, instructions: str, *, tool_choice: str, allow_interruptions: bool = True,
                     wait_seconds: float = REPLY_SECONDS, even_when_quiet: bool = False) -> bool:
        """Have the model say one reply code asked for and wait (bounded) until it ends. Nothing is said
        while the guide is quiet, unless `even_when_quiet` (the goodbye)."""
        if self._left or (self._quiet and not even_when_quiet):
            return False
        try:
            handle = self._session.generate_reply(instructions=instructions, tool_choice=tool_choice,
                                                  allow_interruptions=allow_interruptions)
        except RuntimeError as error:
            logger.warning("Demo guide reply could not start: %s", type(error).__name__)
            return False
        try:
            await asyncio.wait_for(handle.wait_for_playout(), wait_seconds)
        except (TimeoutError, RuntimeError) as error:
            logger.warning("Demo guide reply did not end in time: %s", type(error).__name__)
            with contextlib.suppress(RuntimeError):
                handle.interrupt(force=True)
            return False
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

    async def _rpc(self, method: str, payload: dict) -> dict | None | str:
        """Call the visitor's browser; returns its answer, or a plain sentence when the call failed."""
        if self._visitor is None:
            return NO_SCREEN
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

    async def next_stop(self, skip_to: str | None) -> str:
        """The model's `next_stop`. Only the visitor moves the tour on, so in a reply code asked for (to a
        Next press, which already moved it, or to a work update) it changes nothing: otherwise the
        visitor could lose a stop they never saw."""
        if not self._tool_allowed():
            return ENDING
        if self._code_replies:
            return (f"The tour stays at the {STOP_WORDS[self.tour.stop]} stop: the visitor moves it on with "
                    "Next or by asking. Carry on with it.")
        return await self._move_on(skip_to)

    async def _move_on(self, skip_to: str | None) -> str:
        """Move the tour on (or skip ahead), record it with Rails, give the model that stop's instructions and
        move the visitor's screen to where the stop starts. Returns what to tell the model."""
        try:
            stop = self.tour.advance(skip_to)
        except StopRefused as error:
            raise ToolError(str(error)) from None
        self._reporter.deliver(RecordStop(stop))
        self._trim_wanted = True  # at the next quiet moment, the earlier stops' talk is dropped
        moved = f"The tour is now at the {STOP_WORDS[stop]} stop."
        try:
            await self._agent.update_instructions(guide_instructions(stop))
            guidance = "Carry on with it as your instructions describe."
        except Exception as error:  # noqa: BLE001 - the stop's guidance goes in the tool result instead
            logger.warning("Demo guide instructions not updated for the new stop: %s", type(error).__name__)
            guidance = STOP_SECTIONS[stop].split("\n", 1)[1]
        shown = await self._show_stop(stop)
        return " ".join(part for part in (moved, shown, guidance) if part)

    async def _show_stop(self, stop: str) -> str:
        """Move the visitor's screen to where `stop` starts: code does it, so it happens every time and the
        model only talks. Returns plain sentences on what the screen now shows ("" when nothing moved)."""
        if stop == "library":
            return (await self._show("library", None, "library-summary"))[1]
        if stop in ("saved_job", "job_resume", "interview_prep"):
            # One saved job for all three stops: the one already shown, else the first one (a skip ahead).
            title = self._job_title or await self._first_saved_job()
            if title is None:
                return (await self._show("jobs", None, "jobs-list"))[1]
            if stop == "saved_job":
                return (await self._show("job", title, "job-posting"))[1]
            if stop == "job_resume":
                opened, said = await self._show("job_resume_write", title, "resume-start-writing")
                if opened:
                    return said
                # The write page redirects away when the job already has a resume; then show the resume tab.
                opened, other = await self._show("job_resume", title, "job-resume-tab")
                return other if opened else said
            return (await self._show("job_interview", title, "interview-start"))[1]
        if stop == "wrap_up":
            return (await self._show("home", None, "nav-chat"))[1]
        return ""

    async def _show(self, page: str, title: str | None, anchor: str) -> tuple[bool, str]:
        """Open `page` (for the saved job `title`) and highlight `anchor` on it. Returns whether the page
        opened and what to tell the model: what the screen shows, or why it didn't move (for example
        the page asked the visitor about unsaved changes)."""
        said = []
        if page is not None:
            answer = await self._rpc(NAVIGATE, navigate_payload(page, title))
            if not (isinstance(answer, dict) and answer.get("ok") is True):
                return False, answer if isinstance(answer, str) else navigate_result(answer, page)
            self.screen_moves.append((NAVIGATE, navigate_payload(page, title)))
            said.append(navigate_result(answer, page))
            if title is not None:
                self._job_title = title
                said.append(f'It is for Maya\'s saved job "{title}".')
        answer = await self._rpc(HIGHLIGHT, highlight_payload(anchor))
        if isinstance(answer, dict):
            if answer.get("ok") is True and answer.get("visible") is True:
                self.screen_moves.append((HIGHLIGHT, highlight_payload(anchor)))
            said.append(highlight_result(answer, anchor))
        return True, " ".join(said)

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
        self._moving_on = True
        self._quiet = False  # Next always resumes the tour, even from a practice interview
        try:
            self._interrupt()
            if self.tour.at_last_stop:
                self.end("completed", speak=True)
                return encode({"ok": True})
            moved = await self._move_on(None)
        finally:
            self._moving_on = False
        self._hear_the_visitor()
        self._spawn(self._code_reply(VISITOR_PRESSED_NEXT + " " + moved))
        return encode({"ok": True})

    async def _code_reply(self, sentence: str) -> None:
        """Have the model reply to something code tells it (a Next press, a work update). While it does,
        its next_stop changes nothing: only the visitor moves the tour on."""
        self._code_replies += 1
        try:
            await self._speak(moment_instructions(sentence), tool_choice="auto")
        finally:
            self._code_replies -= 1

    @property
    def quiet(self) -> bool:
        return self._quiet

    async def work_changed(self, caller: str, payload: str) -> str:
        """`guide.work_update` from the visitor's browser: real AI work changed. A new status becomes a
        fixed sentence the model speaks a short line about; `interview`/`active` makes the guide quiet
        instead. Returns the browser's JSON answer."""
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
        if (work, status) == ("interview", "active"):
            self._go_quiet()
        elif (work, status) == ("interview", "answered"):
            pass  # the interviewer's next question follows within seconds, so the guide stays quiet
        elif (work, status) == ("interview", "left") and not self._quiet:
            pass  # the visitor left by pressing Next, which the guide is already answering
        elif self._quiet and work == "interview" and status in ("left", "failed"):
            self._stop_being_quiet()
            self._spawn(self._code_reply(WORK_UPDATES[work, status]))
        elif not self._quiet:
            self._spawn(self._code_reply(WORK_UPDATES[work, status]))
        return encode({"ok": True})

    def _go_quiet(self) -> None:
        self._quiet = True
        self._stop_hearing_the_visitor()
        self._interrupt()

    def _stop_being_quiet(self) -> None:
        self._quiet = False
        self._hear_the_visitor()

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
            await self._speak(GOODBYES[reason], tool_choice="none", allow_interruptions=False,
                              wait_seconds=CLOSING_WAIT_SECONDS, even_when_quiet=True)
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
        """Count tour time while the visitor is here and enforce the time limits."""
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
        if not self._hearing and not self.closing and not self._quiet:
            self._session.input.set_audio_enabled(True)
            self._hearing = True

    def _stop_hearing_the_visitor(self) -> None:
        if self._hearing:
            self._session.input.set_audio_enabled(False)
            self._hearing = False

    def on_agent_state_changed(self, event: AgentStateChangedEvent) -> None:
        """LiveKit callback: once the guide is listening again, cut its conversation back if needed."""
        if event.new_state == "listening":
            self.trim_if_needed()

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

PageName = Annotated[str, Field(description="The page to open.", json_schema_extra={"enum": list(PAGES)})]
AnchorName = Annotated[str, Field(description="The part of the current page to highlight.",
                                  json_schema_extra={"enum": list(ANCHORS)})]


class DemoGuideAgent(Agent):
    """The realtime guide: one agent for the whole tour. Its instructions are replaced at each stop."""

    def __init__(self, *, runner: DemoGuideRunner):
        super().__init__(instructions=guide_instructions(runner.tour.stop))
        self._runner = runner

    async def on_enter(self) -> None:
        self._runner.start(self)

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        """No reply of LiveKit's own once the tour is ending (the goodbye is the last thing said) or while
        the guide is quiet during a practice interview."""
        if self._runner.closing or self._runner.quiet:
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
        """Outline one part of the current page on the visitor's screen for a few seconds, while you talk about it.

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
    async def next_stop(self, skip_to: str | None = None) -> str:
        """Move the tour on to the next stop once the current one is covered, or skip ahead when the
        visitor asks. Then carry on with the new stop.

        Args:
            skip_to: Only to skip ahead: the stop the visitor asked for (library, saved_job, job_resume,
                interview_prep or wrap_up). Leave empty to go to the next stop.
        """
        return await self._runner.next_stop(skip_to)

    @function_tool()
    async def end_tour(self, context: RunContext) -> None:
        """End the tour because the visitor is done or wants to stop. Say nothing: the goodbye is spoken for you."""
        self._runner.end_by_model(context.speech_handle)


async def run_demo_guide(ctx, *, rails, make_session, clock=time.monotonic, tick_seconds: float = 1.0,
                         heartbeat_seconds: float = 30.0, tracer=None,
                         rpc_timeout_seconds: float = RPC_TIMEOUT_SECONDS,
                         delivery_wait_seconds: float = DELIVERY_WAIT_SECONDS) -> None:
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
                                     delivery_wait_seconds=delivery_wait_seconds)
            session.on("agent_state_changed", runner.on_agent_state_changed)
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

            ctx.room.local_participant.register_rpc_method(VISITOR_NEXT, visitor_pressed_next)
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
        record_provider_cost(span, runner.usage_totals().cost_microdollars(), provider="openai", model=REALTIME_MODEL)
        span.end()  # before any wait, so the tracing flush callback that runs beside this one sees it
        await runner.delivered(SHUTDOWN_DELIVERY_SECONDS)  # what is queued gets a short bounded wait
        runner.stop_delivering()
        await rails.aclose()

    ctx.add_shutdown_callback(stop_and_record_cost)
