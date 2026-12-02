"""Decide what the live interviewer does next, one event at a time.

The controller is plain Python: it never imports LiveKit, OpenAI or HTTP code. The LiveKit
adapter (live_interviews.agent) feeds it events (someone finished speaking, the model called a
tool, a room button, a Rails receipt, the clock) and carries out the actions it returns (speak,
report to Rails, update the room, leave). Rails owns every saved record and refuses anything
stale; the controller only keeps the conversation's place. Every tool call gets exactly one
`ToolResult`, its last action, and question positions are zero-based like Rails'. The words
of its turn instructions and tool results live in prompts/live_interviewer_turns.py.

The behaviour it implements (answers, coaching menu, clock and live budget, dropped connections,
takeovers) is described in docs/architecture/interview-sessions.md, "Live conversation mode".
"""

import logging
import math
import re
from dataclasses import dataclass
from typing import Literal

from prompts.live_interviewer_turns import (
    ANSWER_SAVED,
    ASK_FOLLOW_UP,
    BUTTON_PRESSED,
    CHOOSING,
    CLOSING,
    ENDED,
    FEEDBACK_AGAIN,
    FEEDBACK_ALREADY_GIVEN,
    FEEDBACK_AT_END,
    FEEDBACK_FIRST,
    FEEDBACK_SO_FAR,
    HINT,
    IDLE_GOODBYE,
    LAST_FOLLOW_UP,
    MENU_AGAIN,
    NO_FEEDBACK_AFTER_RECONNECT,
    NO_RETRIES_ANSWERING,
    NO_RETRIES_AT_MENU,
    NOT_ANSWERED,
    NOT_ASKED,
    NOT_CHOSEN,
    NOT_STARTED,
    NOTHING_TO_COACH,
    NUDGE,
    OWN_FEEDBACK_CHOICES,
    REPEAT_FOLLOW_UP,
    RESUME_AT_MENU,
    RETRY,
    STILL_ANSWERING,
    TIME_UP,
    TIME_WARNING,
    WELCOME_BACK_TO,
    WRAP_UP,
    ask_again_instructions,
    ask_question_instructions,
    opening_instructions,
    resume_instructions,
    with_choices,
)
from text_limits import MAX_PROSE_TEXT

logger = logging.getLogger(__name__)

Phase = Literal["asking", "answering", "feedback", "menu", "closing", "ended"]

# Fewer words than this (for the question's opening prompt, or a follow-up) usually means the
# candidate paused mid-answer. The first follow-up or finish on such an answer is answered with
# "go on" instead, once per prompt, so a pause can't spend a follow-up or end the question.
SHORT_ANSWER_WORDS = {"opening": 20, "follow_up": 6}
ASKS_AGAIN = 2  # times a cut-off or replaced question or follow-up is asked again


# A candidate turn this short that began this soon after the interviewer stopped talking is taken
# for echo or room noise, not speech (`is_candidate_speech`). The gap is measured by the adapter from
# LiveKit's interviewer state leaving "speaking" to its candidate state becoming "speaking", which
# follows OpenAI's speech-started event, so it runs a few hundred milliseconds later than the sound.
ECHO_MAX_WORDS = 3
ECHO_WINDOW_SECONDS = 1.5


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


# The words our feedback instructions tell the interviewer to open its feedback with. An
# unprompted interviewer turn that says them while the candidate is answering is the question's
# feedback, given without the tool call (`own_feedback_start`).
FEEDBACK_MARKER = re.compile(r"\bquick feedback\s*:", re.IGNORECASE)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def own_feedback_start(text: str) -> int | None:
    """Where the feedback starts in an interviewer turn, or None if the turn holds no feedback.

    Every feedback instruction of ours (prompts/live_interviewer_turns.py) tells the model to open
    with "Quick feedback:", so the phrase with its colon marks feedback deterministically. Plain
    reactions ("Nice, thanks") never contain it, so they never end a question."""
    match = FEEDBACK_MARKER.search(text)
    return match.start() if match else None


def asks_the_interviewer(text: str) -> bool:
    """Whether a candidate turn only asks the interviewer something: every sentence in its
    transcript ends with "?".

    Only used for the first turn heard for a prompt, before any answer: "Can you tell me more
    about the role?" asked before answering is not part of the answer. A turn with any statement
    in it is kept whole, whether it asks first and then answers ("Do you mean at work? At FinSync
    I...") or answers and then asks ("I would cache the reads. Can you give an example?")."""
    sentences = SENTENCE_END.split(text.strip())
    return spoken_word_count(text) > 0 and all(sentence.endswith("?") for sentence in sentences)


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
class InterviewerTurnFinished:
    """The interviewer finished a spoken turn; `text` is its final transcript.

    `preamble` marks words spoken in the same model response as a tool call ("Sure, let's move
    on."), before the tool's result was known. They are never the prompt, feedback or closing
    that result asked for, which comes in the reply after it.

    `unprompted` marks a reply to the candidate's speech that carried no instruction of ours (the
    adapter's plain reply to a candidate turn), not one this controller asked for (a turn
    instruction or a tool result), and `interrupted` a turn the
    candidate cut off. Neither is saved as the question being asked; it is asked again instead.
    One unprompted turn does count: feedback the model gave on its own while the candidate was
    answering (it says "Quick feedback:"), which ends the question as if the tool had asked for it.

    `item_id` is an opaque name for this turn in the model's conversation (LiveKit's item id)."""

    text: str
    preamble: bool = False
    unprompted: bool = False
    interrupted: bool = False
    item_id: str | None = None  # the turn's conversation item, which `ForgetEarlierTurns` names


@dataclass(frozen=True)
class CandidateTurnFinished:
    """One final transcript of what the candidate said; an answer can arrive in several.

    `seconds_after_interviewer` is how long after the interviewer stopped speaking the turn began,
    or None when not known (`is_candidate_speech`). A first turn for a prompt that ends with "?"
    is a question to the interviewer, not part of the answer (`asks_the_interviewer`)."""

    text: str
    seconds_after_interviewer: float | None = None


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


@dataclass(frozen=True)
class AskFollowUp:
    """Tool call: the interviewer is about to ask this follow-up about the candidate's answer. Its
    reply to the result is the follow-up Rails saves, in the words it spoke; `question_text` is
    the model's own note of it and is not saved."""

    question_text: str


@dataclass(frozen=True)
class FinishAnswer:
    """Tool call: the candidate has finished answering the current prompt."""


@dataclass(frozen=True)
class RepeatQuestion:
    """Tool call: the candidate asked to hear the current prompt again."""


@dataclass(frozen=True)
class NextQuestion:
    """Tool call: the interviewer is done with the current question."""


@dataclass(frozen=True)
class GiveFeedback:
    """Tool call: the interviewer gives feedback. While answering, the model uses it to wrap up the
    question, so it is the question's end-of-question feedback, followed by the choices. The room's
    "How was that?" button instead gives feedback on the answer so far (`MenuChoice`)."""


@dataclass(frozen=True)
class OfferMenu:
    """Tool call: the candidate is done with the question or asks what they can do next."""


@dataclass(frozen=True)
class GiveHint:
    """Tool call: the candidate asked for a hint."""


@dataclass(frozen=True)
class RetryQuestion:
    """Tool call: the candidate wants to try the whole question again."""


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
    """The interviewer started or stopped talking (or thinking of a reply), or the candidate did."""

    who: Literal["interviewer", "candidate"]
    speaking: bool


@dataclass(frozen=True)
class ClosingSpoken:
    """The closing asked for with `SayClosing` (a wrap-up or the idle goodbye) has finished playing
    (or was cut off)."""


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


LiveEvent = (Started | InterviewerTurnFinished | CandidateTurnFinished | PromptRecorded | PromptNotSaved | AnswerNotSaved
             | ProgressNotSaved
             | AskFollowUp | FinishAnswer | RepeatQuestion | NextQuestion | GiveFeedback | OfferMenu | GiveHint | RetryQuestion
             | MenuChoice | Tick | EndRequested | HeartbeatDue | HeartbeatReplied | SpeakingChanged | ClosingSpoken
             | CandidateLeft | CandidateJoined | ConnectionEnded | SessionClosed)
ToolEvent = (AskFollowUp | FinishAnswer | RepeatQuestion | NextQuestion | GiveFeedback | OfferMenu | GiveHint
             | RetryQuestion)


@dataclass(frozen=True)
class GenerateReply:
    """Have the realtime model speak now, following these turn instructions.

    `button_note` is set for a room button: a short note of the press ("[The candidate pressed the
    "Move on" button.]") that joins the model's conversation as the candidate's message just
    before this reply, so the conversation shows the candidate chose, as a spoken choice would.
    It is never one of the candidate's answers, and the reply calls no tool: the choice is already
    carried out."""

    instructions: str
    button_note: str | None = None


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
    session). `final_sequence`
    names the final heartbeat sent just before, so Rails knows all usage was reported."""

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
class SayClosing:
    """Have the realtime model speak a wrap-up or idle closing; report `ClosingSpoken` once it has played."""

    instructions: str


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


@dataclass(frozen=True)
class ToolResult:
    """What a tool call returns to the model, which then speaks in reply to it."""

    text: str


LiveAction = (GenerateReply | ReportPromptAsked | ForgetEarlierTurns | ReportAnswerFinished | ReportQuestionAdvanced
              | ReportFeedbackGiven | ReportQuestionRetried | ReportFinish | SendHeartbeat | SayClosing
              | PublishRoomState | EndSession | ChoiceIgnored | ToolResult)


FEEDBACK_LIMIT = 1_500  # characters Rails keeps for one question's feedback
ANSWER_LIMIT = MAX_PROSE_TEXT  # characters Rails accepts for one answer (TextLimits::PROSE)
RETRY_LIMIT = 2  # retries per question; Rails refuses a third too
MENU_EVENTS = {"retry": RetryQuestion, "next": NextQuestion, "feedback": GiveFeedback}
NUDGE_AFTER_SECONDS = 180  # of answering one prompt
MENU_IDLE_SECONDS = 180  # of the menu waiting for a choice
CLOSING_WAIT_SECONDS = 20  # the closing finishes the interview by then even if it was never heard as a turn
AWAY_GRACE_SECONDS = 120  # how long the agent waits for a candidate whose connection dropped
WARNING_SECONDS = 120  # counted seconds left when the interviewer warns once
CLOCK_PUBLISH_SECONDS = 5  # the room's time left is refreshed about this often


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
        self._reporting: Literal["opening", "follow_up"] | None = None  # the next interviewer turn's kind
        self._prompt: tuple[int, str | None] | None = None  # the current prompt's position and follow-up key
        self._prompt_message_id: str | None = None
        self._answer_pieces: list[str] = []
        self._saved_answer: str | None = None  # what Rails last got for the current prompt
        self._saved_before: str | None = None  # what Rails had for it before that report
        self._unrecorded_answers: dict[tuple[int, str | None], str] = {}  # answers waiting for their prompt's receipt
        self._answered_prompts = 0  # prompts of the current question with a saved answer
        self._after_feedback: Literal["answering", "menu"] = "menu"  # where the spoken feedback leads
        # This menu came from feedback the model gave in its own reply (`_own_feedback_spoken`). The
        # model doesn't know it counted, so a give_feedback here would only repeat it.
        self._own_feedback_at_menu = False
        # The candidate has spoken since the choices were last offered (in the feedback turn or at the
        # menu). Only then may the model's next_question or retry_question act at the menu.
        self._candidate_spoke_at_menu = False
        self._retries = 0  # retries the current question has used
        self._answering_since: float | None = None  # first clock tick while answering the current prompt
        self._nudged = False  # the current prompt's one nudge was given
        self._short_answer_checked = False  # the current prompt's one "go on" for a short answer was given
        self._ask_again = False  # the prompt being asked was cut off or replaced; ask it at the next quiet moment
        self._asks_left = 0  # how many more times the current prompt may be asked again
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
        self._away_since: float | None = None  # when the candidate's connection dropped, while they are away
        self._unheard_answers = False  # the current question has answers this agent never heard (a takeover)
        self._unheard_is_current = False  # ...and the only one is the current prompt's, which new words replace

    def handle(self, event: LiveEvent) -> list[LiveAction]:
        """Return the actions for `event`, in the order the adapter should carry them out."""
        actions = self._handle(event)
        if self._away_since is not None:  # nobody is there to hear it; the return says what is needed
            actions = [action for action in actions if not isinstance(action, GenerateReply)]
        return actions

    def _handle(self, event: LiveEvent) -> list[LiveAction]:
        if isinstance(event, CandidateLeft):  # also before the start: an agent can start in an empty room
            if self._away_since is None and self._phase != "ended":
                self._away_since, self._candidate_speaking = event.now, False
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
        if isinstance(event, ToolEvent):
            return self._tool(event)
        if isinstance(event, MenuChoice):  # also before the start or after the end, which ignore it
            if not self._choice_applies(event):
                return [ChoiceIgnored()]
            *actions, result = self._tool(MENU_EVENTS[event.option](), pressed=True)
            # No tool call to reply to, so ask the model to speak, saying which button was pressed,
            # and put the press in its conversation, where a spoken choice would be.
            pressed = self._named(BUTTON_PRESSED[event.option])
            return [*actions, GenerateReply(f"{pressed} {result.text}", button_note=f"[{pressed}]")]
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
            if event.who == "interviewer":
                self._interviewer_busy = event.speaking
            else:
                self._candidate_speaking = event.speaking
            return self._speak_when_quiet()
        if isinstance(event, ClosingSpoken):
            return self._finish(self._wrap_reason or self._closing_reason) if self._phase == "closing" else []
        if isinstance(event, Tick):
            return self._tick(event.now)
        if isinstance(event, InterviewerTurnFinished):
            return self._interviewer_turn_finished(event)
        if isinstance(event, CandidateTurnFinished):
            if not is_candidate_speech(event.text, event.seconds_after_interviewer):
                return []  # noise or echo: never an answer or a choice
            if self._phase in ("feedback", "menu"):
                self._candidate_spoke_at_menu = True  # a choice may follow; never part of the answer
            if self._phase == "answering":  # also while a wrap-up waits for quiet
                first = not self._has_answer()
                if first and asks_the_interviewer(event.text):
                    return []  # a question to the interviewer before answering, not part of the answer
                self._answer_pieces.append(event.text.strip())
                if first:
                    return [self._room_state()]  # "How was that?" can be offered now
            return []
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

    def _choice_applies(self, choice: MenuChoice) -> bool:
        """A button counts only where the room offers it, and only if it was pressed in the room
        state shown now: menu buttons at the menu, "How was that?" while answering."""
        offered_in = "answering" if choice.option == "feedback" else "menu"
        return not self._wrap_reason and choice.state_seq == self._state_seq and self._phase == offered_in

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
            return [self._room_state(), GenerateReply(opening_instructions(event.question_position,
                                                                          self._question(event.question_position)))]
        # A fresh agent never heard the conversation so far. It can repeat a saved opening (the
        # controller has it), but not a follow-up it never asked, so then it offers the menu.
        self._answered_prompts = event.answer_count
        self._unheard_answers = event.answer_count > 0 or event.current_prompt_answered
        if event.feedback_given or event.current_prompt_kind == "follow_up":
            self._phase, self._candidate_spoke_at_menu = "menu", False
            return [self._room_state(), GenerateReply(self._named(RESUME_AT_MENU))]
        self._phase, self._prompt_message_id = "answering", event.current_prompt_message_id
        self._prompt = (event.question_position, None)
        self._saved_answer = "" if event.current_prompt_answered else None  # Rails has an answer; new words replace it
        self._unheard_is_current = self._unheard_answers and event.answer_count <= 1
        return [self._room_state(), GenerateReply(resume_instructions(event.question_position,
                                                                       self._question(event.question_position)))]

    def _interviewer_turn_finished(self, event: InterviewerTurnFinished) -> list[LiveAction]:
        text = event.text.strip()
        if not text or event.preamble:
            return []
        if self._phase == "closing":
            # A wrap-up finishes when its own closing has played (`ClosingSpoken`), not on a turn
            # that was still being spoken when it began.
            return [] if self._wrap_reason else self._finish(self._closing_reason)
        if self._phase == "feedback":
            # A reply the model made on its own isn't the feedback the tool result asked for, which
            # comes in its own reply.
            return [] if event.unprompted else self._feedback_spoken(text)
        if (self._phase == "answering" and event.unprompted and self._has_answer()
                and (start := own_feedback_start(text)) is not None):
            return self._own_feedback_spoken(text[start:])
        if self._phase != "asking" or self._reporting is None:
            return []  # chatter, a repeat, a hint or a clarification: nothing new to save
        if self._phase == "asking" and (event.unprompted or event.interrupted):
            # Not the prompt: the model answered the candidate on its own (it never saw the turn
            # instruction), or the candidate cut the question off. Ask it once it is quiet.
            self._ask_again = self._asks_left > 0
            return self._speak_when_quiet()
        kind, self._reporting = self._reporting, None
        self._ask_again = False
        self._phase = "answering"
        # A follow-up's key comes from where it is asked (question, retry, answers so far), so an
        # agent that takes over after a crash cannot save the same follow-up twice.
        key = f"q{self._question_position}-r{self._retries}-f{self._answered_prompts}" if kind == "follow_up" else None
        self._prompt = (self._question_position, key)
        # Once a question's opening has been asked, the model needs only this question's turns:
        # earlier questions (or the attempt a retry restarted) are saved by Rails, and session
        # feedback reads Rails' transcripts, so dropping them only saves input on every reply.
        forget = [ForgetEarlierTurns(event.item_id)] if kind == "opening" and event.item_id else []
        return [ReportPromptAsked(self._question_position, kind, text, prompt_key=key), *forget, self._room_state(),
                *self._speak_when_quiet()]  # a warning held back while the prompt was asked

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

    def _tick(self, now: float) -> list[LiveAction]:
        """Count session time, then time the one nudge per answer and the menu's idle close."""
        if self._away_since is not None:
            self._last_tick = now  # time away is never counted
            if now - self._away_since >= AWAY_GRACE_SECONDS:
                return [*self._save_answer(), *self._finish("disconnected")]
            return []
        return [*self._count(now), *self._timers(now)]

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
        if phase in ("feedback", "menu"):
            self._candidate_spoke_at_menu = False
        if phase == "feedback" and self._after_feedback == "answering":
            phase = "feedback_so_far"
        welcome = WELCOME_BACK_TO.get(phase)
        return [GenerateReply(self._named(welcome))] if welcome else []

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
            # The closing may never come back as a finished turn (spoken only as a preamble, or cut
            # off with nothing forwarded), so the room does not wait for it forever.
            if self._closing_since is None:
                self._closing_since = now
            elif now - self._closing_since >= CLOSING_WAIT_SECONDS:
                return self._finish(self._wrap_reason or self._closing_reason)
            return []
        if self._wrap_reason:
            return []
        if self._phase == "answering" and not self._nudged:
            if self._answering_since is None:
                self._answering_since = now
            elif now - self._answering_since >= NUDGE_AFTER_SECONDS:
                self._nudged = True
                return [GenerateReply(NUDGE)]
        elif self._phase == "menu":
            if self._menu_since is None:
                self._menu_since = now
            elif now - self._menu_since >= MENU_IDLE_SECONDS:
                self._phase, self._closing_reason = "closing", "idle"
                return [self._room_state(), SayClosing(IDLE_GOODBYE)]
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
        return self._speak_when_quiet()

    def _next_turn_is_saved(self) -> bool:
        """While asking or giving feedback, Rails saves the next interviewer turn (as the prompt or
        the feedback), so nothing unsolicited may be spoken in its place."""
        return self._phase in ("asking", "feedback")

    def _speak_when_quiet(self) -> list[LiveAction]:
        """Say a pending warning or wrap-up closing, but never over a turn still being spoken. The
        warning also waits while the next interviewer turn will be saved (a prompt being asked or
        feedback being given), so it is said once that turn has been heard."""
        if self._interviewer_busy or self._candidate_speaking or self._phase in ("closing", "ended"):
            return []
        if self._ask_again and self._phase == "asking" and self._away_since is None and not self._wrap_reason:
            self._ask_again, self._asks_left = False, self._asks_left - 1
            position = self._question_position or 0
            return [GenerateReply(ask_again_instructions(self._reporting or "opening", position, self._question(position)))]
        if self._away_since is not None:  # say nothing to an empty room; a wrap-up just finishes
            return [*self._save_answer(), *self._finish(self._wrap_reason)] if self._wrap_reason else []
        if self._wrap_reason:
            actions = self._save_answer()
            self._phase = "closing"
            return [*actions, self._room_state(), SayClosing(WRAP_UP[self._wrap_reason])]
        if self._warning_due and not self._next_turn_is_saved():
            self._warning_due = False
            return [GenerateReply(TIME_WARNING)]
        return []

    def _feedback_spoken(self, text: str) -> list[LiveAction]:
        """The words the interviewer actually spoke as feedback are what Rails saves. End-of-question
        feedback already ended by offering the choices in the same turn, so the menu needs no turn of
        its own; a warning held back during the feedback is said at the next quiet moment."""
        report = ReportFeedbackGiven(self._question_position, text[:FEEDBACK_LIMIT].rstrip())
        self._phase, self._menu_since = self._after_feedback, None
        return [report, self._room_state(), *self._speak_when_quiet()]

    def _own_feedback_spoken(self, text: str) -> list[LiveAction]:
        """The model gave the question's feedback in its own reply, without the tool call that asks
        for it. Count that turn as the end-of-question feedback, as if the tool had asked: save the
        answer, report the feedback from "Quick feedback:" on, and go to the menu, so what the
        candidate says next is a choice, not more of the answer. The reply was not told to offer
        the choices, so a short turn asks for them. Without this the question stayed in
        `answering`: the candidate's "Okay." joined the answer, and the model's later give_feedback
        gave the same feedback again."""
        actions = self._save_answer()
        self._candidate_spoke_at_menu = False
        self._phase, self._after_feedback, self._menu_since = "menu", "menu", None
        self._own_feedback_at_menu = True
        if not self._unheard_answers:  # never save feedback on answers this agent didn't hear
            actions.append(ReportFeedbackGiven(self._question_position, text[:FEEDBACK_LIMIT].rstrip()))
        actions.append(self._room_state())
        if self._wrap_reason:
            return [*actions, *self._speak_when_quiet()]
        if self._candidate_speaking:  # they are already saying something; the room shows the choices
            return actions
        return [*actions, GenerateReply(self._named(OWN_FEEDBACK_CHOICES))]

    def _tool(self, event: ToolEvent, *, pressed: bool = False) -> list[LiveAction]:
        """One tool call by the model, or (`pressed`) the room button that stands for it."""
        if self._question_position is None:
            return [ToolResult(NOT_STARTED)]
        if self._phase in ("closing", "ended"):
            return [ToolResult(ENDED)]
        if self._wrap_reason:
            return [ToolResult(TIME_UP)]
        if self._phase == "feedback":
            return [ToolResult(FEEDBACK_FIRST)]
        if self._phase == "menu":
            return self._menu_tool(event, pressed=pressed)
        if isinstance(event, GiveHint | RetryQuestion) and self._phase != "answering":
            return [ToolResult(NOT_ASKED)]
        if isinstance(event, GiveHint):
            return [ToolResult(HINT)]
        if isinstance(event, RetryQuestion):
            return self._retry(NO_RETRIES_ANSWERING)
        if isinstance(event, RepeatQuestion):
            return [ToolResult(self._repeat())]
        if isinstance(event, NextQuestion):
            return self._feedback(FEEDBACK_AT_END, then="menu") if self._answer_count() else self._advance()
        # The model offers feedback to wrap a question up, so its give_feedback ends the question
        # like offer_menu. Only the "How was that?" button asks about the answer so far.
        wraps_up = isinstance(event, OfferMenu) or (isinstance(event, GiveFeedback) and not pressed)
        if wraps_up and self._answer_count():
            return self._feedback(FEEDBACK_AT_END, then="menu")
        if not self._has_answer():
            return [ToolResult(NOTHING_TO_COACH if isinstance(event, GiveFeedback) else NOT_ANSWERED)]
        if isinstance(event, GiveFeedback):
            return self._feedback(FEEDBACK_SO_FAR, then="answering")
        if isinstance(event, AskFollowUp | FinishAnswer) and self._answer_looks_unfinished():
            self._short_answer_checked = True
            return [ToolResult(STILL_ANSWERING)]
        if self._answer_count() >= self._answer_cap:
            return self._feedback(FEEDBACK_AT_END, then="menu")  # no follow-up is left for this question
        if isinstance(event, FinishAnswer):
            actions = self._save_answer()
            if self._answered_prompts >= self._answer_cap:
                return [*actions, *self._feedback(FEEDBACK_AT_END, then="menu")]
            return [*actions, ToolResult(ANSWER_SAVED)]
        # The model calls ask_follow_up before it speaks the follow-up, so the reply to this result
        # is the follow-up Rails saves (`_interviewer_turn_finished`). The result only acknowledges
        # it: what the model says, including an answer to anything the candidate asked, is its own.
        actions = self._save_answer()
        self._new_prompt("follow_up")
        last = self._answered_prompts + 1 >= self._answer_cap
        return [*actions, self._room_state(), ToolResult(ASK_FOLLOW_UP + (LAST_FOLLOW_UP if last else ""))]

    def _repeat(self) -> str:
        """The current prompt's wording for repeat_question: the prepared question while it is the
        opening, otherwise a note that it is the model's own follow-up (already in its conversation).
        Nothing changes either way."""
        follow_up = self._reporting == "follow_up" if self._phase == "asking" else bool(self._prompt and self._prompt[1])
        if follow_up:
            return REPEAT_FOLLOW_UP
        position = self._question_position or 0
        return "Nothing changed; repeat " + ask_question_instructions(position, self._question(position))

    def _menu_tool(self, event: ToolEvent, *, pressed: bool) -> list[LiveAction]:
        """At the menu only the candidate's choice moves the interview: a button, or the model's
        next_question or retry_question once the candidate has spoken since the choices were offered
        (the model has called them on its own before anyone chose). A choice restarts the idle wait;
        a call refused for want of one does not."""
        if isinstance(event, NextQuestion | RetryQuestion) and not (pressed or self._candidate_spoke_at_menu):
            return [ToolResult(self._named(NOT_CHOSEN))]
        self._menu_since = None
        if isinstance(event, NextQuestion):
            return self._advance()
        if isinstance(event, GiveFeedback):
            if self._own_feedback_at_menu:
                return [ToolResult(self._named(FEEDBACK_ALREADY_GIVEN))]
            return self._feedback(FEEDBACK_AGAIN, then="menu")
        if isinstance(event, RetryQuestion):
            return self._retry(self._named(NO_RETRIES_AT_MENU))
        if isinstance(event, OfferMenu):
            self._candidate_spoke_at_menu = False  # the choices are asked again, so their answer is the choice
            return [ToolResult(self._named(MENU_AGAIN))]
        return [ToolResult(self._named(CHOOSING))]  # also a hint or a repeat: after feedback only these two choices are left

    def _retry(self, refusal: str) -> list[LiveAction]:
        """Restart the whole question: Rails drops its answers, follow-ups and feedback, keeping
        the opening, and the words said since the last save are discarded too."""
        if self._retries >= RETRY_LIMIT:
            return [ToolResult(refusal)]
        self._retries += 1
        self._answered_prompts = 0
        self._unheard_answers = False  # Rails drops the earlier attempt's answers
        self._unrecorded_answers = {prompt: transcript for prompt, transcript in self._unrecorded_answers.items()
                                    if prompt[0] != self._question_position}
        self._new_prompt("opening")
        return [ReportQuestionRetried(self._question_position, self._retries), self._room_state(),
                ToolResult(RETRY.format(question=ask_question_instructions(self._question_position,
                                                                        self._question(self._question_position))))]

    def _feedback(self, instructions: str, *, then: Literal["answering", "menu"]) -> list[LiveAction]:
        """Feedback leading to the menu also offers the choices in the same turn, so the candidate's
        choice is awaited from here on."""
        actions = self._save_answer()
        self._candidate_spoke_at_menu = self._own_feedback_at_menu = False
        if self._unheard_answers:  # never invent (or save) feedback on answers this agent didn't hear
            self._phase, self._menu_since = "menu", None
            return [*actions, self._room_state(), ToolResult(self._named(NO_FEEDBACK_AFTER_RECONNECT))]
        self._phase, self._after_feedback = "feedback", then
        return [*actions, self._room_state(), ToolResult(self._named(instructions))]

    def _advance(self) -> list[LiveAction]:
        position = self._question_position
        actions = [*self._save_answer(), ReportQuestionAdvanced(position)]
        if position + 1 >= self._question_total:
            self._phase = "closing"
            return [*actions, self._room_state(), ToolResult(CLOSING)]
        self._question_position = position + 1
        self._answered_prompts, self._retries, self._unheard_answers = 0, 0, False
        self._new_prompt("opening")
        return [*actions, self._room_state(), ToolResult("Recorded. Now ask " + ask_question_instructions(position + 1, self._question(position + 1)))]

    def _named(self, text: str) -> str:
        """A menu text with its second choice named: "move on", or "finish the interview" at the last question."""
        return with_choices(text, last_question=(self._question_position or 0) + 1 >= self._question_total)

    def _question(self, position: int) -> str:
        """The prepared question at `position`, as the data section the interviewer is given."""
        return self._questions[position] if position < len(self._questions) else ""

    def _finish(self, reason: FinishReason) -> list[LiveAction]:
        heartbeat = self._heartbeat(final=True)
        self._phase = "ended"
        return [heartbeat, ReportFinish(reason, final_sequence=heartbeat.sequence), self._room_state(), EndSession()]

    def _has_answer(self) -> bool:
        return self._phase == "answering" and (bool(self._answer_pieces) or self._saved_answer is not None)

    def _answer_looks_unfinished(self) -> bool:
        """Whether the words heard for the current prompt are too few to be a whole answer, the first
        time the interviewer tries to move past them."""
        if self._short_answer_checked or not self._answer_pieces or self._prompt is None:
            return False
        kind = "opening" if self._prompt[1] is None else "follow_up"
        return len(" ".join(self._answer_pieces).split()) < SHORT_ANSWER_WORDS[kind]

    def _answer_count(self) -> int:
        pending_new = bool(self._answer_pieces) and self._saved_answer is None
        return self._answered_prompts + int(pending_new)

    def _save_answer(self) -> list[LiveAction]:
        """Report the current prompt's answer if Rails doesn't have these exact words yet. Until
        Rails has recorded the prompt (its report was lost and is being resent), the answer waits
        and is reported with the prompt's receipt."""
        transcript = _bounded_answer(" ".join(self._answer_pieces))
        if not transcript or self._prompt is None or transcript == self._saved_answer:
            return []
        if self._saved_answer is None:
            self._answered_prompts += 1
        self._saved_before, self._saved_answer = self._saved_answer, transcript
        if self._unheard_is_current:  # the candidate's new words replace the answer this agent never heard
            self._unheard_answers = self._unheard_is_current = False
        if self._prompt_message_id is None:
            self._unrecorded_answers[self._prompt] = transcript
            return []
        return [ReportAnswerFinished(self._prompt_message_id, transcript)]

    def _new_prompt(self, kind: Literal["opening", "follow_up"]) -> None:
        self._phase, self._reporting = "asking", kind
        self._own_feedback_at_menu = False
        self._ask_again, self._asks_left = False, ASKS_AGAIN
        self._unheard_is_current = False
        self._prompt, self._prompt_message_id, self._answer_pieces, self._saved_answer = None, None, [], None
        self._answering_since, self._nudged, self._short_answer_checked = None, False, False

    def _shown_seconds(self) -> int:
        return max(math.ceil(self._seconds_left), 0)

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
