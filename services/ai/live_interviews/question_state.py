"""Keep the live interview's place and limits, and turn the interviewer's tool calls into Rails reports.

This is plain Python with no LiveKit, model or HTTP code. The interviewer model decides what happens
in the conversation; this module only checks the structure and limits Rails would check too (one
follow-up only after an answer, the answer cap, two retries per question) and builds the reports
for what the model did. It never judges what the candidate meant.

Answers are captured by order alone: every final transcript of a candidate turn that ended while a
prompt was open joins that prompt's answer (the agent stamps each turn with the prompt open when it
ended, so a transcript that arrives after the next step never joins the wrong prompt), and the
answer is saved when the next step happens (a follow-up, feedback, a retry, moving on or ending).
Feedback closes the answer: words said after it until the next prompt are conversation, not part of
the answer. With every step that saves an answer the model says whether the candidate actually
answered (`answered`); if not (they only asked something), nothing heard is saved, so a question
like "can you repeat that?" or "how did I do?" never takes an answer slot. A follow-up becomes the
prompt being answered only once its speech starts, and is saved only once spoken; feedback is
reported only once its speech starts. A question resumed by
a fresh agent after a takeover has answers this agent never heard, so it captures nothing and gives
no feedback or follow-up until the candidate tries the question again. Positions are zero-based,
like Rails'.
"""

from dataclasses import dataclass

from live_interviews.reports import (
    InterviewReport,
    PromptReceipt,
    ReportAnswerFinished,
    ReportFeedbackGiven,
    ReportPromptAsked,
    ReportQuestionAdvanced,
    ReportQuestionRetried,
)
from text_limits import MAX_PROSE_TEXT

FEEDBACK_LIMIT = 1_500  # characters Rails keeps for one question's feedback
ANSWER_LIMIT = MAX_PROSE_TEXT  # characters Rails accepts for one answer or follow-up (TextLimits::PROSE)
RETRY_LIMIT = 2  # retries per question; Rails refuses a third too


class StepRefused(Exception):
    """A tool call Rails would refuse (or that would save something untrue). The message tells the
    model what to do instead; the LiveKit tool turns it into a ToolError."""


@dataclass(frozen=True)
class Resume:
    """Where a fresh agent picks up a question Rails already had in progress (from the claim)."""

    retries: int = 0
    answered: int = 0  # answers Rails has counted for the current question
    unheard: bool = False  # it has answers or a follow-up this agent never heard


def bounded_answer(transcript: str) -> str:
    """Keep the beginning of an answer Rails would refuse as too long, cut between words."""
    if len(transcript) <= ANSWER_LIMIT:
        return transcript
    head = transcript[:ANSWER_LIMIT + 1]
    cut = head.rsplit(" ", 1)[0] if " " in head else head
    return cut[:ANSWER_LIMIT].rstrip()


class LiveQuestionState:
    """The current question's place: its prompts, the answer being heard, and the counts Rails keeps."""

    def __init__(self, *, question_total: int, answer_cap: int, position: int):
        self.question_total, self.answer_cap, self.position = question_total, answer_cap, position
        self.retries = 0  # retries this question used (Rails keeps the count)
        self.answered = 0  # answers Rails counts for this question (the opening's plus follow-ups')
        self.unheard = False  # answers exist that this agent never heard (a takeover)
        self.prompt: PromptReceipt | None = None  # the prompt the candidate is answering now
        self.capturing = False  # new candidate words join the current prompt's answer
        self._pieces: list[str] = []  # the current prompt's answer, one transcript per turn
        self._saved: str | None = None  # what Rails last got for the current prompt
        self.heard_answer = False  # this agent heard an answer in this attempt (feedback has something to coach)
        self._pending_follow_up: PromptReceipt | None = None  # planned, its speech not started yet
        # The prompt (and its saved answer) a follow-up being spoken replaced.
        self._before_follow_up: tuple[PromptReceipt | None, str | None] = (None, None)

    # ----- Starting a question -----

    def start_question(self, position: int, resume: Resume | None = None) -> None:
        """A question starts (a new one, a retried one, or one a fresh agent resumes)."""
        if position != self.position:
            self.retries, self.answered = 0, 0
        self.position = position
        self.heard_answer = False
        self._pieces, self._saved, self._pending_follow_up = [], None, None
        if resume is not None:
            self.retries, self.answered, self.unheard = resume.retries, resume.answered, resume.unheard
        else:
            self.unheard = False
        if self.unheard:  # nothing this agent hears now can be matched to a prompt it asked
            self.prompt, self.capturing = None, False
            return
        self.prompt, self.capturing = PromptReceipt(position, "opening"), True

    def opening_spoken(self, text: str) -> list[InterviewReport]:
        """The opening was spoken (or cut off): report it with the words heard, once."""
        prompt = self.prompt
        if prompt is None or prompt.kind != "opening" or prompt.reported:
            return []
        prompt.reported = True
        return [ReportPromptAsked(prompt, text.strip())]

    # ----- Hearing the candidate -----

    def open_prompt(self) -> PromptReceipt | None:
        """The prompt new candidate words would join now (None while nothing is captured)."""
        return self.prompt if self.capturing else None

    def heard(self, text: str, prompt: PromptReceipt | None) -> bool:
        """A final transcript of a candidate turn that ended while `prompt` was open (`open_prompt`);
        True when it joined that prompt's answer. Words for an earlier prompt are dropped."""
        words = text.strip()
        if not words or not self.capturing or prompt is None or prompt is not self.prompt:
            return False
        self._pieces.append(words)
        return True

    @property
    def answer_heard(self) -> bool:
        """The candidate has answered something this attempt that feedback could coach."""
        return self.heard_answer or bool(self._pieces)

    @property
    def retries_left(self) -> int:
        return max(RETRY_LIMIT - self.retries, 0)

    @property
    def last_question(self) -> bool:
        return self.position + 1 >= self.question_total

    @property
    def follow_ups_left(self) -> int:
        """Follow-ups Rails still allows after the current answer is saved."""
        return max(self.answer_cap - self._count_after_save(), 0)

    # ----- The interviewer's steps -----
    # Each step has a `check_*` the tool runs at once (a refusal goes back to the model) and the step
    # itself, which the agent runs later, in order, once the tool's own response has ended.

    def check_follow_up(self, question: str, *, answered: bool, transcripts_pending: bool = False) -> None:
        """Rails allows a follow-up only once the latest prompt has an answer and while the question
        has fewer answers than the answer cap."""
        text = question.strip()
        if not text or len(text) > ANSWER_LIMIT:
            raise StepRefused(f"Give the follow-up as one spoken question of at most {ANSWER_LIMIT} characters.")
        if self.prompt is None:
            raise StepRefused("You have not heard an answer to this question since the connection was taken "
                              "over, so there is nothing to follow up on. Offer another go at the question or "
                              "moving on.")
        if not answered or (not self._pieces and self._saved is None and not transcripts_pending):
            raise StepRefused("The candidate has not answered the current question yet (asking you something is "
                              "not an answer). Answer what they asked, or let them answer; no follow-up now.")
        if self._count_after_save() + int(transcripts_pending and not self._pieces and self._saved is None) >= \
                self.answer_cap:
            raise StepRefused(f"No follow-ups are left for this question (it allows {self.answer_cap} answer(s) in "
                              "all). Give quick feedback or move on instead.")

    def follow_up(self, question: str, *, answered: bool) -> tuple[list[InterviewReport], PromptReceipt]:
        """Save the current answer and plan a follow-up. The follow-up becomes the prompt the
        candidate is answering only once its speech starts (`follow_up_started`): until then their
        words still join the current answer."""
        self.check_follow_up(question, answered=answered)
        reports = self._save_answer()
        key = f"q{self.position}-r{self.retries}-f{self.answered}"
        receipt = PromptReceipt(self.position, "follow_up", prompt_key=key, planned_text=question.strip())
        self._pending_follow_up = receipt
        return reports, receipt

    def follow_up_started(self, receipt: PromptReceipt) -> list[InterviewReport]:
        """The follow-up's speech started playing: from now on the candidate is answering it. The
        earlier answer (saved again if words joined it meanwhile) is kept to return to if the
        follow-up turns out to have said nothing."""
        if self._pending_follow_up is not receipt:
            return []
        self._pending_follow_up = None
        reports = self._save_answer()
        self._before_follow_up = (self.prompt, self._saved)
        self.prompt, self.capturing, self._pieces, self._saved = receipt, True, [], None
        return reports

    def follow_up_spoken(self, receipt: PromptReceipt, text: str) -> list[InterviewReport]:
        """The follow-up's speech ended: report it with the words actually spoken. If nothing was
        said (cut off at once, or the reply never started), the follow-up never happened and nothing
        is saved: the earlier prompt and its answer stand."""
        words = bounded_answer(text.strip())
        if not words:
            if self._pending_follow_up is receipt:
                self._pending_follow_up = None
            elif self.prompt is receipt and not receipt.reported:
                (self.prompt, self._saved), self.capturing, self._pieces = self._before_follow_up, False, []
            return []
        reports = self.follow_up_started(receipt)
        if self.prompt is not receipt or receipt.reported:
            return reports
        receipt.reported = True
        return [*reports, ReportPromptAsked(receipt, words)]

    def check_feedback(self, strength: str, fix: str, *, answered: bool, transcripts_pending: bool = False) -> None:
        """`transcripts_pending`: the candidate's last turn is still being transcribed, so its words
        may yet be the answer (the step checks again once they have arrived)."""
        if not strength.strip() or not fix.strip():
            raise StepRefused("Give one specific strength and one specific fix.")
        has_answer = self.heard_answer or (answered and (bool(self._pieces) or transcripts_pending))
        if self.unheard and not has_answer:
            raise StepRefused("You did not hear this question's answers (the connection was taken over), so "
                              "there is nothing to coach. Offer another go at the question or moving on.")
        if not has_answer:
            raise StepRefused("The candidate has not answered this question yet, so there is nothing to coach. "
                              "Say so briefly and let them answer.")

    def feedback(self, strength: str, fix: str, *, answered: bool) -> list[InterviewReport]:
        """Save the answer (only when the model says the candidate answered the current prompt;
        otherwise their words, such as "how did I do?", are dropped). The feedback itself is reported
        once it is spoken (`feedback_spoken`)."""
        self.check_feedback(strength, fix, answered=answered)
        if answered:
            return self._save_answer()
        self._pieces = []
        return []

    def feedback_spoken(self, strength: str, fix: str) -> list[InterviewReport]:
        """The feedback's speech started: report it, and close the answer (later words until the next
        prompt are conversation, not part of it)."""
        self.capturing = False
        text = f"{strength.strip()} {fix.strip()}"[:FEEDBACK_LIMIT].rstrip()
        return [ReportFeedbackGiven(self.position, text)]

    def check_retry(self) -> None:
        if self.retries >= RETRY_LIMIT:
            raise StepRefused(f"This question has no retries left ({RETRY_LIMIT} used). Offer to move on instead.")

    def retry(self) -> list[InterviewReport]:
        """Restart the question: Rails drops its answers, follow-ups and feedback and keeps the
        opening, so the words heard since the last save are dropped too."""
        self.check_retry()
        self.retries += 1
        self.answered = 0
        report = ReportQuestionRetried(self.position, self.retries)
        self.prompt, self.capturing, self._pieces, self._saved = None, False, [], None
        self.unheard = False
        return [report]

    def advance(self, *, answered: bool = True) -> list[InterviewReport]:
        """Move past the question, saving what was heard only when the model says the candidate
        answered (Rails marks a question with no saved answer skipped)."""
        reports = [*(self._save_answer() if answered else []), ReportQuestionAdvanced(self.position)]
        self.prompt, self.capturing = None, False
        return reports

    def stop(self, *, answered: bool = True) -> list[InterviewReport]:
        """The interview is ending on this question: save what was heard (unless the model says the
        candidate gave no answer)."""
        reports = self._save_answer() if answered else []
        self.capturing = False
        return reports

    # ----- Saving -----

    def _count_after_save(self) -> int:
        return self.answered + int(bool(self._pieces) and self._saved is None)

    def _save_answer(self) -> list[InterviewReport]:
        """Report the current prompt's answer if Rails doesn't have these exact words yet. An opening
        not reported yet (its speech is still playing) is reported first, so the answer has a prompt."""
        prompt = self.prompt
        transcript = bounded_answer(" ".join(self._pieces))
        if prompt is None or not transcript or transcript == self._saved:
            return []
        reports: list[InterviewReport] = []
        if not prompt.reported:  # an opening, or a follow-up, whose speech is playing but not reported yet
            prompt.reported = True
            reports.append(ReportPromptAsked(prompt, prompt.planned_text))
        if self._saved is None:
            self.answered += 1
        self._saved = transcript
        self.heard_answer = True
        return [*reports, ReportAnswerFinished(prompt, transcript)]
