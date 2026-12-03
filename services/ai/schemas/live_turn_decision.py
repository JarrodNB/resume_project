"""What the live interview's turn decider says the candidate meant by their newest turn.

The live interview controller reads this after each candidate turn and decides the next step in
code: wait, answer the candidate's question, give a hint, ask a follow-up, give feedback, or carry
out a menu choice. The decider never speaks to the candidate and never saves anything itself.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

LiveTurnIntent = Literal[
    "still_answering", "answer_done", "asks_interviewer", "wants_hint", "wants_repeat", "wants_feedback",
    "wants_skip", "choose_retry", "choose_next", "other",
]

FOLLOW_UP_MAX_WORDS = 25


class LiveTurnDecision(BaseModel):
    intent: LiveTurnIntent = Field(description=(
        "What the candidate meant by their newest turn. still_answering: they paused or the answer is "
        "unfinished. answer_done: they finished answering the current prompt. asks_interviewer: they asked "
        "the interviewer something, such as what a term means, what is wanted, or for an example. wants_hint: "
        "they asked for a hint or a nudge. wants_repeat: they asked to hear the question again. "
        "wants_feedback: they asked how they did. wants_skip: they want to skip or stop this question. "
        "choose_retry: at the choice after feedback, they want to try the question again. choose_next: at the "
        "choice after feedback, they want to move on (or finish the interview). other: anything else, such as "
        "small talk or noise."))
    follow_up: str | None = Field(default=None, max_length=300, description=(
        "Only with answer_done, and only when a short follow-up question about what they just said would help "
        f"them go deeper: that follow-up, at most {FOLLOW_UP_MAX_WORDS} words. Otherwise null."))

    @field_validator("follow_up")
    @classmethod
    def short_follow_up(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        # A follow-up far over the asked-for length is dropped rather than refused: the decision
        # itself still counts, and a retry would cost the candidate another second of silence.
        if not value or len(value.split()) > FOLLOW_UP_MAX_WORDS + 5:
            return None
        return value
