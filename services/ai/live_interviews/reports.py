"""What the live interview agent tells Rails, as plain data the reporter sends in order.

Each report matches one internal `live_connections` callback (see live_interviews/client.py). A
prompt's report carries a `PromptReceipt`: the reporter fills in Rails' message ID once Rails saves
the prompt, and an answer report reads that ID only when it is sent. Reports go out in order, so an
answer always waits behind its prompt; if Rails refused or dropped the prompt, the answer has
nothing to attach to and is dropped too. No LiveKit or HTTP code lives here.
"""

from dataclasses import dataclass
from typing import Literal

PromptKind = Literal["opening", "follow_up"]
FinishReason = Literal["completed", "ended_by_candidate", "idle", "time_limit", "allowance", "disconnected", "failed"]


@dataclass(eq=False)
class PromptReceipt:
    """One prompt the interviewer asked (a question's opening or a follow-up) and, once Rails has
    saved it, its message ID. `refused` is set when Rails refused it for good."""

    question_position: int
    kind: PromptKind
    prompt_key: str | None = None  # a follow-up's name, the same for any agent asking it at that point
    message_id: str | None = None
    refused: bool = False
    reported: bool = False  # its `ReportPromptAsked` was queued
    planned_text: str = ""  # a follow-up's question as the model chose it, used only if it must be saved unspoken


@dataclass(frozen=True)
class ReportPromptAsked:
    """Tell Rails the interviewer asked this prompt. Rails keeps the prepared text for an opening;
    a follow-up saves `text`."""

    receipt: PromptReceipt
    text: str


@dataclass(frozen=True)
class ReportAnswerFinished:
    """Tell Rails the candidate's (latest) answer to a saved prompt."""

    receipt: PromptReceipt
    transcript: str


@dataclass(frozen=True)
class ReportQuestionAdvanced:
    """Tell Rails the interview moved past this question."""

    question_position: int


@dataclass(frozen=True)
class ReportFeedbackGiven:
    """Tell Rails the quick feedback for this question (replaces any earlier feedback)."""

    question_position: int
    text: str


@dataclass(frozen=True)
class ReportQuestionRetried:
    """Tell Rails the candidate restarted this question (`retry_number` 1 or 2)."""

    question_position: int
    retry_number: int


@dataclass(frozen=True)
class SendHeartbeat:
    """Tell Rails the counted seconds since the last heartbeat (the reporter adds provider usage).
    The `final` one is sent just before the finish."""

    sequence: int
    billed_seconds_delta: int
    final: bool = False


@dataclass(frozen=True)
class ReportFinish:
    """Tell Rails the interview is over and why. `final_sequence` names the final heartbeat sent
    just before, so Rails knows all usage was reported."""

    reason: FinishReason
    final_sequence: int | None = None


@dataclass(frozen=True)
class ConnectionEnded:
    """Rails refused a call because this connection or its interview is over: leave at once."""


@dataclass(frozen=True)
class ProgressNotSaved:
    """Rails refused (or failed on) moving past or restarting the question at `question_position`,
    so it stayed where it was. Every later report would be refused, so the interview finishes as
    `failed`."""

    question_position: int


InterviewReport = (ReportPromptAsked | ReportAnswerFinished | ReportQuestionAdvanced | ReportFeedbackGiven
                   | ReportQuestionRetried)
ReporterEvent = ConnectionEnded | ProgressNotSaved
