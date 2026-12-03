"""Measure how often the live turn decider reads a candidate's spoken turn correctly.

Runs the production decider (model, thinking and time limit from live_interviews/settings.py) once
per synthetic case in datasets/live_turn_decider_cases.yaml and scores the intent with a
deterministic match (an ambiguous case may accept a second intent) and whether a follow-up was
given when a case requires or forbids one. Paid: about 25 small gpt-6-luna calls, well under a cent.
Run: docker compose run --rm ai-worker python -m evals.run_live_turn_decider_evals
`--offline` checks the fixtures and evaluators against their own labels without any model call.
"""

import argparse
from pathlib import Path

import yaml
from pydantic import BaseModel, Field
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext

from prompts.live_turn_decider import LIVE_TURN_DECIDER_PROMPT_VERSION, turn_decider_input
from schemas.live_turn_decision import LiveTurnDecision


class TurnCase(BaseModel):
    phase: str
    question: str
    interviewer_last: str = ""
    newest: list[str]
    exchanges: list[tuple[str, str]] = Field(default_factory=list)
    answer_so_far: str = ""
    last_question: bool = False
    silent_seconds: int | None = None


class TurnLabels(BaseModel):
    also: list[str] = Field(default_factory=list)
    follow_up: bool | None = None


class IntentMatch(Evaluator[TurnCase, LiveTurnDecision, TurnLabels]):
    def evaluate(self, ctx: EvaluatorContext):
        """The expected intent, or one the case also accepts; and the follow-up rule when it has one."""
        scores = {"intent": ctx.output.intent == ctx.expected_output.intent or ctx.output.intent in ctx.metadata.also,
                  "exact_intent": ctx.output.intent == ctx.expected_output.intent}
        if ctx.metadata.follow_up is not None:
            scores["follow_up"] = (ctx.output.follow_up is not None) == ctx.metadata.follow_up
        return scores


def decider_prompt(case: TurnCase) -> str:
    """The decider's input for one case, rendered as the controller renders it."""
    exchanges = list(case.exchanges) or [("Interviewer", case.question)]
    if case.answer_so_far:
        exchanges.append(("Candidate", case.answer_so_far))
    return turn_decider_input(phase=case.phase, question=f"<question>\n{case.question}\n</question>",
                              exchanges=exchanges, interviewer_last=case.interviewer_last, newest_turns=case.newest,
                              last_question=case.last_question, silent_seconds=case.silent_seconds)


def load_live_turn_decider_dataset() -> Dataset[TurnCase, LiveTurnDecision, TurnLabels]:
    rows = yaml.safe_load((Path(__file__).parent / "datasets/live_turn_decider_cases.yaml").read_text())
    return Dataset(name="live-turn-decider", cases=[
        Case(name=row["name"], inputs=TurnCase.model_validate(row),
             expected_output=LiveTurnDecision(intent=row["intent"]), metadata=TurnLabels.model_validate(row))
        for row in rows], evaluators=[IntentMatch()])


async def decide_case(case: TurnCase) -> LiveTurnDecision:
    from agents.live_turn_decider_agent import decide_live_turn, live_turn_decider_model
    from live_interviews.settings import DECIDE_TIMEOUT_SECONDS, DECIDER_MODEL, DECIDER_THINKING

    result = await decide_live_turn(decider_prompt(case), model=live_turn_decider_model(DECIDER_MODEL),
                                    thinking=DECIDER_THINKING, timeout_seconds=DECIDE_TIMEOUT_SECONDS)
    return result.output


def run_live_turn_decider_evals():
    from evals.telemetry import evaluate_dataset
    from live_interviews.settings import DECIDER_MODEL

    return evaluate_dataset(load_live_turn_decider_dataset, decide_case, name="evals.live_turn_decider",
                            metadata={"model": f"openai:{DECIDER_MODEL}"}, version=LIVE_TURN_DECIDER_PROMPT_VERSION,
                            max_concurrency=4, print_options={"include_input": False, "include_output": True,
                                                              "include_durations": True})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Check fixtures and evaluators without model calls")
    if parser.parse_args().offline:
        print("Offline fixture/evaluator checks only; decider quality is unmeasured.")
        dataset = load_live_turn_decider_dataset()
        expected = {decider_prompt(case.inputs): case.expected_output for case in dataset.cases}
        dataset.evaluate_sync(lambda inputs: expected[decider_prompt(inputs)], max_concurrency=1).print()
    else:
        run_live_turn_decider_evals()
