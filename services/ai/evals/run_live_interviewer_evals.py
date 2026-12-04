"""Measure whether the model-led live interviewer calls the right tool at a few scripted moments.

Runs the production live agent (live_interviews/agent.py: question tasks, tools, prompts and the
realtime model from live_interviews/settings.py) in text mode, with a recording stand-in for Rails
and the room, once per synthetic case in datasets/live_interviewer_cases.yaml. Each case says what
the candidate says after the first question is asked; the deterministic `ToolChoice` scores the
tools the interviewer called for the last turn. Paid: about eight short text-only realtime sessions,
a few cents at most (the run prints its cost). It checks tool choice only, not how well the
interviewer speaks or coaches.
Run: docker compose run --rm ai-worker python -m evals.run_live_interviewer_evals
`--offline` checks the fixtures and the evaluator without any model call.
"""

import argparse
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import yaml
from pydantic import BaseModel
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext

from prompts.live_interviewer_instructions import LIVE_INTERVIEWER_PROMPT_VERSION

TURN_TIMEOUT_SECONDS = 30


class InterviewCase(BaseModel):
    question: str
    turns: list[str]


class ToolLabels(BaseModel):
    tools: list[str]
    answered: bool | None = None  # what a tool's `answered` argument must say, when the case says
    optional: bool = False  # calling no tool at all is also right


class CaseResult(BaseModel):
    last_turn_tools: list[str]
    answered: bool | None = None  # the `answered` argument of the last turn's last call that has one
    cost_microdollars: int = 0


class ToolChoice(Evaluator[InterviewCase, CaseResult, ToolLabels]):
    def evaluate(self, ctx: EvaluatorContext):
        """The last turn called only allowed tools, and one of them when any is expected (unless the
        case marks calling none as also right); where the case says, the call's `answered` was right."""
        called, allowed = set(ctx.output.last_turn_tools), set(ctx.metadata.tools)
        expected_call = bool(allowed) and not ctx.metadata.optional
        scores = {"tool_choice": called <= allowed and (bool(called) == expected_call or (ctx.metadata.optional
                                                                                          and bool(called)))}
        if ctx.metadata.answered is not None and (called or not ctx.metadata.optional):
            scores["answered"] = ctx.output.answered is ctx.metadata.answered
        return scores


def load_live_interviewer_dataset() -> Dataset[InterviewCase, CaseResult, ToolLabels]:
    rows = yaml.safe_load((Path(__file__).parent / "datasets/live_interviewer_cases.yaml").read_text())
    return Dataset(name="live-interviewer", cases=[
        Case(name=row["name"], inputs=InterviewCase.model_validate(row), metadata=ToolLabels.model_validate(row))
        for row in rows], evaluators=[ToolChoice()])


class _RecordingRails:
    """Rails' live callbacks, answering like Rails and recording nothing but success."""

    def __init__(self, claim):
        self._claim = claim

    async def claim(self, connection_id, *, room_name):
        return self._claim

    async def prompt_asked(self, connection_id, **values):
        return {"message_id": f"{values['kind']}-{values.get('prompt_key')}", "question_position": 0, "revision": 1}

    async def answer_finished(self, connection_id, **values):
        return {"message_id": "answer", "question_position": 0, "accepted_answer_count": 1, "revision": 1}

    async def question_advanced(self, connection_id, **values):
        return {"current_question_position": 1, "revision": 1}

    async def feedback_given(self, connection_id, **values):
        return {"question_position": 0, "revision": 1}

    async def question_retried(self, connection_id, **values):
        return {"question_position": 0, "retry_count": values["retry_number"], "revision": 1}

    async def heartbeat(self, connection_id, **values):
        from live_interviews.client import HeartbeatReply

        return HeartbeatReply(action="continue", session_seconds_left=1_000)

    async def finish(self, connection_id, **values):
        return {"status": "completed", "end_reason": values["reason"], "revision": 1}

    async def aclose(self):
        pass


class _Room:
    name = "eval-room"

    def __init__(self):
        from livekit import rtc

        self.remote_participants = {"candidate": SimpleNamespace(
            identity="candidate", kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD, attributes={})}
        self.local_participant = SimpleNamespace(set_attributes=self._set_attributes,
                                                 register_rpc_method=lambda *_args: None)

    async def _set_attributes(self, _attributes):
        pass

    def on(self, *_args):
        pass


async def run_case(case: InterviewCase) -> CaseResult:
    from livekit.agents import AgentSession
    from livekit.plugins import openai

    from database.live_interview_inputs import LiveInterviewInputs
    from live_interviews.agent import realtime_model_options, run_live_interview
    from live_interviews.client import LiveConnectionClaim
    from live_interviews.settings import REALTIME_MODEL, TRANSCRIPTION_MODEL
    from live_interviews.usage import LiveUsageTotals
    from privacy.known_contact import KnownContact
    from schemas.interview_setup import InterviewSetup

    class TextSession(AgentSession):
        async def start(self, agent, *, room=None, record=False, room_options=None):
            return await super().start(agent)

    claim = LiveConnectionClaim(interview_session_id="eval", live_connection_id="eval", user_id="eval",
                                question_total=3, current_question_position=0, answer_cap=2,
                                session_seconds_left=1_500)
    inputs = LiveInterviewInputs(setup=InterviewSetup(question_count=5, interviewer="daniel"),
                                 questions=(case.question, "What are you looking for in your next role?",
                                            "Why this company?"), contact=KnownContact(),
                                 role={"title": "Software engineer", "responsibilities": ["Build backend services"],
                                       "requirements": ["Python"]})
    options = {key: value for key, value in realtime_model_options("daniel").items()
               if key in ("model", "turn_detection")}
    session = TextSession(llm=openai.realtime.RealtimeModel(**options, modalities=["text"]))
    called: list[tuple[str, str]] = []
    session.on("function_tools_executed",
               lambda event: called.extend((call.name, call.arguments) for call in event.function_calls))
    ctx = SimpleNamespace(job=SimpleNamespace(metadata='{"interview_session_id": "eval", "live_connection_id": "eval"}',
                                              room=SimpleNamespace(name="eval-room")),
                          room=_Room(), add_shutdown_callback=lambda _callback: None,
                          shutdown=lambda reason="": None)

    async def connect():
        return None

    ctx.connect = connect

    def make_session(_persona):
        return session

    try:
        await run_live_interview(ctx, rails=_RecordingRails(claim), read_inputs=lambda **_ids: inputs,
                                 make_session=make_session, tick_seconds=3600, heartbeat_seconds=3600)
        await asyncio.sleep(4)  # the opening question is asked first
        for turn in case.turns:
            called.clear()
            await asyncio.wait_for(session.run(user_input=turn), TURN_TIMEOUT_SECONDS)
            await asyncio.sleep(1)
        totals = LiveUsageTotals.from_model_usage(session.usage.model_usage, realtime_model=REALTIME_MODEL,
                                                  transcription_model=TRANSCRIPTION_MODEL)
        answered = [json.loads(arguments or "{}").get("answered") for _name, arguments in called
                    if "answered" in json.loads(arguments or "{}")]
        return CaseResult(last_turn_tools=sorted({name for name, _arguments in called}),
                          answered=answered[-1] if answered else None, cost_microdollars=totals.cost_microdollars())
    finally:
        await session.aclose()


def run_live_interviewer_evals():
    from evals.telemetry import evaluate_dataset
    from live_interviews.settings import REALTIME_MODEL

    report = evaluate_dataset(load_live_interviewer_dataset, run_case, name="evals.live_interviewer",
                              metadata={"model": f"openai:{REALTIME_MODEL}"}, version=LIVE_INTERVIEWER_PROMPT_VERSION,
                              max_concurrency=2, print_options={"include_input": False, "include_output": True,
                                                                "include_durations": True})
    cost = sum(case.output.cost_microdollars for case in report.cases)
    print(f"Realtime text cost: US${cost / 1_000_000:.4f}")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Check fixtures and the evaluator without model calls")
    if parser.parse_args().offline:
        print("Offline fixture/evaluator checks only; tool choice is unmeasured.")
        dataset = load_live_interviewer_dataset()
        expected = {case.inputs.question: CaseResult(last_turn_tools=case.metadata.tools[:1], answered=case.metadata.answered)
                    for case in dataset.cases}
        dataset.evaluate_sync(lambda inputs: expected[inputs.question], max_concurrency=1).print()
    else:
        run_live_interviewer_evals()
