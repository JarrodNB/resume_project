"""Keep text coaching separate from a brief acknowledgement and interviewer response.

Coaching reviews the submitted answer; Rails saves it before explicit progression.
The acknowledgement refers only to the candidate answer and is the only optional speech lead-in.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

CoachingPoint = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SpokenAnswerCoaching(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strengths: list[CoachingPoint] = Field(min_length=1, max_length=3,
        description="Brief specific strengths of the newest submitted answer, grounded in what it says.")
    improvements: list[CoachingPoint] = Field(min_length=1, max_length=3,
        description="Concrete ways to improve this answer to the exact current prompt; correct subject misconceptions when relevant.")
    example_answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)] = Field(
        description="Illustrative better answer to the exact current prompt. Preserve supplied personal facts; use [placeholders] for missing personal details, never invent experience.")


class SpokenInterviewReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    coaching: SpokenAnswerCoaching = Field(description="Text-only coaching shown before the candidate continues. Never include it in spoken acknowledgement or reply.")
    acknowledgement: str | None = Field(default=None, min_length=1, max_length=280,
        description="Optional brief grounded conversational response only when it adds something; null to move directly on. No recap, praise, evaluation, coaching or question.")
    decision: Literal["continue", "advance"] = Field(description="Continue with a follow-up, or request Rails advancement.")
    reply: str | None = Field(default=None, max_length=4000, description="For continue, a short relevant follow-up, or a direct answer to the candidate's question and then a prompt to carry on; null for advance.")

    @model_validator(mode="after")
    def valid_reply(self):
        if self.acknowledgement is not None and not self.acknowledgement.strip():
            raise ValueError("Acknowledgement must not be blank")
        if self.decision == "continue" and (not self.reply or not self.reply.strip()):
            raise ValueError("Continuing requires a nonblank follow-up")
        if self.reply and self.acknowledgement and len(self.acknowledgement) + 2 + len(self.reply) > 4000:
            raise ValueError("Acknowledgement and follow-up exceed the speech text limit")
        if self.decision == "advance" and self.reply is not None:
            raise ValueError("Rails chooses the next question; advance has no reply")
        return self
