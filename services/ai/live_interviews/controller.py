"""Decide what the live interviewer does next, one event at a time.

The controller is plain Python: it never imports LiveKit, OpenAI or HTTP code. The LiveKit
adapter (live_interviews.agent) feeds it events (someone started or finished speaking, a turn
decision came back, a room button, a Rails receipt, the clock) and carries out the actions it
returns (decide a candidate turn, speak, report to Rails, update the room, leave). Rails owns every
saved record and refuses anything stale; the controller only keeps the conversation's place.
Question positions are zero-based like Rails'.

The controller leads the interview. The realtime model has no tools and speaks only the turns the
controller asks for (`GenerateReply`), each with a known purpose: a prompt, feedback, the closing,
or chatter (an answer to the candidate's question, a hint, a nudge). What is saved follows that
purpose alone. After each candidate turn the controller asks a small text model what the candidate
meant (`DecideTurn`, answered by `TurnDecided`), then picks the next step in code from that intent
and the interview's state (answer cap, retries left, last question). The candidate can ask the
interviewer something at any point; that never uses up a follow-up, an answer or a retry.

A watchdog driven by the clock makes sure a quiet room always moves on: a late decision, a
requested turn that never starts, a transcript that never comes and a candidate who has gone quiet
mid-answer each have a deadline and a safe next step (`_watchdog`). The words of every turn
instruction live in prompts/live_interviewer_turns.py.

The behaviour it implements (answers, coaching menu, clock and live budget, dropped connections,
takeovers) is described in docs/architecture/interview-sessions.md, "Live conversation mode".
"""

import logging
import math
import re
from dataclasses import dataclass, field, replace
from typing import Literal

from prompts.live_interviewer_turns import (
    ANSWER_QUESTION,
    ANSWER_QUESTION_AT_MENU,
    ANSWER_QUESTION_FIRST,
    BUTTON_PRESSED,
    CHECK_IN,
    CHOOSING,
    CLOSING,
    FEEDBACK_AT_END,
    FEEDBACK_CONTINUE_AT_END,
    FEEDBACK_CONTINUE_SO_FAR,
    FEEDBACK_REPEAT,
    FEEDBACK_SO_FAR,
    HINT,
    IDLE_GOODBYE,
    MENU_AGAIN,
    NO_FEEDBACK_AFTER_RECONNECT,
    NO_RETRIES_ANSWERING,
    NO_RETRIES_AT_MENU,
    NOTHING_TO_COACH,
    NUDGE,
    REPEAT_FOLLOW_UP,
    RESUME_AT_MENU,
    RETRY,
    TIME_WARNING,
    WELCOME_BACK_TO,
    WRAP_UP,
    ask_again_instructions,
    ask_follow_up_instructions,
    ask_question_instructions,
    next_question_instructions,
    opening_instructions,
    repeat_question_instructions,
    resume_instructions,
    with_choices,
)
from prompts.live_turn_decider import turn_decider_input
from schemas.live_turn_decision import LiveTurnDecision, LiveTurnIntent
from text_limits import MAX_PROSE_TEXT

logger = logging.getLogger(__name__)

Phase = Literal["asking", "answering", "feedback", "menu", "closing", "ended"]
# Why the controller asked the interviewer to speak. Only a prompt turn is saved as a prompt and
# only a feedback turn as feedback; chatter (answers to the candidate's questions, hints, repeats,
# nudges, warnings, the menu asked again) is never saved.
Purpose = Literal["prompt_opening", "prompt_follow_up", "feedback", "closing", "chatter"]

ASKS_AGAIN = 2  # times a cut-off or unspoken question, follow-up or feedback is given again


# A candidate turn this short that began this soon after the interviewer stopped talking is taken
# for echo or room noise, not speech (`is_candidate_speech`). The gap is measured by the adapter from
# LiveKit's interviewer state leaving "speaking" to its candidate state becoming "speaking", which
# follows the worker's voice activity detector, about a tenth of a second after the sound. The
# model's input audio is cleared when the interviewer stops, so only echo that reaches the
# microphone just after (the browser plays slightly behind) can still make such a turn. A longer
# window (1.5s) also dropped a candidate's quick "Move on." at the menu.
ECHO_MAX_WORDS = 3
ECHO_WINDOW_SECONDS = 0.6

# A turn that asks for a hint, a repeat, feedback, a skip or a menu choice is left out of the answer
# when it is this short: it is the request, not part of the answer. A longer turn is kept whole.
REQUEST_MAX_WORDS = 12
REQUESTS: frozenset[str] = frozenset({"asks_interviewer", "wants_hint", "wants_repeat", "wants_feedback", "wants_skip",
                                      "choose_retry", "choose_next"})


def spoken_word_count(text: str) -> int:
    """How many words a transcript holds: whitespace-separated pieces with a letter or digit."""
    return sum(1 for piece in text.split() if any(character.isalnum() for character in piece))


def is_candidate_speech(text: str, seconds_after_interviewer: float | None = None) -> bool:
    """Whether a candidate turn's final transcript is something they said, rather than noise.

    Empty, whitespace-only and punctuation-only text (noise the transcription heard as nothing, or
    a lone ".") is not. Neither is a very short turn (at most `ECHO_MAX_WORDS` words) that began
    within `ECHO_WINDOW_SECONDS` of the interviewer finishing speaking: the transcription makes up
    short phrases ("Thank you.", "Bye.") from the interviewer's own echo or room noise heard right
    after it stops, and those must not get a reply or count as an answer.

    `seconds_after_interviewer` is how long after the interviewer stopped speaking the turn began.
    None means it is not known (the interviewer has not spoken yet, or was still speaking when the
    turn began, as when the candidate cuts in), and then only the words count. A short answer that
    starts later ("Yes", "I'm not sure") and a long one that starts at once both count."""
    words = spoken_word_count(text)
    if not words:
        return False
    started_right_after = seconds_after_interviewer is not None and 0 <= seconds_after_interviewer < ECHO_WINDOW_SECONDS
    return not (started_right_after and words <= ECHO_MAX_WORDS)


SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def asks_the_interviewer(text: str) -> bool:
    """Whether a candidate turn only asks something: every sentence in its transcript ends with "?".

    Such a turn ("Can you tell me more about the role?") is left out of the saved answer. A turn
    with any statement in it is kept whole, whether it asks first and then answers ("Do you mean at
    work? At FinSync I...") or answers and then asks ("I would cache the reads. Can you give an
    example?")."""
    sentences = SENTENCE_END.split(text.strip())
    return spoken_word_count(text) > 0 and all(sentence.endswith("?") for sentence in sentences)


# How an interviewer asks something without a question mark: "Tell me about...", "Walk me through...".
ASKING_PHRASE = re.compile(r"\b(tell me|walk me through|talk me through|take me through|describe|explain|give me|"
                           r"share an example|share a time|imagine|suppose|picture|i'd love to hear|i'd like to hear|i'm curious)\b", re.IGNORECASE)
WORD = re.compile(r"[a-z0-9']+")
# Words a turn that puts the question off can share with any question ("I'll bring up a new question").
GENERIC_WORDS = frozenset({"question", "questions", "next", "ready", "answer", "about", "your", "you're", "that",
                           "this", "with", "what", "have", "would", "when", "tell", "from", "will"})


def asks_something(text: str, expected: str = "") -> bool:
    """Whether an interviewer turn spoken as a prompt actually asks the candidate something.

    It does if it has a question mark, an asking phrase ("Tell me about...", "Walk me through...")
    or most of the longer, non-generic words of `expected` (the prepared question or the chosen
    follow-up). "Okay, we can move on from that. Whenever you're ready, I'll bring up a new
    question." asks nothing: the model put the question off, and the interview stalled when that
    turn was saved as the prompt."""
    if "?" in text or ASKING_PHRASE.search(text):
        return True
    wanted = {word for word in WORD.findall(re.sub(r"</?\w+>", " ", expected).lower())
              if len(word) > 3 and word not in GENERIC_WORDS}
    said = set(WORD.findall(text.lower()))
    return bool(wanted) and len(wanted & said) * 2 > len(wanted)


def request_only(text: str, intent: str | None) -> bool:
    """Whether a candidate turn is only a question or request, so not part of the answer.

    `intent` is the decider's intent when this is the turn it judged, or None for an earlier turn
    in the same decision. A turn of questions only is left out when it was judged a request (or is
    an earlier turn); a short turn judged a request ("Can I get a hint", "Move on please") is left
    out too. Anything else, including a turn that mixes a question with an answer, is kept whole."""
    if asks_the_interviewer(text) and (intent is None or intent in REQUESTS):
        return True
    return intent in REQUESTS and intent != "asks_interviewer" and spoken_word_count(text) <= REQUEST_MAX_WORDS


@dataclass(frozen=True)
class Started:
    """The agent claimed its connection; Rails says which question is current, how many exist
    and how many answers (the opening's plus follow-ups') each question may have.

    A fresh agent that takes over a running connection (the first one crashed, or the room was
    re-created) also gets where the current question stands, so it carries on from there."""

    question_position: int
    question_total: int
    answer_cap: int
    session_seconds_left: int  # counted seconds left on the session's clock (Rails keeps the total)
    retry_count: int = 0  # retries the current question already used (Rails keeps the count)
    heartbeat_sequence: int = 0  # the last heartbeat Rails applied for this connection
    current_prompt_message_id: str | None = None  # the current question's latest saved prompt
    current_prompt_kind: Literal["opening", "follow_up"] | None = None
    current_prompt_answered: bool = False
    answer_count: int = 0  # answers the current question already has
    feedback_given: bool = False  # Rails has spoken feedback for the current question
    # Each prepared question as an escaped data section. The interviewer's session instructions
    # hold none, so it learns a question only when the controller asks for it.
    questions: tuple[str, ...] = ()


@dataclass(frozen=True)
class InterviewerTurnStarted:
    """The interviewer started speaking a turn (LiveKit's agent state became "speaking").
    `purpose` and `request_id` are those of the reply that is speaking, or None when the adapter
    can't tell."""

    purpose: Purpose | None = None
    request_id: int | None = None


@dataclass(frozen=True)
class InterviewerTurnFinished:
    """The interviewer finished a spoken turn; `text` is its final transcript.

    `purpose` is the purpose of the `GenerateReply` this turn was spoken for (None when the adapter
    can't tell; such a turn is never saved). `interrupted` marks a turn the candidate cut off, which
    is not saved as the prompt or feedback; it is given again instead. `item_id` is an opaque name
    for this turn in the model's conversation (LiveKit's item id)."""

    text: str
    purpose: Purpose | None = None
    interrupted: bool = False
    item_id: str | None = None  # the turn's conversation item, which `ForgetEarlierTurns` names
    # The `GenerateReply.request_id` it was spoken for. A turn for any request but the newest is
    # ignored completely. None (an older adapter, or the tests' shorthand) counts as the newest.
    request_id: int | None = None


@dataclass(frozen=True)
class RequestDiscarded:
    """The system lost a requested turn: the realtime connection dropped and LiveKit discarded the
    generation, or its speech ended with nothing said. The candidate did not cut it off."""

    request_id: int


@dataclass(frozen=True)
class CandidateTurnFinished:
    """One final transcript of what the candidate said; an answer can arrive in several.

    `seconds_after_interviewer` is how long after the interviewer stopped speaking the turn began,
    or None when not known (`is_candidate_speech`)."""

    text: str
    seconds_after_interviewer: float | None = None


@dataclass(frozen=True)
class TurnDecided:
    """The turn decider's answer to `DecideTurn(decision_id)`; `decision` is None when the decider
    failed or timed out, and the controller then takes a safe fallback step. An answer for a
    decision that is no longer current (the interview moved on, or a newer turn arrived) is ignored."""

    decision_id: int
    decision: LiveTurnDecision | None = None


@dataclass(frozen=True)
class PromptRecorded:
    """Rails saved the prompt reported for `question_position` as message `message_id`: the
    question's opening, or the follow-up named `prompt_key`. The receipt can come late, after a
    lost report was resent, so it names its prompt."""

    question_position: int
    message_id: str
    prompt_key: str | None = None


@dataclass(frozen=True)
class PromptNotSaved:
    """Rails refused the prompt reported for `question_position` (the opening, or the follow-up
    named `prompt_key`) outright, so it was not saved: for example a follow-up asked after Rails
    refused the answer before it (`AnswerNotSaved`), or one for a question that is no longer current."""

    question_position: int
    prompt_key: str | None = None


@dataclass(frozen=True)
class AnswerNotSaved:
    """Rails refused this answer report outright (it was stale), so it was not saved."""

    prompt_message_id: str
    transcript: str


@dataclass(frozen=True)
class ProgressNotSaved:
    """Rails refused (or failed on) moving past or restarting the question at `question_position`.
    Rails answers a repeat of a move it already made with success, so this means Rails stayed where
    it was while the conversation moved on: every later report would be refused as no longer
    current. The interview cannot carry on in step with Rails, so it finishes as `failed`."""

    question_position: int


MenuOption = Literal["retry", "next", "feedback"]


@dataclass(frozen=True)
class MenuChoice:
    """The candidate pressed a room button (LiveKit RPC `interview.choose`).

    `state_seq` is the room state counter (`cd.state_seq`) the room showed when the button was
    pressed. The browser shows a button until the agent's next room update arrives, so a click can
    land after the interview moved on by voice, even back to the same question and phase (a menu
    after Try again, a follow-up's answer); a choice from an older room state is ignored
    (`ChoiceIgnored`)."""

    option: MenuOption
    state_seq: int


@dataclass(frozen=True)
class Tick:
    """The adapter's clock, about once a second; `now` is monotonic seconds."""

    now: float


@dataclass(frozen=True)
class EndRequested:
    """The candidate chose End interview in the room."""


@dataclass(frozen=True)
class HeartbeatDue:
    """About 30 seconds passed since the last heartbeat."""


@dataclass(frozen=True)
class HeartbeatReplied:
    """Rails' answer to a heartbeat: carry on, or wrap up now because the user's hidden live budget
    is spent (`allowance`) or the session is out of time (`time_limit`). Rails never sends the
    budget itself, and nothing warns before it runs out."""

    action: Literal["continue", "wrap_up"]
    reason: Literal["allowance", "time_limit"] | None = None


@dataclass(frozen=True)
class SpeakingChanged:
    """The interviewer started or stopped talking (or thinking of a reply), or the candidate did.
    A candidate who stops speaking has ended a turn whose final transcript is still to come."""

    who: Literal["interviewer", "candidate"]
    speaking: bool


@dataclass(frozen=True)
class ClosingSpoken:
    """The closing asked for (purpose `closing`: the goodbye, an idle goodbye or a wrap-up) has
    finished playing (or was cut off)."""


@dataclass(frozen=True)
class CandidateLeft:
    """The candidate's participant left the room (their connection dropped or they closed the page)."""

    now: float


@dataclass(frozen=True)
class CandidateJoined:
    """The candidate's participant (re)joined the room."""

    now: float


@dataclass(frozen=True)
class ConnectionEnded:
    """Rails refused a call because this connection or its interview is over (recovery or the owner
    ended it, or the session finished). Leave at once: Rails already finished it."""


@dataclass(frozen=True)
class SessionClosed:
    """LiveKit closed the realtime session after an unrecoverable model error. Nothing can be said
    any more: save and finish as `failed`. (Other closes we did not cause, such as the job shutting
    down when the agent's room connection drops, never reach the controller: the adapter leaves
    without finishing so the candidate can rejoin or a fresh agent can take over.)"""


LiveEvent = (Started | InterviewerTurnStarted | InterviewerTurnFinished | RequestDiscarded | CandidateTurnFinished
             | TurnDecided
             | PromptRecorded | PromptNotSaved | AnswerNotSaved | ProgressNotSaved | MenuChoice | Tick | EndRequested
             | HeartbeatDue | HeartbeatReplied | SpeakingChanged | ClosingSpoken | CandidateLeft | CandidateJoined
             | ConnectionEnded | SessionClosed)


@dataclass(frozen=True)
class GenerateReply:
    """Have the realtime model speak now, following these turn instructions, for this purpose.

    `button_note` is set for a room button: a short note of the press ("[The candidate pressed the
    "Move on" button.]") that joins the model's conversation as the candidate's message just
    before this reply, so the conversation shows the candidate chose, as a spoken choice would.
    It is never one of the candidate's answers."""

    instructions: str
    purpose: Purpose = "chatter"
    button_note: str | None = None
    # Names this request. Only one requested turn is live at a time: the adapter cuts off any
    # earlier one still unfinished before it carries out a new request, and the controller ignores
    # a turn spoken for any request but the newest. A watchdog resend keeps the same id.
    request_id: int = field(default=0, compare=False)


@dataclass(frozen=True)
class DecideTurn:
    """Ask the turn decider what the candidate meant; answer with `TurnDecided(decision_id, ...)`.
    `context_text` is the decider's whole user prompt (prompts/live_turn_decider.py)."""

    decision_id: int
    context_text: str


@dataclass(frozen=True)
class ReportPromptAsked:
    """Tell Rails the interviewer asked this prompt, with the words it actually spoke."""

    question_position: int
    kind: Literal["opening", "follow_up"]
    text: str
    prompt_key: str | None = None  # a follow-up's name, the same for any agent asking it at that point


@dataclass(frozen=True)
class ForgetEarlierTurns:
    """A new question (or a retried one) has just been asked as conversation item `item_id`: the
    model no longer needs anything said before it, so the adapter removes those turns from the
    model's conversation. Rails keeps every saved turn; only the model's memory shrinks."""

    item_id: str


@dataclass(frozen=True)
class ReportAnswerFinished:
    """Tell Rails the candidate's (latest) answer to a saved prompt."""

    prompt_message_id: str
    transcript: str


@dataclass(frozen=True)
class ReportQuestionAdvanced:
    """Tell Rails the interview moved past this question."""

    question_position: int


@dataclass(frozen=True)
class ReportFeedbackGiven:
    """Tell Rails the feedback the interviewer actually spoke for this question."""

    question_position: int
    text: str


@dataclass(frozen=True)
class ReportQuestionRetried:
    """Tell Rails the candidate restarted this question (`retry_number` 1 or 2)."""

    question_position: int
    retry_number: int


FinishReason = Literal["completed", "ended_by_candidate", "idle", "time_limit", "allowance", "disconnected", "failed"]


@dataclass(frozen=True)
class ReportFinish:
    """Tell Rails the interview is over and why (`idle`: the menu waited too long for a choice;
    `time_limit` / `allowance`: the session clock or the user's live budget ran out; `disconnected`:
    the candidate stayed away for 2 minutes; `failed`: an unrecoverable model error closed the realtime
    session, or the interviewer could not be made to ask the question). `final_sequence` names the
    final heartbeat sent just before, so Rails knows all usage was reported."""

    reason: FinishReason
    final_sequence: int | None = None


@dataclass(frozen=True)
class SendHeartbeat:
    """Tell Rails the counted seconds since the last heartbeat (the adapter adds provider usage).
    The reply comes back as `HeartbeatReplied`, except for the `final` one sent at the finish."""

    sequence: int
    billed_seconds_delta: int
    final: bool = False


@dataclass(frozen=True)
class PublishRoomState:
    """Show the candidate's browser where the interview is (agent participant attributes),
    including the counted seconds left and whether the time warning is showing. `state_seq` goes
    up each time the question or phase changes (so the buttons shown may have), never for a clock
    refresh; a button press echoes it."""

    question_position: int
    question_total: int
    phase: Phase
    seconds_left: int
    state_seq: int
    menu_offered: bool = False
    time_warning: bool = False
    answer_heard: bool = False  # the candidate has said something for the current prompt ("How was that?")


@dataclass(frozen=True)
class EndSession:
    """Leave the room; nothing more will happen in this interview."""


@dataclass(frozen=True)
class ChoiceIgnored:
    """The room choice no longer matches where the interview is, so nothing was done. The adapter
    leaves the interviewer talking and tells the browser the choice was stale."""


LiveAction = (GenerateReply | DecideTurn | ReportPromptAsked | ForgetEarlierTurns | ReportAnswerFinished
              | ReportQuestionAdvanced | ReportFeedbackGiven | ReportQuestionRetried | ReportFinish | SendHeartbeat
              | PublishRoomState | EndSession | ChoiceIgnored)


FEEDBACK_LIMIT = 1_500  # characters Rails keeps for one question's feedback
ANSWER_LIMIT = MAX_PROSE_TEXT  # characters Rails accepts for one answer (TextLimits::PROSE)
RETRY_LIMIT = 2  # retries per question; Rails refuses a third too
NUDGE_AFTER_SECONDS = 180  # of answering one prompt
MENU_IDLE_SECONDS = 180  # of the menu waiting for a choice
CLOSING_WAIT_SECONDS = 20  # the closing finishes the interview by then even if it was never heard as a turn
AWAY_GRACE_SECONDS = 120  # how long the agent waits for a candidate whose connection dropped
WARNING_SECONDS = 120  # counted seconds left when the interviewer warns once
CLOCK_PUBLISH_SECONDS = 5  # the room's time left is refreshed about this often

# The watchdog's deadlines. Each wait starts at the first clock tick after it began, so it fires up
# to a second later than its number.
DECISION_WAIT_SECONDS = 4  # for the turn decider's answer
TURN_START_WAIT_SECONDS = 6  # for a requested interviewer turn to start speaking
TRANSCRIPT_WAIT_SECONDS = 8  # for the final transcript of a candidate turn that has ended
SILENCE_SECONDS = 7  # of quiet after a mid-answer pause before the watchdog acts
# Without a decision, an answer of at least this many words counts as finished (fewer: still going).
FALLBACK_DONE_WORDS = 20


@dataclass
class _Request:
    """A turn the controller asked the interviewer for that has not started speaking yet."""

    action: GenerateReply
    since: float | None = None  # first clock tick while the interviewer was not speaking another turn
    resent: bool = False
    system_resent: bool = False  # already asked again once after the system lost it


def _bounded_answer(transcript: str) -> str:
    """Keep the beginning of an answer Rails would refuse as too long, cut between words."""
    if len(transcript) <= ANSWER_LIMIT:
        return transcript
    head = transcript[:ANSWER_LIMIT + 1]
    cut = head.rsplit(" ", 1)[0] if " " in head else head
    return cut[:ANSWER_LIMIT].rstrip()


class LiveInterviewController:
    """Keep one live interview's place and turn each event into the actions to take."""

    def __init__(self) -> None:
        self._question_position: int | None = None
        self._question_total = 0
        self._questions: tuple[str, ...] = ()  # each prepared question's data section, in order
        self._answer_cap = 1
        self._phase: Phase = "asking"
        self._reporting: Literal["opening", "follow_up"] | None = None  # the prompt being asked
        self._prompt: tuple[int, str | None] | None = None  # the current prompt's position and follow-up key
        self._prompt_message_id: str | None = None
        self._answer_pieces: list[str] = []  # the current prompt's answer turns, in order
        self._saved_answer: str | None = None  # what Rails last got for the current prompt
        self._saved_before: str | None = None  # what Rails had for it before that report
        self._unrecorded_answers: dict[tuple[int, str | None], str] = {}  # answers waiting for their prompt's receipt
        self._answered_prompts = 0  # prompts of the current question with a saved answer
        self._asked: list[list[str]] = []  # this attempt's [prompt, answer] pairs, for the decider
        self._after_feedback: Literal["answering", "menu"] = "menu"  # where the spoken feedback leads
        self._retries = 0  # retries the current question has used
        self._answering_since: float | None = None  # first clock tick while answering the current prompt
        self._nudged = False  # the current prompt's one nudge was given
        self._redo: Literal["prompt", "feedback"] | None = None  # cut off or unspoken: give it again when quiet
        self._asks_left = 0  # how many more times the current prompt or feedback may be given again
        self._cut_off_prompt: tuple[str, str | None] | None = None  # (words, item id) of a prompt cut off mid-way
        self._follow_up = ""  # the follow-up the decider chose, being asked now
        self._feedback_heard: list[str] = []  # feedback words heard before the candidate cut it off
        self._menu_since: float | None = None  # first clock tick of the menu's current wait
        self._closing_reason: Literal["completed", "idle"] = "completed"
        self._closing_since: float | None = None  # first clock tick of the closing
        self._seconds_left = 0.0  # counted seconds left on the session clock
        self._counted = 0.0  # counted seconds so far in this connection
        self._billed = 0  # whole counted seconds already sent in heartbeats
        self._sequence = 0  # the last heartbeat's sequence number
        self._last_tick: float | None = None
        self._published_seconds = 0  # the seconds left the room last showed
        self._published_view: tuple[int, Phase, bool] | None = None  # the question, phase and answer_heard last shown
        self._state_seq = 0  # counts room states with a new question or phase; button presses echo it
        self._warned = False  # the one time warning was given (shown and due to be said)
        self._warning_due = False  # the warning still has to be said at the next quiet moment
        self._wrap_reason: Literal["time_limit", "allowance"] | None = None
        self._interviewer_busy = self._candidate_speaking = False
        self._interviewer_speaking = False  # a turn is playing (not just being thought of)
        self._interviewer_last = ""  # the interviewer's last spoken words, for the decider
        self._away_since: float | None = None  # when the candidate's connection dropped, while they are away
        self._unheard_answers = False  # the current question has answers this agent never heard (a takeover)
        self._unheard_is_current = False  # ...and the only one is the current prompt's, which new words replace
        # Turn decisions and the watchdog.
        self._undecided: list[str] = []  # candidate turns heard since the last decision
        self._decision_ids = 0
        self._deciding: int | None = None  # the decision now awaited
        self._deciding_phase: Phase | None = None
        self._deciding_after_silence = False  # the decision awaited was asked for after a silence
        self._decision_since: float | None = None
        self._requested: _Request | None = None  # a turn asked for that has not started yet
        self._request_ids = 0
        self._latest: _Request | None = None  # the newest request, started or not
        self._redo_acknowledges = False  # the prompt being asked again was cut off by the candidate's words
        self._transcripts_owed = 0  # candidate turns that ended without their final transcript yet
        self._transcript_since: float | None = None
        self._silence_watch = False  # the candidate paused mid-answer; the silence watchdog is armed
        self._silence_stage = 0  # 0, then 1 after asking the decider again, 2 after checking in
        self._silent_since: float | None = None

    def handle(self, event: LiveEvent) -> list[LiveAction]:
        """Return the actions for `event`, in the order the adapter should carry them out."""
        actions = self._handle(event)
        if self._away_since is not None:  # nobody is there to hear it; the return says what is needed
            kept = [action for action in actions if not isinstance(action, GenerateReply)]
            if len(kept) != len(actions):
                self._requested = None
            actions = kept
        return actions

    def _handle(self, event: LiveEvent) -> list[LiveAction]:
        if isinstance(event, CandidateLeft):  # also before the start: an agent can start in an empty room
            if self._away_since is None and self._phase != "ended":
                self._away_since, self._candidate_speaking, self._transcripts_owed = event.now, False, 0
            return []
        if isinstance(event, CandidateJoined) and self._question_position is None:
            self._away_since = None  # back before the start: the opening greets them as usual
            return []
        if isinstance(event, ConnectionEnded):  # Rails already finished it: nothing to save, report or say
            if self._phase == "ended":
                return []
            self._phase = "ended"
            return [EndSession()]
        if isinstance(event, SessionClosed):  # nothing can be spoken: save what was heard and finish
            return [] if self._phase == "ended" else [*self._save_answer(), *self._finish("failed")]
        if isinstance(event, Started):
            return self._start(event)
        if isinstance(event, MenuChoice):  # also before the start or after the end, which ignore it
            return self._menu_choice(event)
        if isinstance(event, PromptRecorded) and self._question_position is not None:
            # Also after the finish: an answer heard before it still waits for its prompt's receipt.
            return self._prompt_recorded(event)
        if isinstance(event, PromptNotSaved) and self._question_position is not None:
            return self._prompt_not_saved(event)
        if self._question_position is None or self._phase == "ended":
            return []
        if isinstance(event, ProgressNotSaved):  # out of step with Rails: anything said now would be lost
            return self._finish("failed")
        if isinstance(event, HeartbeatDue):
            return [self._heartbeat()]
        if isinstance(event, CandidateJoined):
            return self._welcome_back(event.now)
        if isinstance(event, HeartbeatReplied):
            actions: list[LiveAction] = []
            if event.action == "wrap_up":
                actions = self._wrap_up("time_limit" if event.reason == "time_limit" else "allowance")
            if any(isinstance(action, PublishRoomState) for action in actions):
                return actions
            return [*self._clock_moved(), *actions]  # the menu's quiet wait publishes nothing else
        if isinstance(event, SpeakingChanged):
            return self._speaking_changed(event)
        if isinstance(event, InterviewerTurnStarted):
            self._interviewer_speaking = True
            if self._requested and not self._is_superseded(event.request_id) and event.purpose in (
                    None, self._requested.action.purpose):
                self._requested = None
            return []
        if isinstance(event, RequestDiscarded):
            return self._request_discarded(event)
        if isinstance(event, ClosingSpoken):
            return self._finish(self._wrap_reason or self._closing_reason) if self._phase == "closing" else []
        if isinstance(event, Tick):
            return self._tick(event.now)
        if isinstance(event, InterviewerTurnFinished):
            return self._interviewer_turn_finished(event)
        if isinstance(event, CandidateTurnFinished):
            return self._candidate_turn_finished(event)
        if isinstance(event, TurnDecided):
            return self._turn_decided(event)
        if isinstance(event, AnswerNotSaved):
            if event.prompt_message_id == self._prompt_message_id and event.transcript == self._saved_answer:
                self._saved_answer = self._saved_before
                if self._saved_answer is None:
                    self._answered_prompts -= 1
            return []
        if isinstance(event, EndRequested):
            return [*self._save_answer(), *self._finish("ended_by_candidate")]
        logger.warning("Live interview controller ignored an unknown event: %s", type(event).__name__)
        return []

    # ----- Starting, speaking and hearing -----

    def _start(self, event: Started) -> list[LiveAction]:
        if self._question_position is not None:
            return []
        self._question_position, self._question_total = event.question_position, event.question_total
        self._questions = event.questions
        self._answer_cap, self._retries = event.answer_cap, event.retry_count
        self._seconds_left = float(event.session_seconds_left)
        self._sequence = event.heartbeat_sequence
        if event.current_prompt_kind is None:
            self._reporting, self._asks_left = "opening", ASKS_AGAIN
            return [self._room_state(), self._reply(opening_instructions(
                event.question_position, self._question(event.question_position)), "prompt_opening")]
        # A fresh agent never heard the conversation so far. It can repeat a saved opening (the
        # controller has it), but not a follow-up it never asked, so then it offers the menu.
        self._answered_prompts = event.answer_count
        self._unheard_answers = event.answer_count > 0 or event.current_prompt_answered
        if event.feedback_given or event.current_prompt_kind == "follow_up":
            self._phase = "menu"
            return [self._room_state(), self._reply(self._named(RESUME_AT_MENU))]
        self._phase, self._prompt_message_id = "answering", event.current_prompt_message_id
        self._prompt = (event.question_position, None)
        self._saved_answer = "" if event.current_prompt_answered else None  # Rails has an answer; new words replace it
        self._unheard_is_current = self._unheard_answers and event.answer_count <= 1
        return [self._room_state(), self._reply(resume_instructions(event.question_position,
                                                                    self._question(event.question_position)))]

    def _reply(self, instructions: str, purpose: Purpose = "chatter", *, button_note: str | None = None,
               system_resent: bool = False) -> GenerateReply:
        """Ask the interviewer to speak one turn, as the newest request; the watchdog waits for it
        to start. Any earlier request is superseded."""
        self._request_ids += 1
        action = GenerateReply(instructions, purpose, button_note=button_note, request_id=self._request_ids)
        self._requested = self._latest = _Request(action, system_resent=system_resent)
        if purpose == "chatter" and self._phase == "asking":
            self._redo_acknowledges = False  # after our own reply, a re-ask has nothing to acknowledge
        logger.info("Live turn r%d requested: %s", action.request_id, purpose)
        return action

    def _is_superseded(self, request_id: int | None) -> bool:
        return request_id is not None and request_id != self._request_ids

    def _request_discarded(self, event: RequestDiscarded) -> list[LiveAction]:
        """The system lost the newest request (a reconnect, or a speech that ended with nothing said).
        It is asked for once more as if never spoken, never as something the candidate cut off;
        lost again, it goes the way of a turn that never started."""
        latest = self._latest
        if self._is_superseded(event.request_id) or latest is None or self._phase in ("closing", "ended") and (
                latest.action.purpose != "closing"):
            return []
        purpose = latest.action.purpose
        self._requested = None
        if latest.system_resent:
            logger.warning("Live turn r%d lost again by the system; moving on", event.request_id)
            return self._unspoken(purpose)
        logger.info("Live turn r%d lost by the system; asking for it again", event.request_id)
        if purpose in ("prompt_opening", "prompt_follow_up") and self._phase == "asking":
            position = self._question_position or 0
            return [self._reply(ask_again_instructions(self._reporting or "opening", position, self._question(position),
                                                       reason="system"), purpose, system_resent=True)]
        if purpose == "closing" and self._phase != "closing":
            return []
        return [self._reply(latest.action.instructions, purpose, button_note=latest.action.button_note,
                            system_resent=True)]

    def _speaking_changed(self, event: SpeakingChanged) -> list[LiveAction]:
        if event.who == "interviewer":
            self._interviewer_busy = event.speaking
            if not event.speaking:
                self._interviewer_speaking = False
        else:
            if self._candidate_speaking and not event.speaking:  # a turn ended; its transcript is coming
                self._transcripts_owed += 1
                self._transcript_since = None
            self._candidate_speaking = event.speaking
        return self._speak_when_quiet()

    def _interviewer_turn_finished(self, event: InterviewerTurnFinished) -> list[LiveAction]:
        """Save what a turn's purpose says to save: a prompt, feedback, or nothing."""
        text = event.text.strip()
        self._interviewer_speaking = False
        if self._is_superseded(event.request_id):
            logger.info("Live turn r%d ignored: superseded by r%d", event.request_id, self._request_ids)
            return []
        if self._requested and event.purpose in (None, self._requested.action.purpose):
            self._requested = None
        if text:
            self._interviewer_last = text
        if event.purpose == "closing":
            # A wrap-up also finishes when its own closing has played (`ClosingSpoken`).
            return self._finish(self._wrap_reason or self._closing_reason) if self._phase == "closing" else []
        if event.purpose == "feedback" and self._phase == "feedback":
            if text and not event.interrupted:
                return self._feedback_spoken(text)
            return self._feedback_cut_off(text)
        kind = {"prompt_opening": "opening", "prompt_follow_up": "follow_up"}.get(event.purpose or "")
        if kind and self._phase == "asking" and kind == self._reporting:
            expected = self._question(self._question_position or 0) if kind == "opening" else self._follow_up
            if text and not event.interrupted and not asks_something(text, expected):
                # Spoken in full but asking nothing ("Whenever you're ready, I'll bring up a new
                # question."): not the prompt. Nothing is saved; it is asked again (bounded), as a
                # prompt never spoken is.
                logger.warning("Live turn r%s rejected: it asked no question; asking again", event.request_id)
                self._redo, self._redo_acknowledges = "prompt", False
                return self._speak_when_quiet()
            if text and not event.interrupted:  # then a warning held back while it was asked
                return [*self._prompt_asked(text, event.item_id), *self._speak_when_quiet()]
            # The candidate cut the prompt off (or nothing was said): give it again once it is
            # quiet, unless their words show they are already answering it (`_decided_asking`).
            if text:
                self._cut_off_prompt = (text, event.item_id)
            if self._asks_left <= 0 and text:  # asked often enough: the words heard stand
                return [*self._prompt_asked(text, event.item_id), *self._speak_when_quiet()]
            self._redo, self._redo_acknowledges = "prompt", bool(text) and event.interrupted
        return self._speak_when_quiet()

    def _prompt_asked(self, text: str, item_id: str | None) -> list[LiveAction]:
        """The prompt being asked has been spoken: report the words and wait for the answer."""
        kind, self._reporting = self._reporting or "opening", None
        self._redo, self._cut_off_prompt = None, None
        self._phase = "answering"
        self._undecided, self._deciding = [], None  # words said while it was asked are not its answer
        self._asked.append([text, ""])
        # A follow-up's key comes from where it is asked (question, retry, answers so far), so an
        # agent that takes over after a crash cannot save the same follow-up twice.
        key = f"q{self._question_position}-r{self._retries}-f{self._answered_prompts}" if kind == "follow_up" else None
        self._prompt = (self._question_position, key)
        # Once a question's opening has been asked, the model needs only this question's turns:
        # earlier questions (or the attempt a retry restarted) are saved by Rails, and session
        # feedback reads Rails' transcripts, so dropping them only saves input on every reply.
        forget = [ForgetEarlierTurns(item_id)] if kind == "opening" and item_id else []
        logger.info("Live turn r%d saved as the %s", self._request_ids, kind)
        return [ReportPromptAsked(self._question_position, kind, text, prompt_key=key), *forget, self._room_state()]

    def _feedback_spoken(self, text: str) -> list[LiveAction]:
        """The words the interviewer actually spoke as feedback are what Rails saves. End-of-question
        feedback already ended by offering the choices in the same turn, so the menu needs no turn of
        its own; a warning held back during the feedback is said at the next quiet moment."""
        # Feedback that was cut off and then finished is saved whole: the words heard before each
        # cut-off, then the turn that finished it.
        whole, self._feedback_heard = " ".join([*self._feedback_heard, text]), []
        logger.info("Live turn r%d saved as feedback", self._request_ids)
        report = ReportFeedbackGiven(self._question_position, whole[:FEEDBACK_LIMIT].rstrip())
        self._phase, self._menu_since, self._redo = self._after_feedback, None, None
        return [report, self._room_state(), *self._speak_when_quiet()]

    def _feedback_cut_off(self, text: str) -> list[LiveAction]:
        """The candidate cut the feedback off (or nothing was said). It is given again once the room
        is quiet and their turn is decided; given often enough, the words heard stand, or with none
        the interview goes on to where the feedback led."""
        if self._asks_left > 0:
            if text:
                self._feedback_heard.append(text)
            self._redo = "feedback"
            return self._speak_when_quiet()
        if text or self._feedback_heard:
            return self._feedback_spoken(text)
        return self._skip_feedback()

    def _skip_feedback(self) -> list[LiveAction]:
        """Feedback that could not be given: go where it led, asking for the choice at the menu."""
        self._phase, self._menu_since, self._redo = self._after_feedback, None, None
        actions: list[LiveAction] = [self._room_state()]
        if self._phase == "menu":
            actions.append(self._reply(self._named(MENU_AGAIN)))
        return actions

    def _candidate_turn_finished(self, event: CandidateTurnFinished) -> list[LiveAction]:
        """Hold a turn that counts as speech until the candidate is quiet, then ask what it meant."""
        self._transcripts_owed, self._transcript_since = max(self._transcripts_owed - 1, 0), None
        actions: list[LiveAction] = []
        if not is_candidate_speech(event.text, event.seconds_after_interviewer):
            pass
        elif self._wrap_reason:  # closing: nothing more is decided, but last words still join the answer
            if self._phase == "answering":
                self._answer_pieces.append(event.text.strip())
        elif self._phase in ("asking", "answering", "feedback", "menu"):
            self._undecided.append(event.text.strip())
            self._silence_watch, self._silence_stage, self._silent_since = False, 0, None
            actions = self._answer_heard_changed()  # "How was that?" can be offered now
        return [*actions, *self._decide_when_ready(), *self._speak_when_quiet()]

    def _decide_when_ready(self, *, silent_seconds: int | None = None) -> list[LiveAction]:
        """Ask the decider about the turns heard so far, once the candidate is quiet and every ended
        turn's transcript is in. A newer request replaces one still awaited."""
        if silent_seconds is None and (not self._undecided or self._candidate_speaking or self._transcripts_owed):
            return []
        if self._phase not in ("asking", "answering", "feedback", "menu"):
            return []
        self._decision_ids += 1
        self._deciding, self._deciding_phase, self._decision_since = self._decision_ids, self._phase, None
        self._deciding_after_silence = silent_seconds is not None
        pieces = self._answer_pieces if self._phase == "answering" else []
        if silent_seconds is not None:  # asked again after a silence: the newest turn is the latest piece
            newest, pieces = pieces[-1:], pieces[:-1]
        else:
            newest = list(self._undecided)
        exchanges: list[tuple[str, str]] = []
        for number, (prompt, answer) in enumerate(self._asked):
            exchanges.append(("Interviewer", prompt))
            spoken = " ".join(pieces) if number == len(self._asked) - 1 and self._phase == "answering" else answer
            if spoken:
                exchanges.append(("Candidate", spoken))
        position = self._question_position or 0
        context = turn_decider_input(phase=self._phase, question=self._question(position), exchanges=exchanges,
                                     interviewer_last=self._interviewer_last, newest_turns=newest,
                                     last_question=position + 1 >= self._question_total,
                                     silent_seconds=silent_seconds)
        return [DecideTurn(self._deciding, context)]

    # ----- Acting on decisions -----

    def _turn_decided(self, event: TurnDecided) -> list[LiveAction]:
        if event.decision_id != self._deciding:
            return []  # the interview moved on, or a newer turn is being decided
        self._deciding = None
        if self._phase != self._deciding_phase:  # the phase changed while it was decided: decide again
            return [*self._decide_when_ready(), *self._speak_when_quiet()]
        turns, self._undecided = self._undecided, []
        decision = event.decision or self._fallback_decision(turns)
        if self._phase == "answering":
            actions = self._decided_answering(decision, turns)
        elif self._phase == "asking":
            actions = self._decided_asking(decision, turns)
        elif self._phase == "feedback":
            actions = self._decided_feedback(decision, turns)
        else:
            actions = self._decided_menu(decision)
        return [*actions, *self._speak_when_quiet()]

    def _fallback_decision(self, turns: list[str]) -> LiveTurnDecision:
        """A safe step without the decider. While answering, the candidate goes on: right after a
        turn they may only have paused, and feedback started over them cuts them off. Only once
        they have stayed quiet (the silence watchdog asked again) is a long enough answer finished.
        Anywhere else the candidate is asked again (the prompt, the feedback or the choice)."""
        if self._phase == "answering":
            if not self._deciding_after_silence:
                return LiveTurnDecision(intent="still_answering")
            words = sum(spoken_word_count(piece) for piece in [*self._answer_pieces, *turns]
                        if not asks_the_interviewer(piece))
            return LiveTurnDecision(intent="answer_done" if words >= FALLBACK_DONE_WORDS else "still_answering")
        return LiveTurnDecision(intent="other")

    def _decided_answering(self, decision: LiveTurnDecision, turns: list[str]) -> list[LiveAction]:
        intent: LiveTurnIntent = decision.intent
        for number, turn in enumerate(turns):
            if not request_only(turn, intent if number == len(turns) - 1 else None):
                self._answer_pieces.append(turn)
        actions = self._answer_heard_changed()
        if intent in ("still_answering", "other"):
            self._silence_watch = self._has_answer()  # a real pause is the watchdog's to notice
            return actions
        self._silence_watch = False
        if intent == "asks_interviewer":
            return [*actions, self._reply(ANSWER_QUESTION)]
        if intent == "wants_hint":
            return [*actions, self._reply(HINT)]
        if intent == "wants_repeat":
            return [*actions, self._reply(self._repeat())]
        if intent == "wants_feedback":
            if not self._has_answer():
                return [*actions, self._reply(NOTHING_TO_COACH)]
            return [*actions, *self._feedback(FEEDBACK_SO_FAR, then="answering")]
        if intent in ("wants_skip", "choose_next"):
            return [*actions, *self._done_with_question()]
        if intent == "choose_retry":
            return [*actions, *self._retry(NO_RETRIES_ANSWERING)]
        return [*actions, *self._answer_done(decision.follow_up)]

    def _answer_done(self, follow_up: str | None) -> list[LiveAction]:
        """Save the answer, then ask the decider's follow-up while the cap allows one, or close the
        question with feedback and the choices."""
        if not self._has_answer():
            return []  # nothing but questions was said: there is no answer to finish
        actions = self._save_answer()
        if follow_up and self._answered_prompts < self._answer_cap and not self._unheard_answers:
            self._new_prompt("follow_up")
            self._follow_up = follow_up
            return [*actions, self._room_state(), self._reply(ask_follow_up_instructions(follow_up), "prompt_follow_up")]
        return [*actions, *self._feedback(FEEDBACK_AT_END, then="menu")]

    def _decided_asking(self, decision: LiveTurnDecision, turns: list[str]) -> list[LiveAction]:
        """The candidate spoke over the prompt. If they are already answering it, the words heard of
        the prompt stand and their turn is the answer; otherwise the prompt is asked again, after
        answering their question if they asked one."""
        if decision.intent in ("still_answering", "answer_done") and self._cut_off_prompt is not None:
            actions = self._prompt_asked(*self._cut_off_prompt)
            return [*actions, *self._decided_answering(decision, turns)]
        if decision.intent in ("wants_skip", "choose_next"):
            return self._done_with_question()
        if self._redo is None and self._requested is not None:
            return []  # the prompt has not been spoken yet; it will be
        self._redo = "prompt"
        if decision.intent == "asks_interviewer":
            return [self._reply(ANSWER_QUESTION_FIRST)]
        return []

    def _decided_feedback(self, decision: LiveTurnDecision, turns: list[str]) -> list[LiveAction]:
        """The candidate spoke over the feedback. A clear choice is carried out (the feedback was
        cut off by it); a question is answered; the feedback is then given again. Over feedback on
        the answer so far, carrying on with the answer goes back to it without the feedback."""
        if self._after_feedback == "menu" and decision.intent in ("choose_retry", "choose_next", "wants_skip"):
            return self._menu_step(decision.intent)
        if self._after_feedback == "answering" and decision.intent in ("still_answering", "answer_done"):
            self._phase, self._redo = "answering", None
            return [self._room_state(), *self._decided_answering(decision, turns)]
        if decision.intent == "asks_interviewer":
            return [self._reply(ANSWER_QUESTION_FIRST)]
        return []

    def _decided_menu(self, decision: LiveTurnDecision) -> list[LiveAction]:
        """At the menu only a choice moves the interview; anything else is answered briefly and the
        choice asked for again. Every candidate turn restarts the idle wait."""
        self._menu_since = None
        if decision.intent in ("choose_retry", "choose_next", "wants_skip"):
            return self._menu_step(decision.intent)
        if decision.intent == "wants_feedback":
            return [self._reply(self._named(NO_FEEDBACK_AFTER_RECONNECT if self._unheard_answers else FEEDBACK_REPEAT))]
        if decision.intent == "asks_interviewer":
            return [self._reply(self._named(ANSWER_QUESTION_AT_MENU))]
        return [self._reply(self._named(CHOOSING))]

    def _menu_step(self, intent: str) -> list[LiveAction]:
        self._menu_since = None
        if intent == "choose_retry":
            return self._retry(self._named(NO_RETRIES_AT_MENU))
        return self._advance()

    def _menu_choice(self, choice: MenuChoice) -> list[LiveAction]:
        """A room button runs the same step a spoken choice would, and the reply names the press,
        which also joins the model's conversation (`GenerateReply.button_note`)."""
        if self._question_position is None or self._phase in ("closing", "ended") or not self._choice_applies(choice):
            return [ChoiceIgnored()]
        # The press replaces whatever was being said or decided.
        self._requested, self._redo = None, None
        if self._phase == "answering":
            self._settle_undecided()
        self._undecided, self._deciding = [], None
        if choice.option == "feedback":
            actions = (self._feedback(FEEDBACK_SO_FAR, then="answering") if self._has_answer()
                       else [self._reply(NOTHING_TO_COACH)])
        else:
            actions = self._menu_step("choose_retry" if choice.option == "retry" else "choose_next")
        pressed = self._named(BUTTON_PRESSED[choice.option])
        result: list[LiveAction] = []
        for action in actions:
            if isinstance(action, GenerateReply):  # the same request, now naming the press
                action = replace(action, instructions=f"{pressed} {action.instructions}", button_note=f"[{pressed}]")
                if self._latest is not None and self._latest.action.request_id == action.request_id:
                    self._latest.action = action
            result.append(action)
        return result

    def _choice_applies(self, choice: MenuChoice) -> bool:
        """A button counts only where the room offers it, and only if it was pressed in the room
        state shown now: menu buttons at the menu, "How was that?" while answering."""
        offered_in = "answering" if choice.option == "feedback" else "menu"
        return not self._wrap_reason and choice.state_seq == self._state_seq and self._phase == offered_in

    def _done_with_question(self) -> list[LiveAction]:
        """The candidate is done with the question: feedback and the choices when it has an answer,
        otherwise straight on to the next question."""
        self._settle_undecided()
        return self._feedback(FEEDBACK_AT_END, then="menu") if self._answer_count() else self._advance()

    def _repeat(self) -> str:
        """The current prompt's wording to repeat: the prepared question while it is the opening,
        otherwise the model's own most recent follow-up (already in its conversation)."""
        if self._prompt and self._prompt[1]:
            return REPEAT_FOLLOW_UP
        position = self._question_position or 0
        return repeat_question_instructions(position, self._question(position))

    def _retry(self, refusal: str) -> list[LiveAction]:
        """Restart the whole question: Rails drops its answers, follow-ups and feedback, keeping
        the opening, and the words said since the last save are discarded too."""
        if self._retries >= RETRY_LIMIT:
            return [self._reply(refusal)]
        self._retries += 1
        self._answered_prompts = 0
        self._unheard_answers = False  # Rails drops the earlier attempt's answers
        self._unrecorded_answers = {prompt: transcript for prompt, transcript in self._unrecorded_answers.items()
                                    if prompt[0] != self._question_position}
        self._new_prompt("opening")
        self._asked = []
        question = ask_question_instructions(self._question_position, self._question(self._question_position))
        return [ReportQuestionRetried(self._question_position, self._retries), self._room_state(),
                self._reply(RETRY.format(question=question), "prompt_opening")]

    def _feedback(self, instructions: str, *, then: Literal["answering", "menu"]) -> list[LiveAction]:
        """Feedback leading to the menu also offers the choices in the same turn, so the candidate's
        choice is awaited from here on."""
        actions = self._save_answer()
        self._silence_watch, self._redo, self._deciding = False, None, None
        if self._unheard_answers:  # never invent (or save) feedback on answers this agent didn't hear
            self._phase, self._menu_since = "menu", None
            return [*actions, self._room_state(), self._reply(self._named(NO_FEEDBACK_AFTER_RECONNECT))]
        self._phase, self._after_feedback, self._asks_left = "feedback", then, ASKS_AGAIN
        self._feedback_heard = []
        return [*actions, self._room_state(), self._reply(self._named(instructions), "feedback")]

    def _advance(self) -> list[LiveAction]:
        position = self._question_position
        actions = [*self._save_answer(), ReportQuestionAdvanced(position)]
        self._deciding, self._undecided, self._redo = None, [], None
        if position + 1 >= self._question_total:
            self._phase = "closing"
            return [*actions, self._room_state(), self._reply(CLOSING, "closing")]
        self._question_position = position + 1
        self._answered_prompts, self._retries, self._unheard_answers = 0, 0, False
        self._new_prompt("opening")
        self._asked = []
        return [*actions, self._room_state(), self._reply(
            next_question_instructions(position + 1, self._question(position + 1)), "prompt_opening")]

    # ----- Saying things at the right moment -----

    def _next_turn_is_saved(self) -> bool:
        """While asking or giving feedback, Rails saves the next interviewer turn (as the prompt or
        the feedback), so nothing unsolicited may be spoken in its place."""
        return self._phase in ("asking", "feedback")

    def _speak_when_quiet(self) -> list[LiveAction]:
        """Give a cut-off prompt or feedback again, close a wrap-up or say a pending warning, but
        never over a turn still being spoken, before a requested turn has started, or before the
        candidate's latest turn has been decided. The warning also waits while the next interviewer
        turn will be saved (a prompt being asked or feedback being given)."""
        if self._interviewer_busy or self._candidate_speaking or self._phase in ("closing", "ended"):
            return []
        if self._requested is not None or self._transcripts_owed:
            return []  # a turn asked for has not started, or the candidate's last words are still coming
        if self._away_since is not None:  # say nothing to an empty room; a wrap-up just finishes
            return [*self._save_answer(), *self._finish(self._wrap_reason)] if self._wrap_reason else []
        if self._wrap_reason:
            actions = self._save_answer()
            self._phase = "closing"
            return [*actions, self._room_state(), self._reply(WRAP_UP[self._wrap_reason], "closing")]
        if self._deciding is not None or self._undecided:
            return []
        if self._redo == "prompt" and self._phase == "asking":
            return self._ask_prompt_again()
        if self._redo == "feedback" and self._phase == "feedback":
            self._redo, self._asks_left = None, self._asks_left - 1
            if self._feedback_heard:  # pick up where it was cut off, never start over
                again = FEEDBACK_CONTINUE_SO_FAR if self._after_feedback == "answering" else FEEDBACK_CONTINUE_AT_END
            else:
                again = FEEDBACK_SO_FAR if self._after_feedback == "answering" else FEEDBACK_AT_END
            return [self._reply(self._named(again), "feedback")]
        if self._warning_due and not self._next_turn_is_saved():
            self._warning_due = False
            return [self._reply(TIME_WARNING)]
        return []

    def _ask_prompt_again(self) -> list[LiveAction]:
        """Ask the current prompt again, a bounded number of times. Past that, words heard of it
        stand as the prompt; with none, the interviewer cannot be made to ask, so the interview
        finishes as failed rather than waiting in silence."""
        self._redo = None
        if self._asks_left <= 0:
            if self._cut_off_prompt is not None:
                return self._prompt_asked(*self._cut_off_prompt)
            logger.warning("Live watchdog: the prompt was never spoken; finishing")
            return [*self._save_answer(), *self._finish("failed")]
        self._asks_left -= 1
        position = self._question_position or 0
        kind = "prompt_follow_up" if self._reporting == "follow_up" else "prompt_opening"
        reason = "candidate" if self._redo_acknowledges else "plain"
        self._redo_acknowledges = False
        return [self._reply(ask_again_instructions(self._reporting or "opening", position, self._question(position),
                                                   reason=reason), kind)]

    # ----- The clock and the watchdog -----

    def _tick(self, now: float) -> list[LiveAction]:
        """Count session time, then run the watchdog and the nudge, idle and closing waits."""
        if self._away_since is not None:
            self._last_tick = now  # time away is never counted
            if now - self._away_since >= AWAY_GRACE_SECONDS:
                return [*self._save_answer(), *self._finish("disconnected")]
            return []
        actions = self._count(now)
        if self._phase == "ended":
            return actions
        timers = self._timers(now)
        if self._phase == "ended":  # the closing's wait ran out
            return [*actions, *timers]
        return [*actions, *self._watchdog(now), *timers]

    def _watchdog(self, now: float) -> list[LiveAction]:
        """Make sure a quiet room always moves on. Each wait starts at its first tick; past its
        deadline the watchdog takes the safe next step and logs why (never any words)."""
        if self._phase == "ended":
            return []
        request = self._requested
        if request is not None:
            if self._interviewer_speaking or self._candidate_speaking:
                request.since = None  # another turn is playing, or the candidate talks over it
            elif request.since is None:
                request.since = now
            elif now - request.since >= TURN_START_WAIT_SECONDS:
                if not request.resent:
                    logger.warning("Live watchdog: a requested %s turn did not start; asking again",
                                   request.action.purpose)
                    request.resent, request.since = True, now
                    return [request.action]
                logger.warning("Live watchdog: a requested %s turn never started; moving on", request.action.purpose)
                self._requested = None
                return self._unspoken(request.action.purpose)
        if self._deciding is not None:
            if self._decision_since is None:
                self._decision_since = now
            elif now - self._decision_since >= DECISION_WAIT_SECONDS:
                logger.warning("Live watchdog: the turn decision is late; taking the fallback step")
                return self._turn_decided(TurnDecided(self._deciding, None))
        if self._transcripts_owed:
            if self._transcript_since is None:
                self._transcript_since = now
            elif now - self._transcript_since >= TRANSCRIPT_WAIT_SECONDS:
                logger.warning("Live watchdog: a candidate transcript did not arrive; carrying on without it")
                self._transcripts_owed, self._transcript_since = 0, None
                return [*self._decide_when_ready(), *self._speak_when_quiet()]
        return self._silence(now)

    def _unspoken(self, purpose: Purpose) -> list[LiveAction]:
        """A requested turn never started even when asked again: go to a safe state. A prompt is
        asked again (bounded), feedback leads where it was going, and a closing finishes."""
        if purpose == "closing":
            return self._finish(self._wrap_reason or self._closing_reason) if self._phase == "closing" else []
        if purpose in ("prompt_opening", "prompt_follow_up") and self._phase == "asking":
            self._redo = "prompt"
        elif purpose == "feedback" and self._phase == "feedback":
            return self._skip_feedback()
        return self._speak_when_quiet()

    def _silence(self, now: float) -> list[LiveAction]:
        """After a mid-answer pause, quiet for `SILENCE_SECONDS` asks the decider again (the answer
        is usually done); more quiet has the interviewer check in, and more after that finishes the
        answer, so a finished last answer always reaches feedback, the menu and the closing."""
        quiet = (self._silence_watch and self._phase == "answering" and not self._wrap_reason
                 and not (self._candidate_speaking or self._interviewer_busy or self._transcripts_owed)
                 and self._deciding is None and not self._undecided and self._requested is None)
        if not quiet:
            self._silent_since = None
            return []
        if self._silent_since is None:
            self._silent_since = now
            return []
        if now - self._silent_since < SILENCE_SECONDS:
            return []
        self._silent_since = None
        self._silence_stage += 1
        if self._silence_stage == 1:
            logger.info("Live watchdog: the candidate went quiet mid-answer; deciding again")
            return self._decide_when_ready(silent_seconds=SILENCE_SECONDS)
        if self._silence_stage == 2:
            logger.info("Live watchdog: the candidate is still quiet; checking in")
            return [self._reply(CHECK_IN)]
        logger.info("Live watchdog: the candidate stayed quiet; finishing the answer")
        self._silence_watch = False
        return self._answer_done(None)

    def _count(self, now: float) -> list[LiveAction]:
        """Count the time since the last tick unless the menu is waiting quietly (the interviewer
        speaking or thinking at the menu counts), and act on what is left of the session clock. Rails
        decides when the user's live budget has run out (a heartbeat's `wrap_up`)."""
        elapsed = 0.0 if self._last_tick is None else max(now - self._last_tick, 0.0)
        self._last_tick = now
        if (self._phase == "menu" and not self._interviewer_busy) or not elapsed:
            return []
        self._counted += elapsed
        self._seconds_left -= elapsed
        if self._seconds_left <= 0 and self._phase != "closing":
            return self._wrap_up("time_limit")
        # A warning returns nothing during a wrap-up or closing, so the clock still moves then.
        if self._seconds_left <= WARNING_SECONDS and (warning := self._warn()):
            return warning
        return self._clock_moved()

    def _clock_moved(self) -> list[LiveAction]:
        """Publish the time left once it has moved far enough from what the room shows."""
        if abs(self._published_seconds - self._shown_seconds()) >= CLOCK_PUBLISH_SECONDS:
            return [self._room_state()]
        return []

    def _timers(self, now: float) -> list[LiveAction]:
        """The nudge, idle and closing waits start at their first tick."""
        if self._phase == "closing":
            # The closing may never come back as a finished turn (cut off with nothing forwarded),
            # so the room does not wait for it forever.
            if self._closing_since is None:
                self._closing_since = now
            elif now - self._closing_since >= CLOSING_WAIT_SECONDS:
                logger.warning("Live watchdog: the closing was never heard; finishing")
                return self._finish(self._wrap_reason or self._closing_reason)
            return []
        if self._wrap_reason:
            return []
        if self._phase == "answering" and not self._nudged:
            if self._answering_since is None:
                self._answering_since = now
            elif (now - self._answering_since >= NUDGE_AFTER_SECONDS and self._requested is None
                  and not (self._deciding or self._undecided or self._candidate_speaking or self._interviewer_busy)):
                self._nudged = True
                return [self._reply(NUDGE)]
        elif self._phase == "menu":
            if self._menu_since is None:
                self._menu_since = now
            elif now - self._menu_since >= MENU_IDLE_SECONDS:
                self._phase, self._closing_reason, self._deciding = "closing", "idle", None
                return [self._room_state(), self._reply(IDLE_GOODBYE, "closing")]
        return []

    def _heartbeat(self, *, final: bool = False) -> SendHeartbeat:
        counted = math.ceil(self._counted) if final else math.floor(self._counted)
        delta, self._billed = max(counted - self._billed, 0), max(counted, self._billed)
        self._sequence += 1
        return SendHeartbeat(self._sequence, delta, final=final)

    def _warn(self) -> list[LiveAction]:
        """Show the time warning now and say it at the next quiet moment, once overall."""
        if self._warned or self._wrap_reason or self._phase == "closing":
            return []
        self._warned = self._warning_due = True
        return [self._room_state(), *self._speak_when_quiet()]

    def _wrap_up(self, reason: Literal["time_limit", "allowance"]) -> list[LiveAction]:
        """Stop asking anything new and close once nobody is speaking."""
        if self._wrap_reason or self._phase == "closing":
            return []
        self._wrap_reason = reason
        self._deciding, self._redo = None, None
        return self._speak_when_quiet()

    def _welcome_back(self, now: float) -> list[LiveAction]:
        """The candidate is back: move the paused waits on by the time away and carry on from the same place."""
        if self._away_since is None:
            return []
        away, self._away_since = max(now - self._away_since, 0.0), None
        if self._last_tick is not None:
            self._last_tick = now
        if self._answering_since is not None:
            self._answering_since += away
        if self._menu_since is not None:
            self._menu_since += away
        # While the next turn is saved (asking, feedback), the welcome-back asks for that very
        # turn (the question or the feedback), so it is saved as intended. Feedback and the menu
        # offer the choices again, so the candidate chooses afresh.
        phase = self._phase
        if phase == "feedback" and self._after_feedback == "answering":
            phase = "feedback_so_far"
        welcome = WELCOME_BACK_TO.get(phase)
        if not welcome:
            return []
        self._redo, self._feedback_heard = None, []  # a welcome-back gives the feedback whole
        purpose: Purpose = "chatter"
        if phase == "asking":
            purpose = "prompt_follow_up" if self._reporting == "follow_up" else "prompt_opening"
        elif phase in ("feedback", "feedback_so_far"):
            purpose = "feedback"
        return [self._reply(self._named(welcome), purpose)]

    # ----- Rails receipts and saving -----

    def _prompt_recorded(self, event: PromptRecorded) -> list[LiveAction]:
        """Note the current prompt's message, and report an answer that was waiting for it."""
        prompt = (event.question_position, event.prompt_key)
        if prompt == self._prompt and self._prompt_message_id is None:
            self._prompt_message_id = event.message_id
        transcript = self._unrecorded_answers.pop(prompt, None)
        return [ReportAnswerFinished(event.message_id, transcript)] if transcript else []

    def _prompt_not_saved(self, event: PromptNotSaved) -> list[LiveAction]:
        """Rails refused a prompt, so answers to it have nothing to be saved to. An answer waiting
        for its receipt is dropped and no longer counted. If it is the current prompt, the
        candidate's words to it are still heard (feedback and the answer cap see them) but never
        reported, matching Rails, which has no such prompt."""
        prompt = (event.question_position, event.prompt_key)
        waiting = self._unrecorded_answers.pop(prompt, None)
        if waiting is not None and event.question_position == self._question_position:
            self._answered_prompts = max(self._answered_prompts - 1, 0)  # a retry or move-on already reset it
        if prompt == self._prompt and self._prompt_message_id is None:
            self._prompt, self._saved_answer, self._saved_before = None, None, None
        return []

    def _settle_undecided(self) -> None:
        """A step is moving on before the candidate's latest turns were decided: they join the
        answer, except turns that only ask something."""
        if self._phase == "answering":
            self._answer_pieces += [turn for turn in self._undecided if not asks_the_interviewer(turn)]
        self._undecided, self._deciding = [], None

    def _answer_turns(self) -> list[str]:
        """The current prompt's answer: its decided turns, plus undecided turns that aren't questions."""
        if self._phase != "answering":
            return self._answer_pieces
        return [*self._answer_pieces, *(turn for turn in self._undecided if not asks_the_interviewer(turn))]

    def _has_answer(self) -> bool:
        return self._phase == "answering" and (bool(self._answer_turns()) or self._saved_answer is not None)

    def _answer_count(self) -> int:
        pending_new = bool(self._answer_turns()) and self._saved_answer is None
        return self._answered_prompts + int(pending_new)

    def _save_answer(self) -> list[LiveAction]:
        """Report the current prompt's answer if Rails doesn't have these exact words yet. Until
        Rails has recorded the prompt (its report was lost and is being resent), the answer waits
        and is reported with the prompt's receipt."""
        self._settle_undecided()
        transcript = _bounded_answer(" ".join(self._answer_pieces))
        if not transcript or self._prompt is None or transcript == self._saved_answer:
            return []
        if self._saved_answer is None:
            self._answered_prompts += 1
        self._saved_before, self._saved_answer = self._saved_answer, transcript
        if self._asked:
            self._asked[-1][1] = transcript
        if self._unheard_is_current:  # the candidate's new words replace the answer this agent never heard
            self._unheard_answers = self._unheard_is_current = False
        if self._prompt_message_id is None:
            self._unrecorded_answers[self._prompt] = transcript
            return []
        return [ReportAnswerFinished(self._prompt_message_id, transcript)]

    def _new_prompt(self, kind: Literal["opening", "follow_up"]) -> None:
        self._phase, self._reporting = "asking", kind
        self._redo, self._asks_left, self._cut_off_prompt = None, ASKS_AGAIN, None
        self._unheard_is_current = False
        self._prompt, self._prompt_message_id, self._answer_pieces, self._saved_answer = None, None, [], None
        self._answering_since, self._nudged = None, False
        self._undecided, self._deciding = [], None
        self._silence_watch, self._silence_stage, self._silent_since = False, 0, None

    def _named(self, text: str) -> str:
        """A menu text with its second choice named: "move on", or "finish the interview" at the last question."""
        return with_choices(text, last_question=(self._question_position or 0) + 1 >= self._question_total)

    def _question(self, position: int) -> str:
        """The prepared question at `position`, as the data section the interviewer is given."""
        return self._questions[position] if position < len(self._questions) else ""

    def _finish(self, reason: FinishReason) -> list[LiveAction]:
        heartbeat = self._heartbeat(final=True)
        self._phase = "ended"
        self._requested, self._deciding = None, None
        return [heartbeat, ReportFinish(reason, final_sequence=heartbeat.sequence), self._room_state(), EndSession()]

    def _shown_seconds(self) -> int:
        return max(math.ceil(self._seconds_left), 0)

    def _answer_heard_changed(self) -> list[LiveAction]:
        """The room state, when whether an answer was heard changed since it was last published."""
        view = (self._question_position or 0, self._phase, self._has_answer())
        return [self._room_state()] if view != self._published_view else []

    def _room_state(self) -> PublishRoomState:
        """Every question or phase change is published here, so this is where the counter moves.
        A follow-up or a retry passes through `asking`, so returning to the same question and
        phase still shows a new counter."""
        self._published_seconds = self._shown_seconds()
        answer_heard = self._has_answer()
        view = (self._question_position or 0, self._phase, answer_heard)
        if view != self._published_view:
            self._published_view, self._state_seq = view, self._state_seq + 1
        return PublishRoomState(view[0], self._question_total, self._phase, seconds_left=self._published_seconds,
                                state_seq=self._state_seq, menu_offered=self._phase == "menu",
                                time_warning=self._warned, answer_heard=answer_heard)
