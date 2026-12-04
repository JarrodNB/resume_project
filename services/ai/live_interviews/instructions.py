"""Build the live interviewer's instructions from one interview's saved inputs.

The text combines the practice-interviewer framing, the chosen persona, difficulty and focus
areas, and the fictional role or saved job. The prepared questions are deliberately left out of
those shared instructions: each question runs as its own LiveKit task whose instructions add only
that question (`question_instructions`), so the model can never run ahead to a later one. Every supplied
value is escaped inside a data section and the user's known name, email and phone are replaced
with placeholders, because these instructions go to the speech provider. The result is
readable prose with headings and bullets, never a JSON dump. Career references are not inputs,
so they can never reach the interviewer.
"""

from database.live_interview_inputs import LiveInterviewInputs
from interviews.conversation import ContextLimitExceeded, data_block, format_role, format_saved_job
from privacy.contact_mask import contact_scope, mask_outbound
from prompts.interview_style import live_style
from prompts.live_interviewer_instructions import JOB_UNAVAILABLE, LIVE_INTERVIEWER_INSTRUCTIONS
from prompts.live_interviewer_turns import question_section
from text_limits import MAX_PROMPT_TEXT


def live_question_blocks(inputs: LiveInterviewInputs) -> tuple[str, ...]:
    """Each prepared question, in order, as an escaped data section with contact masked, for each
    question task's instructions."""
    with contact_scope(inputs.contact):
        return tuple(data_block("question", question) for question in inputs.questions)


def build_live_instructions(inputs: LiveInterviewInputs) -> str:
    """Return the full realtime-session instructions for this interview.

    Raises ContextLimitExceeded when the assembled text is too long to send.
    """
    with contact_scope(inputs.contact):
        sections = [LIVE_INTERVIEWER_INSTRUCTIONS, live_style(inputs.setup)]
        if inputs.job is not None:
            sections.append(format_saved_job({"job": inputs.job}))
        elif inputs.job_deleted:
            sections.append(JOB_UNAVAILABLE)
        elif inputs.role:
            sections.append(format_role(inputs.role))
        text = mask_outbound("\n\n".join(sections))
    if len(text) > MAX_PROMPT_TEXT:
        raise ContextLimitExceeded("Live interview instructions exceed the prompt limit")
    return text


def question_instructions(base: str, *, questions: tuple[str, ...], position: int, total: int, answer_cap: int,
                          retries_left: int) -> str:
    """One question task's instructions: the shared interview instructions plus only this question
    (already an escaped, masked data block) and its limits.

    Raises ContextLimitExceeded when the assembled text is too long to send."""
    text = base + "\n\n" + question_section(position=position, total=total, question=questions[position],
                                            answer_cap=answer_cap, retries_left=retries_left)
    if len(text) > MAX_PROMPT_TEXT:
        raise ContextLimitExceeded("Live question instructions exceed the prompt limit")
    return text
