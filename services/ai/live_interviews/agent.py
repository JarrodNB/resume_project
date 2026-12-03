"""Connect one live interview's LiveKit room to the controller, the realtime model and Rails.

This is the LiveKit adapter: interview decisions live in live_interviews.controller and delivery
to Rails in live_interviews.reporter. It claims the connection and reads the inputs before it
joins the room, turns LiveKit callbacks (transcripts, the `interview.choose` RPC, speaking state,
participants, the session closing) into controller events, and carries out the controller's
actions. It never records audio and never logs spoken text.

LiveKit takes the turns on the worker (client-side turn-taking): a Silero voice activity detector
hears when the candidate speaks, their turn ends after the quiet their "Silence length" setting
picks, and OpenAI's own turn detection is off. LiveKit also handles talking over the interviewer:
a sound pauses it, a false alarm resumes it, a listener's "mm-hm" is ignored (adaptive
interruption) and a real cut-in stops it. The realtime model has no tools and never replies on
its own: LiveKit's automatic reply to each candidate turn is stopped (`on_user_turn_completed`
raises `StopResponse`), and every interviewer turn is one the controller asked for
(`GenerateReply`), tagged with its purpose so the controller knows what to save. After each
candidate turn the controller asks the turn decider what the candidate meant (`DecideTurn`); the
adapter runs it as a background task outside the controller's lock, with its own time limit, and
hands the answer back as `TurnDecided` (`_decide`).

It also keeps the realtime model's conversation short: once a new question (or a retried one) has
been asked, every conversation item before that question's opening is deleted, so each reply reads
only the current question's turns instead of the whole interview (`_forget_turns_before`). A
candidate turn that is not speech (no words, or echo) is deleted too (`_forget_empty_turn`).

The LiveKit behaviour it relies on (late transcripts, preambles, rejoining participants, a
session LiveKit closes on its own) is described with source references in
docs/architecture/interview-sessions.md, "Live conversation mode".
"""

import asyncio
import json
import logging
import time
from collections import deque

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentStateChangedEvent,
    CloseEvent,
    ConversationItemAddedEvent,
    StopResponse,
    UserStateChangedEvent,
    inference,
    llm,
    room_io,
)
from livekit.agents.voice.events import CloseReason
from openai.types.realtime import AudioTranscription
from openai.types.realtime.realtime_audio_config_input import NoiseReduction
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict

from agents.live_turn_decider_agent import (
    decide_live_turn,
    live_turn_decider_model,
    warm_live_turn_decider,
)
from live_interviews.controller import (
    CandidateJoined,
    CandidateLeft,
    CandidateTurnFinished,
    ChoiceIgnored,
    ClosingSpoken,
    ConnectionEnded,
    DecideTurn,
    EndRequested,
    EndSession,
    ForgetEarlierTurns,
    GenerateReply,
    HeartbeatDue,
    HeartbeatReplied,
    InterviewerTurnFinished,
    InterviewerTurnStarted,
    LiveAction,
    LiveEvent,
    LiveInterviewController,
    MenuChoice,
    ProgressNotSaved,
    PublishRoomState,
    ReportFinish,
    RequestDiscarded,
    SendHeartbeat,
    SessionClosed,
    SpeakingChanged,
    Started,
    Tick,
    TurnDecided,
    is_candidate_speech,
    spoken_word_count,
)
from live_interviews.instructions import build_live_instructions, live_question_blocks
from live_interviews.reporter import SERVER_ERROR_DELAYS, InterviewReport, LiveReporter
from live_interviews.settings import (
    DECIDE_TIMEOUT_SECONDS,
    DECIDER_MODEL,
    DECIDER_THINKING,
    PERSONA_VOICES,
    REALTIME_MODEL,
    TRANSCRIPTION_MODEL,
)
from live_interviews.usage import LiveDeciderUsage, LiveUsageTotals
from privacy.contact_mask import contact_scope
from prompts.live_interviewer_instructions import LIVE_INTERVIEWER_PROMPT_VERSION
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

    LiveKit 1.9 bundles Silero in its native `livekit-local-inference` package (the model is inside
    the installed library, loaded when it is imported), so nothing is downloaded. The worker builds
    it once per process at prewarm, before any interview; each session opens its own stream with
    its own state. It runs on the worker's CPU."""
    return inference.VAD(model="silero")


def agent_session_options(vad) -> dict:
    """Keyword arguments for `AgentSession` beside the model: LiveKit takes the candidate's turns.

    `vad` (from `live_vad`) hears speech and `turn_detection="vad"` ends a turn after the candidate's
    chosen quiet (`endpointing`; the LiveKit turn-detector model is not used, so the "Silence
    length" setting keeps its meaning). With a VAD and VAD turn detection, LiveKit takes turns
    itself and OpenAI's server turn detection stays off (livekit-agents `voice/agent_activity.py`,
    `_resolve_rt_turn_detection_enabled`); the realtime model is also built without it.

    Talking over the interviewer is LiveKit's: sound pauses the interviewer's audio, a pause with no
    real turn after it resumes it (`resume_false_interruption`, `false_interruption_timeout`), and a
    real cut-in stops it. `mode: "adaptive"` adds LiveKit's interruption model, which tells a
    listener's "mm-hm" from a cut-in and drops such a turn (`on_end_of_turn`, "realtime backchannel
    detected"). It is set explicitly because LiveKit leaves it off by default on a self-hosted
    worker (`_resolve_interruption_detection`). It runs on LiveKit Cloud, signed with
    LIVEKIT_API_KEY/LIVEKIT_API_SECRET; when it is unavailable (the local LiveKit server, a quota
    used up) LiveKit logs it and falls back to VAD interruption without failing the session
    (`_fallback_to_vad_interruption`)."""
    return {"vad": vad, "turn_handling": {
        "turn_detection": "vad",
        "endpointing": endpointing(DEFAULT_SILENCE_MS),
        "interruption": {"mode": "adaptive", "min_duration": INTERRUPTION_MIN_SECONDS,
                         "resume_false_interruption": True, "false_interruption_timeout": FALSE_INTERRUPTION_SECONDS},
    }}


def realtime_model_options(persona: str) -> dict:
    """Keyword arguments for `openai.realtime.RealtimeModel`: model, persona voice, no server turn
    detection, noise reduction and input transcription (for the candidate's captions).

    OpenAI's turn detection is off (`turn_detection=None`): LiveKit ends the candidate's turns on
    the worker and commits each turn's audio (`agent_session_options`). OpenAI never ends a turn or
    replies on its own, and never cancels a reply because it heard sound. Its server VAD did both:
    a candidate changing their microphone volume once cut the feedback off three times. OpenAI
    still transcribes each committed turn. Far-field noise reduction filters room noise and the
    interviewer's own voice from laptop speakers before transcription.

    Interviews are in English only (the interviewer's instructions say so), so transcription is
    told the language: without it, noise or the interviewer's echo right after a turn could come
    back as words in another language (a lone "谢谢。")."""
    return {
        "model": REALTIME_MODEL,
        "voice": PERSONA_VOICES[persona],
        "turn_detection": None,
        "input_audio_noise_reduction": NoiseReduction(type="far_field"),
        "input_audio_transcription": AudioTranscription(model=TRANSCRIPTION_MODEL, language=INTERVIEW_LANGUAGE),
    }


INTERVIEW_LANGUAGE = "en"  # ISO-639-1: the only language live interviews are held in

MENU_OPTIONS = frozenset({"retry", "next", "feedback"})
# A candidate turn's timing (for the echo check) waits this long for its final transcript; older
# timings belong to turns whose transcription failed and are dropped, so a later transcript is
# matched to its own turn.
TURN_TIMING_SECONDS = 8.0
# How long leaving (and End interview's RPC answer) waits for reports still on their way to Rails.
# The browser's End wait (LIVE_END_AGENT_TIMEOUT_MS in apps/web useLiveInterviewRoom.ts) must stay
# above it: LiveKit cancels this RPC handler at the caller's response timeout.
DELIVERY_WAIT_SECONDS = 30.0
ROOM_STATE_SLOW_SECONDS = 5.0  # a room state publish this slow is logged (and still awaited)
# How long forgetting earlier questions waits for the interviewer to be quiet (no reply in progress). If it never is, this question keeps them; the next question's opening tries again.
FORGET_WAIT_SECONDS = 60.0
# LiveKit ends a candidate turn its silence length after their last speech. A turn it has not
# ended this much later than that was dropped (a listener's "mm-hm" over the interviewer), so the
# adapter closes it itself (`_turn_dropped`).
TURN_END_GRACE_SECONDS = 1.5


class LiveInterviewRunner:
    """Feed one session's events to the controller and carry out its actions in order.

    Controller steps run one at a time under a lock, but nothing under it waits for Rails, for
    LiveKit's room attributes (a separate task publishes the newest room state) or for the turn
    decider (a background task per decision): reports, heartbeats and the finish join one ordered
    delivery queue that a single background task sends through the reporter, and Rails' answers
    and decisions come back as controller events. So a slow Rails or decider never holds up a room
    choice, the clock or a transcript. Leaving waits (a bounded time) for the queue, so the finish
    still reaches Rails after everything reported before it.

    `decide_turn(context_text)` runs one turn decision and returns Pydantic AI's run result
    (`output`, `usage`).
    """

    def __init__(self, *, session, rails, connection_id: str, room, leave, decide_turn, clock=time.monotonic,
                 decide_timeout_seconds: float = DECIDE_TIMEOUT_SECONDS,
                 delivery_wait_seconds: float = DELIVERY_WAIT_SECONDS):
        self._session, self._room = session, room
        self._leave, self._clock = leave, clock
        self._decide_turn, self._decide_timeout_seconds = decide_turn, decide_timeout_seconds
        self._decider_usage = LiveDeciderUsage(DECIDER_MODEL)
        self._trace_span = trace.get_current_span()  # decider runs join the session's trace
        self._delivery_wait_seconds = delivery_wait_seconds
        self._interviewer_state = "initializing"  # LiveKit's agent state: thinking and speaking are busy
        self._quiet_changed = asyncio.Event()  # set when the agent state changes or a speech finishes
        self._forget_from: str | None = None  # the newest opening whose earlier turns are still to be deleted
        self._forget_items: set[str] = set()  # wordless candidate turns still to be deleted
        self._forget_task: asyncio.Task | None = None
        self._deliveries: asyncio.Queue = asyncio.Queue()  # Rails reports, heartbeats and the finish, in order
        self._delivery_task: asyncio.Task | None = None
        self._silence_ms = DEFAULT_SILENCE_MS  # the silence length LiveKit's endpointing uses now
        self.on_first_words = None  # called once, when the interviewer first starts speaking
        # The model hears the candidate only once a question has been asked (see `hear_the_candidate`).
        self._hearing = False
        self._session.input.set_audio_enabled(False)
        self._room_state_wanted: dict[str, str] | None = None  # the newest room state not yet published
        self._room_state_task: asyncio.Task | None = None
        # When the interviewer last stopped speaking (runner clock), and how long after that each
        # candidate turn began: the one being spoken now, then (start gap, end time) of those ended
        # but not yet transcribed, oldest first. None: the interviewer had not spoken yet or was
        # still speaking.
        self._interviewer_stopped_at: float | None = None
        self._turn_started_after: float | None = None
        self._ended_turns: deque[tuple[float | None, float]] = deque()
        # A candidate turn runs from their first sound until LiveKit ends it (`on_candidate_turn_ended`),
        # however often they pause within it; one LiveKit drops is closed by this timer instead.
        self._turn_open = False
        self._turn_drop_timer: asyncio.TimerHandle | None = None
        self._cut_off_speeches: list = []  # speech handles a room choice interrupted, still finishing
        self._speeches: list[tuple] = []  # (speech handle, purpose, request id) of each reply we asked for
        self._lost: set[int] = set()  # ids of our speeches whose generation a reconnect discarded
        self._button_notes: list[tuple] = []  # (speech handle, note) of each room button reply not yet heard
        self._controller = LiveInterviewController()
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self.finished = False  # Rails accepted the finish
        self._left = False
        self._reporter = LiveReporter(rails, connection_id, usage_totals=self.usage_totals, on_event=self._rails_event)

    def usage_totals(self) -> LiveUsageTotals:
        """The session's running provider usage so far, the turn decider's included."""
        return LiveUsageTotals.from_model_usage(
            self._session.usage.model_usage, realtime_model=REALTIME_MODEL, transcription_model=TRANSCRIPTION_MODEL,
            decider=self._decider_usage)

    def _spawn(self, event: LiveEvent) -> None:
        task = asyncio.create_task(self.handle(event))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def on_agent_state_changed(self, event: AgentStateChangedEvent) -> None:
        """LiveKit callback: the interviewer is busy while thinking of or speaking a reply, and a
        requested turn has started once it is speaking (the watchdog waits for that). The time it
        stops speaking (its audio has played out) is kept for the echo check (`on_user_state_changed`).

        LiveKit pausing the interviewer for the candidate's sound also leaves `speaking`, and
        resuming it returns to `speaking`; the controller just sees the interviewer busy again."""
        if event.old_state == "speaking" and event.new_state != "speaking":
            self._interviewer_stopped_at = self._clock()
            if not self._turn_open:
                self._clear_unheard_audio()
        if event.new_state == "speaking" and self.on_first_words is not None:
            first_words, self.on_first_words = self.on_first_words, None
            first_words()
        self._interviewer_state = event.new_state
        self._quiet_changed.set()
        self._spawn(SpeakingChanged("interviewer", event.new_state in ("thinking", "speaking")))
        if event.new_state == "speaking" and event.old_state != "speaking":
            speech = self._session.current_speech
            found = self._speech_entry(speech)
            if found is None and speech is not None and not speech.done():
                # Not a reply we asked for: after a reconnect OpenAI can still answer a request whose
                # wait LiveKit already failed, and LiveKit plays it as a reply of its own. Cut it off.
                logger.warning("Live interviewer speech we never asked for was cut off")
                self._cut_off_speeches.append(speech)
                try:
                    speech.interrupt(force=True)
                except RuntimeError as error:
                    logger.warning("Live cut-off skipped: %s", type(error).__name__)
                return
            purpose, request_id = (found[1], found[2]) if found else (None, None)
            logger.info("Live turn r%s started: %s", request_id, purpose)
            self._spawn(InterviewerTurnStarted(purpose, request_id))

    def on_user_state_changed(self, event: UserStateChangedEvent) -> None:
        """LiveKit callback: the VAD heard the candidate start or stop speaking.

        The controller hears one candidate turn per turn LiveKit takes, not per burst of sound: the
        candidate is speaking from their first sound until LiveKit ends the turn
        (`on_candidate_turn_ended`), even across pauses shorter than their silence length, just as
        OpenAI's server VAD reported it before. A turn that ended owes its final transcript; the
        controller waits for it (at most a few seconds) before deciding. If LiveKit drops the turn
        instead (adaptive interruption took it for a listener's "mm-hm"), no transcript comes, so
        a timer closes it (`_turn_dropped`).

        The turn's start is this callback's time on the runner's clock, set as the VAD hears speech
        and before LiveKit pauses the interviewer, so a candidate cutting in still sees the
        interviewer speaking (no gap)."""
        if event.new_state == "speaking":
            self._cancel_turn_drop_timer()
            if not self._turn_open:
                self._turn_open = True
                stopped = self._interviewer_stopped_at
                self._turn_started_after = (None if stopped is None or self._interviewer_state == "speaking"
                                            else self._clock() - stopped)
                self._spawn(SpeakingChanged("candidate", True))
        elif event.old_state == "speaking" and self._turn_open:
            self._cancel_turn_drop_timer()
            self._turn_drop_timer = asyncio.get_running_loop().call_later(
                self._silence_ms / 1000 + TURN_END_GRACE_SECONDS, self._turn_dropped)

    def on_candidate_turn_ended(self) -> None:
        """LiveKit ended the candidate's turn and committed its audio to the realtime model, which
        transcribes it (`LiveInterviewerAgent.on_user_turn_completed`). If the interviewer was
        speaking, LiveKit has already cut it off (`interrupt(source="user_turn")`) and its words
        reached the controller as an interrupted turn, so the controller hears that first."""
        self._cancel_turn_drop_timer()
        if not self._turn_open:
            return  # closed as dropped already; its transcript still arrives and is heard
        self._turn_open = False
        self._ended_turns.append((self._turn_started_after, self._clock()))
        self._spawn(SpeakingChanged("candidate", False))

    def _turn_dropped(self) -> None:
        """LiveKit never ended this turn: it dropped it (a backchannel over the interviewer, or a
        moment it takes no turns) and cleared its audio, so no transcript will come. The controller
        hears the turn end with nothing said, as it heard noise that transcribed as nothing."""
        self._turn_drop_timer = None
        if not self._turn_open or self._left:
            return
        self._turn_open = False
        logger.info("Live candidate turn dropped by LiveKit")
        self._spawn(SpeakingChanged("candidate", False))
        self._spawn(CandidateTurnFinished("", seconds_after_interviewer=None))

    def _cancel_turn_drop_timer(self) -> None:
        if self._turn_drop_timer is not None:
            self._turn_drop_timer.cancel()
            self._turn_drop_timer = None

    def _clear_unheard_audio(self) -> None:
        """Clear the realtime model's input buffer when the interviewer stops and the candidate is
        not mid-turn. With client-side turns LiveKit commits everything pushed since the last turn,
        so without this the next turn would carry all the quiet (and any echo of the interviewer)
        from while the interviewer spoke: transcribed and billed as the candidate's audio, and read
        again on every reply."""
        try:
            self._session.current_agent.realtime_llm_session.clear_audio()
        except Exception as error:  # noqa: BLE001 - the next turn just carries the extra audio
            logger.warning("Live input audio not cleared: %s", type(error).__name__)

    def on_participant_connected(self, participant: rtc.RemoteParticipant) -> None:
        """Room callback: the candidate (any participant that is not an agent) joined or rejoined."""
        if participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
            self.use_silence_choice(participant)
            self._spawn(CandidateJoined(self._clock()))

    def use_silence_choice(self, participant) -> None:
        """Apply the candidate's "Silence length" setting from their participant attribute (when they
        join, and whenever they change it). Values outside the three choices are ignored."""
        if participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
            return
        silence_ms = SILENCE_CHOICES_MS.get(participant.attributes.get(SILENCE_ATTRIBUTE, ""))
        if silence_ms is None or silence_ms == self._silence_ms:
            return
        try:  # LiveKit applies it to the running session's turn taking (`AgentSession.update_options`)
            self._session.update_options(endpointing_opts=endpointing(silence_ms))
            self._silence_ms = silence_ms
        except Exception as error:  # noqa: BLE001 - the interview goes on with the earlier setting
            logger.warning("Live silence setting not applied: %s", type(error).__name__)

    def hear_the_candidate(self) -> None:
        """Pass the candidate's microphone to the model, from the first room state past `asking`
        (the first question has been asked, or a resumed interview is past it) until the closing.

        Until then the model hears nothing: a "hello" as the room opened once got a made-up
        interview question, then the real opening on top of it. Audio before this point is
        dropped, so the candidate can't talk over the opening either."""
        self._session.input.set_audio_enabled(True)
        self._hearing = True

    def stop_hearing_the_candidate(self) -> None:
        """From the closing on, the model hears nothing: the goodbye is the last thing said, and a
        "thanks, bye" from the candidate doesn't get (and cost) another reply."""
        if self._hearing:
            self._session.input.set_audio_enabled(False)
            self._hearing = False

    def on_participant_attributes_changed(self, _changed: dict[str, str], participant) -> None:
        """Room callback: a participant's attributes changed; the candidate may have a new silence setting."""
        self.use_silence_choice(participant)

    def on_participant_disconnected(self, participant: rtc.RemoteParticipant) -> None:
        """Room callback: the candidate left; the controller waits for them to come back. A turn
        they were in the middle of is over (the controller forgets it too)."""
        if participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
            self._cancel_turn_drop_timer()
            self._turn_open = False
            self._spawn(CandidateLeft(self._clock()))

    def on_session_close(self, event: CloseEvent) -> None:
        """LiveKit callback: the AgentSession closed. Our own leaving closes it too (job shutdown).

        Only an unrecoverable model error (`CloseReason.ERROR`, closed in `AgentSession._on_error`
        while the room stays) finishes the interview, as `failed`. Any other close we did not cause,
        such as LiveKit shutting the job down when the agent's room connection drops or the room
        closes, leaves without finishing: the clock and heartbeats stop, reports already on their way
        are still delivered (a bounded wait), and the connection stays open so the candidate can
        rejoin or a fresh agent can take over. Rails' recovery ends it if nobody comes back."""
        if self._left:
            return
        logger.warning("Live AgentSession closed: %s %s", event.reason.value,
                       type(event.error).__name__ if event.error else "")
        if event.reason == CloseReason.ERROR:
            self._spawn(SessionClosed())
            return
        self._left = True
        task = asyncio.create_task(self._leave_after_deliveries())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def on_conversation_item_added(self, event: ConversationItemAddedEvent) -> None:
        """LiveKit callback: final interviewer and candidate messages become controller events."""
        item = event.item
        if isinstance(item, llm.ChatMessage) and item.role == "assistant":
            if self._cut_off_by_a_choice(item):
                return
            if self._entry_of_item(item) is not None:
                return  # one of ours: reported whole once its speech ends (`_speech_ended`)
            interrupted = bool(getattr(item, "interrupted", False))
            logger.info("Live interviewer turn not requested %s: %d words", "interrupted" if interrupted else "finished",
                        spoken_word_count(item.text_content or ""))
            self._spawn(InterviewerTurnFinished(item.text_content or "", interrupted=interrupted, item_id=item.id))
        elif isinstance(item, llm.ChatMessage) and item.role == "user":
            if self._is_button_note(item):
                return  # our note of a room button press, not something the candidate said
            task = asyncio.create_task(self._candidate_turn_heard(item.text_content or "", item.id,
                                                                  self._oldest_turn_started_after()))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def _is_button_note(self, item: llm.ChatMessage) -> bool:
        """Whether this user message is the note of a room button press we added (`GenerateReply.button_note`).

        LiveKit adds it to the conversation and announces it like a transcript, but only inside the
        reply's own speech (`AgentActivity._realtime_reply_task`, once the speech may start), so it
        is matched to a reply that is still running, and each note is matched once. Room text
        input is off (`text_input=False`), so the candidate can't type one either."""
        for entry in self._button_notes:
            speech, note = entry
            if item.text_content == note and not speech.done():
                self._button_notes.remove(entry)
                return True
        return False

    def _oldest_turn_started_after(self) -> float | None:
        """How long after the interviewer stopped the oldest ended, untranscribed turn began.
        Transcripts arrive in turn order, so a transcript belongs to the oldest turn not yet heard;
        timings older than `TURN_TIMING_SECONDS` belong to turns whose transcription failed."""
        while len(self._ended_turns) > 1 and self._clock() - self._ended_turns[0][1] > TURN_TIMING_SECONDS:
            self._ended_turns.popleft()
        return self._ended_turns.popleft()[0] if self._ended_turns else None

    async def _candidate_turn_heard(self, text: str, item_id: str, started_after: float | None = None) -> None:
        """Hand the controller a final transcript. A turn that is not speech (no words, or a very
        short phrase that began right after the interviewer stopped, its echo or room noise;
        `is_candidate_speech`) is deleted from the model's conversation, just as the controller
        ignores it. `started_after` is how long after the interviewer stopped the turn began."""
        logger.info("Live candidate turn: %d words", spoken_word_count(text))
        await self.handle(CandidateTurnFinished(text, seconds_after_interviewer=started_after))
        if self._hearing and not is_candidate_speech(text, started_after):
            if words := spoken_word_count(text):  # never the words themselves: only enough to tune the rule
                logger.info("Live candidate turn taken for echo: %d words, %.2fs after the interviewer",
                            words, started_after)
            self._forget_empty_turn(item_id)

    def _entry_of_item(self, item: llm.ChatMessage):
        """(speech, purpose, request id) of the reply that spoke this message, or None if none of ours."""
        for entry in self._speeches:
            if any(recorded is item for recorded in entry[0].chat_items):
                return entry
        return None

    def _speech_entry(self, speech):
        for entry in self._speeches:
            if entry[0] is speech:
                return entry
        return None

    def on_realtime_reconnected(self, _event=None) -> None:
        """The realtime connection dropped and came back. LiveKit failed every reply still waiting
        to be created and discarded the one being generated (livekit-agents `llm/_realtime/openai.py`,
        `_reconnect`), and it does not send them again. Each of our unfinished replies is lost to the
        system, not cut off by the candidate: its words are dropped and the controller is told once
        it ends (`RequestDiscarded`), so it asks for that turn again without thanking anyone."""
        for speech, purpose, request_id in self._speeches:
            if not speech.done() and id(speech) not in self._lost:
                self._lost.add(id(speech))
                logger.warning("Live turn r%d discarded by a realtime reconnect: %s", request_id, purpose)

    def _speech_ended(self, speech, request_id: int, purpose) -> None:
        """A reply of ours ended: report what it said, once, as one turn.

        The realtime model sometimes speaks one reply as two messages (a short remark, then the
        question). Each is added to the conversation as it ends, so judging them one by one took
        the remark for the whole prompt ("it asked no question") and asked the question twice.
        The speech's messages are joined and reported together instead, named by the first one (so
        forgetting earlier turns keeps both). A reply the candidate cut off before it said a word
        (it waits for them to be quiet, then they spoke again) is cut off by them, not lost. One the
        system lost (a reconnect, or no message at all) is reported as lost."""
        if any(speech is cut for cut in self._cut_off_speeches):
            return  # a room choice or a newer request cut it off
        lost = id(speech) in self._lost
        messages = [item for item in speech.chat_items if isinstance(item, llm.ChatMessage) and item.role == "assistant"]
        if not lost and (messages or speech.interrupted):
            text = " ".join(part for part in ((message.text_content or "").strip() for message in messages) if part)
            interrupted = speech.interrupted or any(getattr(message, "interrupted", False) for message in messages)
            logger.info("Live turn r%s %s: %s, %d words", request_id, "interrupted" if interrupted else "finished",
                        purpose, spoken_word_count(text))
            self._spawn(InterviewerTurnFinished(text, purpose=purpose, interrupted=interrupted,
                                                item_id=messages[0].id if messages else None, request_id=request_id))
            return
        self._lost.discard(id(speech))
        if not lost:
            logger.warning("Live turn r%d ended with nothing said: %s", request_id, purpose)
        self._spawn(RequestDiscarded(request_id))

    def _cut_off_by_a_choice(self, item: llm.ChatMessage) -> bool:
        """Whether this interviewer message belongs to a speech a room choice interrupted.

        LiveKit adds an interrupted speech's message (the words heard before the cut) only once
        its playout task has finished, after the choice already moved the interview on, so it
        would arrive as the turn the choice asked for (the feedback, the goodbye, the next
        question). Those words were never that turn and nothing of them is saved
        (livekit-agents `voice/agent_activity.py`, `_realtime_generation_task_impl`)."""
        return any(any(recorded is item for recorded in speech.chat_items) for speech in self._cut_off_speeches)

    async def handle(self, event: LiveEvent) -> None:
        """Carry out the event's actions."""
        async with self._lock:
            await self._dispatch(event)

    async def tick_forever(self, seconds: float = 1.0) -> None:
        """Send the controller the clock about once a second until the interview finishes."""
        while not self._left:
            await asyncio.sleep(seconds)
            await self._keep_going("tick", Tick(self._clock()))

    async def heartbeat(self) -> None:
        """Ask the controller for a heartbeat now (the loop below does this about every 30 seconds)."""
        await self.handle(HeartbeatDue())

    async def heartbeat_forever(self, seconds: float = 30.0) -> None:
        while not self._left:
            await asyncio.sleep(seconds)
            await self._keep_going("heartbeat", HeartbeatDue())

    async def _keep_going(self, loop: str, event: LiveEvent) -> None:
        """One failed action must not stop the clock or the heartbeats (logged by type, never content)."""
        try:
            await self.handle(event)
        except Exception as error:  # noqa: BLE001 - the loop carries on with the next tick or heartbeat
            logger.warning("Live %s action failed: %s", loop, type(error).__name__)

    def _interrupt(self) -> None:
        """Stop the interviewer talking at once (a room choice, End, or Rails ending it), even the
        closing, which the candidate can't cut off; a session LiveKit already closed has nothing to
        stop. A turn LiveKit had paused is stopped too, and LiveKit resumes the audio output for the
        next turn once it has ended (`AgentActivity._scheduling_task`)."""
        try:
            self._session.interrupt(force=True)
        except RuntimeError as error:
            logger.warning("Live interrupt skipped: %s", type(error).__name__)

    def _generate_reply(self, action: GenerateReply):
        """Have the model speak one turn; returns its SpeechHandle, or None once the session is closed.

        LiveKit's realtime plugin sends `instructions` as the response's instructions after the
        session instructions (OpenAI would otherwise replace them for this response), so the
        interviewer's framing still holds. The model has no tools and may call none
        (`tool_choice="none"`). A `button_note` joins the conversation as the candidate's message
        just before the reply (LiveKit's `user_input`). If the speech is cut off before it starts,
        LiveKit adds neither the note nor the reply. The handle is remembered with its purpose, so
        the turn it speaks reaches the controller tagged (`_entry_of_item`); a closing's end is
        reported as `ClosingSpoken`.

        Every turn but the closing can be interrupted by the candidate: LiveKit pauses it for their
        sound and resumes it after a false alarm, and a real cut-in stops it, so its words reach the
        controller as an interrupted turn. An interruptible reply also waits to start until the
        candidate is quiet. The closing is the goodbye after the interview has ended: nothing the
        candidate says then is heard (`stop_hearing_the_candidate`), so it always plays out."""
        # One requested turn at a time: any earlier one still unfinished is cut off first, and its
        # words are dropped (the controller ignores it too, by its request id).
        self._speeches = [entry for entry in self._speeches if not entry[0].done()]
        for speech, purpose, request_id in self._speeches:
            logger.info("Live turn r%d superseded by r%d: %s", request_id, action.request_id, purpose)
            self._cut_off_speeches.append(speech)
            try:
                speech.interrupt(force=True)
            except RuntimeError as error:
                logger.warning("Live cut-off skipped: %s", type(error).__name__)
        self._speeches = []
        options = {"instructions": action.instructions, "tool_choice": "none",
                   "allow_interruptions": action.purpose != "closing"}
        if action.button_note is not None:
            options["user_input"] = action.button_note
        try:
            speech = self._session.generate_reply(**options)
        except RuntimeError as error:
            logger.warning("Live reply skipped: %s", type(error).__name__)
            if action.purpose == "closing":  # nothing can be said, so the closing is over
                self._spawn(ClosingSpoken())
            return None
        self._speeches.append((speech, action.purpose, action.request_id))
        speech.add_done_callback(lambda done: self._speech_ended(done, action.request_id, action.purpose))
        self._button_notes = [(handle, note) for handle, note in self._button_notes if not handle.done()]
        if action.button_note is not None:  # LiveKit adds the note later, inside the speech's own task
            self._button_notes.append((speech, action.button_note))
        if action.purpose == "closing":
            speech.add_done_callback(lambda _speech: self._spawn(ClosingSpoken()))
        return speech

    def _start_decision(self, action: DecideTurn) -> None:
        task = asyncio.create_task(self._decide(action))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _decide(self, action: DecideTurn) -> None:
        """Run one turn decision off the controller's lock, within its time limit, and hand the
        answer back. A failure or timeout hands back no decision: the controller takes its safe
        fallback step. Logs how long it took and the intent, never any words."""
        began = time.monotonic()
        decision = None
        try:
            with trace.use_span(self._trace_span, end_on_exit=False):
                result = await asyncio.wait_for(self._decide_turn(action.context_text), self._decide_timeout_seconds)
            decision = result.output
            self._decider_usage.add(result.usage)
        except Exception as error:  # noqa: BLE001 - any decider failure takes the fallback step
            self._decider_usage.add_failed()
            logger.warning("Live turn decision failed: %s", type(error).__name__)
        logger.info("Live turn decided in %.2fs: %s", time.monotonic() - began,
                    decision.intent if decision else "fallback")
        if not self._left:
            await self.handle(TurnDecided(action.decision_id, decision))

    async def choose(self, data: rtc.RpcInvocationData) -> str:
        """The room's `interview.choose` RPC: a menu button, "How was that?" or End interview.

        A button echoes the room state counter (`cd.state_seq`) the room showed for it. One from an
        older room state (the interview moved on by voice while the click was on its way) answers "ignored"
        and changes nothing: the interviewer keeps talking. Otherwise the choice cuts off the
        interviewer: whatever that speech had said is never taken as a turn."""
        try:
            choice = json.loads(data.payload)
            option = choice.get("option")
        except (ValueError, AttributeError):
            option = choice = None
        if not isinstance(option, str) or option not in MENU_OPTIONS | {"end"}:
            raise rtc.RpcError(2001, "Unknown interview option")
        if option in MENU_OPTIONS:
            state_seq = choice.get("state_seq")
            if not isinstance(state_seq, int) or isinstance(state_seq, bool):
                raise rtc.RpcError(2001, "Unknown interview option")
            async with self._lock:  # decided before anything is cut off
                actions = self._controller.handle(MenuChoice(option, state_seq))
                if any(isinstance(action, ChoiceIgnored) for action in actions):
                    return "ignored"
                self._cut_off_the_interviewer()
                await self._carry_out_all(actions)
            return "accepted"
        self._cut_off_the_interviewer()
        await self.handle(EndRequested())
        await self.delivered()  # the finish answers this choice
        if not self.finished and not self._reporter.ended:
            raise rtc.RpcError(2002, "The interview could not be finished")
        return "ended"

    def _cut_off_the_interviewer(self) -> None:
        """Stop the interviewer for a room choice. `session.interrupt()` stops the speech playing and
        any reply still waiting to play (`AgentActivity.interrupt`); both are remembered so nothing
        they still produce counts."""
        self._cut_off_speeches = [handle for handle in self._cut_off_speeches if not handle.done()]
        speeches = [self._session.current_speech, *(entry[0] for entry in self._speeches)]
        self._cut_off_speeches += [speech for speech in speeches if speech is not None and not speech.done()]
        self._interrupt()

    async def _dispatch(self, event: LiveEvent, *, held_reports: list | None = None) -> None:
        """Carry out the controller's actions for `event`. With `held_reports`, interview reports are
        collected there for the reporter to send next instead of being sent now."""
        await self._carry_out_all(self._controller.handle(event), held_reports=held_reports)

    async def _carry_out_all(self, actions: list[LiveAction], *, held_reports: list | None = None) -> None:
        for action in actions:
            if held_reports is not None and isinstance(action, InterviewReport):
                held_reports.append(action)
            elif not self._reporter.ended or (isinstance(action, EndSession) and not self._left):
                await self._carry_out(action)

    async def _rails_event(self, event: LiveEvent) -> list:
        """What a Rails answer means for the controller (a prompt's receipt, a refused prompt, answer,
        advance or retry, or the connection ended); returns the reports it raises, which the reporter sends next. Called by
        the delivery task, never while the lock is held."""
        if isinstance(event, ConnectionEnded | ProgressNotSaved):
            self._interrupt()  # the interviewer stops talking; the controller leaves
        held: list = []
        async with self._lock:
            await self._dispatch(event, held_reports=held)
        return held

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
                await self.handle(HeartbeatReplied(reply.action, reply.reason))
        elif isinstance(action, ReportFinish):
            if not self._reporter.ended:  # Rails already ended it while this waited: nothing to finish
                self.finished = await self._reporter.finish(action)
        else:
            await self._reporter.send(action)

    async def delivered(self) -> None:
        """Wait (a bounded time) until everything queued for Rails so far has been delivered or given up."""
        try:
            await asyncio.wait_for(self._deliveries.join(), self._delivery_wait_seconds)
        except TimeoutError:
            logger.warning("Live reports were still on their way to Rails when the wait ended")

    def stop_delivering(self) -> None:
        """Job shutdown: stop the delivery task."""
        if self._delivery_task is not None:
            self._delivery_task.cancel()

    async def _leave_after_deliveries(self) -> None:
        await self.delivered()
        await self._room_state_published()
        self._leave()

    def _publish_room_state(self, attributes: dict[str, str]) -> None:
        """Show `attributes` in the room; never waits. LiveKit's `set_attributes` waits for its reply
        with no timeout, so a slow LiveKit must not hold the controller's lock (decisions, choices, the
        clock and heartbeats need it). One task publishes, one state at a time, always the newest
        waiting: states in between are skipped, so the room never sees an older state after a newer one."""
        self._room_state_wanted = attributes
        if self._room_state_task is None or self._room_state_task.done():
            self._room_state_task = asyncio.create_task(self._publish_room_states())

    async def _publish_room_states(self) -> None:
        while self._room_state_wanted is not None:
            attributes, self._room_state_wanted = self._room_state_wanted, None
            publish = asyncio.ensure_future(self._room.local_participant.set_attributes(attributes))
            try:
                # Never cancelled: an abandoned request could still land after a newer one.
                done, _pending = await asyncio.wait({publish}, timeout=ROOM_STATE_SLOW_SECONDS)
                if not done:
                    logger.warning("Live room state is slow to publish; still waiting for LiveKit")
                await publish
            except Exception as error:  # noqa: BLE001 - the next state still goes out
                logger.warning("Live room state could not be published: %s", type(error).__name__)

    async def _room_state_published(self) -> None:
        """Wait (a bounded time) for the last room state, such as `ended`, to reach the room."""
        if self._room_state_task is not None and not self._room_state_task.done():
            done, _pending = await asyncio.wait({self._room_state_task}, timeout=self._delivery_wait_seconds)
            if not done:
                logger.warning("Live room state was still on its way when the wait ended")

    async def _carry_out(self, action: LiveAction) -> None:
        if isinstance(action, GenerateReply):
            self._generate_reply(action)
        elif isinstance(action, DecideTurn):
            self._start_decision(action)
        elif isinstance(action, SendHeartbeat | ReportFinish | InterviewReport):
            self._deliver(action)
        elif isinstance(action, PublishRoomState):
            if action.phase in ("closing", "ended"):
                self.stop_hearing_the_candidate()
            elif not self._hearing and action.phase != "asking":
                self.hear_the_candidate()
            self._publish_room_state({
                "cd.question_position": str(action.question_position),
                "cd.question_total": str(action.question_total),
                "cd.phase": action.phase,
                "cd.state_seq": str(action.state_seq),
                "cd.menu_offered": "true" if action.menu_offered else "false",
                "cd.seconds_left": str(action.seconds_left),
                "cd.time_warning": "true" if action.time_warning else "false",
                "cd.answer_heard": "true" if action.answer_heard else "false",
            })
        elif isinstance(action, ForgetEarlierTurns):
            self._forget_turns_before(action.item_id)
        elif isinstance(action, EndSession):
            self._left = True  # the clock and heartbeats stop; the finish goes out before the job ends
            task = asyncio.create_task(self._leave_after_deliveries())
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def _forget_turns_before(self, item_id: str) -> None:
        """Have the model forget everything said before the conversation item `item_id` (a new or
        retried question's opening), once the interviewer is quiet; never waits.

        Without this the realtime model re-reads the whole interview on every reply, so each reply
        costs more than the one before. The model needs only the current question: its opening,
        the answers, follow-ups, hints, feedback and menu that come after it. Rails keeps every
        saved turn and session feedback reads those, not the model's memory.

        Only one deletion runs at a time; a newer opening replaces one still waiting to be done."""
        self._forget_from = item_id
        self._start_forgetting()

    def _forget_empty_turn(self, item_id: str) -> None:
        """Have the model forget a candidate turn that is not speech (no words, or echo), at
        the same quiet moment as `_forget_turns_before`; never waits. Its audio would otherwise be
        read again, and paid for, on every later reply of the question."""
        self._forget_items.add(item_id)
        self._start_forgetting()

    def _start_forgetting(self) -> None:
        if self._forget_task is None or self._forget_task.done():
            self._forget_task = asyncio.create_task(self._forget_when_quiet())

    async def _forget_when_quiet(self) -> None:
        while (self._forget_from is not None or self._forget_items) and not self._left:
            quiet = await self._wait_until_quiet()
            before, self._forget_from = self._forget_from, None
            items, self._forget_items = self._forget_items, set()
            if self._left:
                return
            if not quiet:
                logger.warning("Live interviewer was never quiet; earlier turns stay in its conversation")
                continue
            try:
                await self._delete_items(before=before, items=items)
            except Exception as error:  # noqa: BLE001 - the interview goes on with the longer conversation
                logger.warning("Live earlier questions not forgotten: %s", type(error).__name__)

    def _interviewer_is_quiet(self) -> bool:
        """No reply is being thought of or spoken and no speech we know of is still running. LiveKit
        changes the realtime conversation itself only inside a speech (removing words an
        interruption cut off), so at a quiet moment nothing of LiveKit's is changing it and no
        response we started still needs its earlier items."""
        if self._interviewer_state in ("thinking", "speaking"):
            return False
        return not self._unfinished_speeches()

    def _unfinished_speeches(self) -> list:
        speeches = [self._session.current_speech, *self._cut_off_speeches,
                    *(entry[0] for entry in self._speeches)]
        return [speech for speech in speeches if speech is not None and not speech.done()]

    async def _wait_until_quiet(self) -> bool:
        """Wait (at most `FORGET_WAIT_SECONDS`) until the interviewer is quiet; False if it never was."""
        deadline = asyncio.get_running_loop().time() + FORGET_WAIT_SECONDS
        watched: set[int] = set()
        while not self._interviewer_is_quiet():
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            self._quiet_changed.clear()
            for speech in self._unfinished_speeches():
                if id(speech) not in watched:
                    watched.add(id(speech))
                    speech.add_done_callback(lambda _speech: self._quiet_changed.set())
            try:
                await asyncio.wait_for(self._quiet_changed.wait(), remaining)
            except TimeoutError:
                pass
        return True

    async def _delete_items(self, *, before: str | None, items: set[str]) -> None:
        """Delete every item before `before` (when given) and the `items` from the realtime
        conversation, keeping everything else.

        The new conversation is built from the realtime session's own copy of OpenAI's conversation
        (`RealtimeSession.chat_ctx`) minus the dropped items, and handed to `Agent.update_chat_ctx`,
        LiveKit's way to change a running agent's conversation. Because every item it keeps is the
        server's own, LiveKit's sync (`compute_chat_ctx_diff`) sends only `conversation.item.delete`
        events for the dropped items: nothing is re-created or changed, and nothing else after the
        opening, such as the candidate's answer still being heard, is touched.
        No await comes between reading that copy and LiveKit working out the deletions, so an item
        the server adds meanwhile is never mistaken for one to delete. The agent's own copy of the
        conversation is replaced too, so a later LiveKit sync from it can't bring the old items back.
        An item OpenAI refuses to delete is logged by LiveKit and the interview goes on."""
        agent = self._session.current_agent
        conversation = agent.realtime_llm_session.chat_ctx
        position = 0
        if before is not None:
            position = conversation.index_by_id(before)
            if position is None:
                logger.warning("Live opening not found in the realtime conversation; earlier turns kept")
                position = 0
        kept = [item for item in conversation.items[position:] if item.id not in items]
        if len(kept) == len(conversation.items):
            return  # nothing to forget
        await agent.update_chat_ctx(llm.ChatContext(kept), exclude_invalid_function_calls=False)
        logger.info("Live interviewer forgot %d earlier conversation items and %d wordless turns", position,
                    len(conversation.items) - position - len(kept))


def _turn_decider(contact):
    """The production turn decision: the decider agent on the process's shared model (its
    connection stays open between decisions), masking this candidate's contact details."""
    async def decide(context_text: str):
        with contact_scope(contact):
            return await decide_live_turn(context_text, model=live_turn_decider_model(DECIDER_MODEL),
                                          thinking=DECIDER_THINKING, timeout_seconds=DECIDE_TIMEOUT_SECONDS)
    return decide


async def _warm_turn_decider() -> None:
    """Open the decider's connection while the interview starts; never blocks or fails it."""
    began = time.monotonic()
    try:
        await asyncio.wait_for(warm_live_turn_decider(DECIDER_MODEL), 10)
        logger.info("Live turn decider connection warmed in %.2fs", time.monotonic() - began)
    except Exception as error:  # noqa: BLE001 - the first decision just opens the connection itself
        logger.warning("Live turn decider warm-up failed: %s", type(error).__name__)


async def _finish_failed_start(rails, connection_id: str) -> None:
    """Tell Rails a claimed connection could not start, so it finishes the interview now.

    It goes through the reporter, so it gets the same server-error retries as every finish: a 5xx
    is sent again twice after a short wait (Rails' 503 means "rolled back, send it again"). If it
    still fails, Rails' recovery finishes the connection once its heartbeat is overdue."""
    async def nothing_to_tell(_event) -> list:
        return []

    reporter = LiveReporter(rails, connection_id, usage_totals=LiveUsageTotals, on_event=nothing_to_tell,
                            server_error_delays=SERVER_ERROR_DELAYS)
    if not await reporter.finish(ReportFinish("failed")) and not reporter.ended:
        logger.warning("Live interview failed start was not recorded")


class LiveInterviewerAgent(Agent):
    """The realtime interviewer. It has no tools: the controller decides every step and asks for
    each turn it speaks (`GenerateReply`)."""

    def __init__(self, *, instructions: str, on_turn_ended=None):
        super().__init__(instructions=instructions)
        self._on_turn_ended = on_turn_ended

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        """LiveKit ended a candidate turn and committed its audio; it would now ask the model for a
        reply. `StopResponse` is LiveKit's supported way to skip that reply (livekit-agents
        `voice/agent_activity.py`, `_user_turn_completed_impl`): the controller asks for every reply
        itself, once the turn decider has judged the turn. The turn's transcript still arrives from
        the realtime model's input transcription, as a conversation item."""
        if self._on_turn_ended is not None:
            self._on_turn_ended()
        raise StopResponse()


async def run_live_interview(ctx, *, rails, read_inputs, make_session, decide_turn=None, clock=time.monotonic,
                             tick_seconds: float = 1.0, heartbeat_seconds: float = 30.0, tracer=None) -> None:
    """Run one dispatched live interview job.

    `rails` is a RailsLiveInterviewClient, `read_inputs(interview_id=, user_id=, connection_id=)`
    loads LiveInterviewInputs, and `make_session(persona)` builds the AgentSession.
    `decide_turn(context_text)` runs one turn decision (the turn decider agent on `DECIDER_MODEL`,
    with this candidate's contact details masked, by default). `clock`, `tick_seconds` and
    `heartbeat_seconds` drive the controller's clock and heartbeats (tests pass a fake clock).
    `tracer` makes the job's root span (the global tracer by default).

    The agent joins the room only after the claim and the input read succeed, so the browser never
    sees an interviewer that cannot start. A refused claim ends the job without joining. Anything
    that fails after a successful claim finishes the connection as `failed` before the job ends,
    so Rails closes the interview instead of leaving the candidate in a silent room.
    """
    tracer = tracer or trace.get_tracer("live_interviews")
    span = claim = None
    # How long each start-up step took, logged with the time to the interviewer's first words, so a
    # slow start shows where its seconds went. Real time, not `clock`, which tests fake.
    began, start_seconds = time.monotonic(), {}

    def step(name: str) -> None:
        start_seconds[name] = round(time.monotonic() - began - sum(start_seconds.values()), 2)

    try:
        dispatch = LiveDispatch.model_validate_json(ctx.job.metadata)
        with record_prompt_version(LIVE_INTERVIEWER_PROMPT_VERSION):  # framing and turn texts are one prompt
            span = tracer.start_span("live_interview.session", attributes={
                "interview_id": dispatch.interview_session_id, "live_connection_id": dispatch.live_connection_id})
        # LiveKit's session spans and our tasks join this trace.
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
            if len(questions) < claim.question_total:  # the controller hands these out one at a time
                raise ValueError("Live interview is missing prepared questions")
            step("inputs")
            await ctx.connect()
            step("join_room")
            session = make_session(inputs.setup.interviewer)
            warm = decide_turn is None
            if warm:
                decide_turn = _turn_decider(inputs.contact)
            runner = LiveInterviewRunner(session=session, rails=rails, connection_id=claim.live_connection_id,
                                         room=ctx.room, leave=lambda: ctx.shutdown(reason="live interview finished"),
                                         decide_turn=decide_turn, clock=clock)
            if warm:  # in the background, while the room and the session start
                warming = asyncio.create_task(_warm_turn_decider())
                runner._tasks.add(warming)
                warming.add_done_callback(runner._tasks.discard)
            session.on("conversation_item_added", runner.on_conversation_item_added)
            session.on("agent_state_changed", runner.on_agent_state_changed)
            session.on("user_state_changed", runner.on_user_state_changed)
            session.on("close", runner.on_session_close)
            ctx.room.local_participant.register_rpc_method("interview.choose", runner.choose)
            ctx.room.on("participant_connected", runner.on_participant_connected)
            ctx.room.on("participant_disconnected", runner.on_participant_disconnected)
            ctx.room.on("participant_attributes_changed", runner.on_participant_attributes_changed)
            # Voice only: room text input (LiveKit's `lk.chat` topic, on by default) would reach the
            # model as the candidate's words without passing through a spoken turn.
            room_options = room_io.RoomOptions(close_on_disconnect=False, text_input=False)
            await session.start(LiveInterviewerAgent(instructions=instructions,
                                                     on_turn_ended=runner.on_candidate_turn_ended),
                                room=ctx.room, record=False, room_options=room_options)
            try:  # a dropped realtime connection loses replies; the runner asks for them again
                session.current_agent.realtime_llm_session.on("session_reconnected", runner.on_realtime_reconnected)
            except Exception as error:  # noqa: BLE001 - lost replies still end with nothing said, or the watchdog acts
                logger.warning("Live reconnect events unavailable: %s", type(error).__name__)
            step("start_session")

            def first_words() -> None:
                timings = {**start_seconds, "first_words": round(time.monotonic() - began, 2)}
                span.set_attributes({f"start_seconds.{name}": value for name, value in timings.items()})
                logger.info("Live interviewer first spoke %.1fs after the job started (%s)", timings["first_words"],
                            ", ".join(f"{name} {value}s" for name, value in start_seconds.items()))
            runner.on_first_words = first_words
            for participant in ctx.room.remote_participants.values():
                runner.use_silence_choice(participant)  # a candidate already here published it before we joined
            if not any(participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                       for participant in ctx.room.remote_participants.values()):
                await runner.handle(CandidateLeft(clock()))  # a fresh agent in an emptied room waits for the candidate
            await runner.handle(Started(question_position=claim.current_question_position,
                                        question_total=claim.question_total, answer_cap=claim.answer_cap,
                                        session_seconds_left=claim.session_seconds_left,
                                        retry_count=claim.current_question_retry_count,
                                        heartbeat_sequence=claim.heartbeat_sequence,
                                        current_prompt_message_id=claim.current_prompt_message_id,
                                        current_prompt_kind=claim.current_prompt_kind,
                                        current_prompt_answered=claim.current_prompt_answered,
                                        answer_count=claim.current_question_answer_count,
                                        feedback_given=claim.current_question_feedback_given,
                                        questions=questions))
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
