"""Check that interview preparation does not ask a candidate the same questions again.

Runs the production preparation agent (agents/interview_preparation_agent.py, its prompt, model
and thinking settings) on synthetic careers from datasets/interview_preparation_cases.yaml. Each
case supplies the questions the candidate practised in earlier interviews, usually for other jobs,
and an independent judge scores whether the new plan avoids their themes while still fitting the
role. Paid: a few short preparation runs plus one judge call per case, a few cents in total.
Run: docker compose run --rm ai-worker python -m evals.run_interview_preparation_evals
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, Field
from pydantic_evals import Case, Dataset

from agents.interview_preparation_agent import make_preparer
from evals.interview_eval_reporting import report_interview_evals
from interviews.conversation import system_context
from interviews.settings import InterviewThinkingSettings
from prompts.interview_preparation_instructions import INTERVIEW_PREPARATION_PROMPT_VERSION
from prompts.interview_style import preparation_style
from schemas.interview_preparation import InterviewPreparation, SavedJobInterviewPreparation
from schemas.interview_setup import InterviewSetup
from settings import load_settings

RUBRICS = {
    "recent_theme_avoided": "inputs.recent_questions were already practised by this candidate, often for other jobs. Score 1 when no generated question asks the same core intent or story theme as any recent question, even reworded or reframed for this role (for example, two stories about delivering under a tight deadline are the same theme whether one asks what was simplified or what tradeoff was made). Score 0.5 when one question overlaps a recent theme but clearly asks about a different aspect that the role demands. Score 0 when any question repeats a recent theme in other words, and name it. When recent_questions is empty, score 1.",
    "role_fit": "Every question fits the target role (inputs.job, or the generated fictional role when no job is given) and the candidate's career evidence in inputs.library, at a realistic interview level. Avoiding recent themes must not push questions onto topics the role or library do not support. Questions must not assert unrecorded personal achievements.",
}


class PreparationEvalInput(BaseModel):
    """One synthetic candidate, an optional saved job and the questions they already practised."""

    library: list[str]
    job: dict | None = None
    recent_questions: list[str] = Field(default_factory=list)
    question_count: int = 5
    question_format: str = "mixed"


def preparation_context(case: PreparationEvalInput) -> dict:
    """Shape the case like the context the preparation reader builds from the database."""
    context = {"version": 1, "names": [], "emails": [], "phones": [], "career_focus": None,
               "avoided_questions": [], "recent_questions": case.recent_questions,
               "sources": [{"type": "experiences", "id": f"e{index}", "field": "description", "text": text}
                           for index, text in enumerate(case.library, 1)]}
    if case.job is not None:
        context["job"] = {"id": "job-1", "company": None, "description": None, "requirements": [],
                          "responsibilities": [], "nice_to_haves": [], **case.job}
    return context


def load_interview_preparation_dataset() -> Dataset[PreparationEvalInput, BaseModel, None]:
    rows = yaml.safe_load((Path(__file__).parent / "datasets/interview_preparation_cases.yaml").read_text())
    return Dataset(name="interview-preparation", cases=[
        Case(name=row.pop("name"), inputs=PreparationEvalInput.model_validate(row)) for row in rows])


def run_interview_preparation_evals() -> None:
    settings = load_settings()
    thinking = InterviewThinkingSettings().interview_preparation_thinking

    async def prepare(case: PreparationEvalInput) -> InterviewPreparation | SavedJobInterviewPreparation:
        """Run preparation the way interviews/real.py does, minus Rails and provider accounting."""
        setup = InterviewSetup(question_count=case.question_count, question_format=case.question_format)
        context = preparation_context(case)
        saved_job = "job" in context
        prompt = (f"Prepare exactly {case.question_count} main questions for the saved job in the system context. "
                  "The output role must be null." if saved_job else
                  f"Prepare the fictional role and exactly {case.question_count} main questions from the career "
                  "evidence in the system context.")

        async def guard(ctx, final_prompt):
            return final_prompt == prompt

        agent = make_preparer(guard, system_prompt=system_context(context) + "\n\n" + preparation_style(setup),
                              question_count=case.question_count, question_format=case.question_format,
                              saved_job=saved_job)
        result = await agent.run(prompt, model=settings.interview_preparation_model,
                                 model_settings={"thinking": thinking, "max_tokens": 4096})
        return result.output

    report_interview_evals(load_interview_preparation_dataset(), prepare, "evals.interview_preparation",
                           settings.interview_preparation_model, INTERVIEW_PREPARATION_PROMPT_VERSION,
                           RUBRICS, settings=settings)


if __name__ == "__main__":
    run_interview_preparation_evals()
