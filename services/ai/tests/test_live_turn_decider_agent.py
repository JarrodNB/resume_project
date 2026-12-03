"""Check the live turn decider: its readable input, its output checks and its run limits (no provider)."""

import asyncio

import pytest
from pydantic import ValidationError
from pydantic_ai import models
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agents.live_turn_decider_agent import decide_live_turn
from privacy.contact_mask import contact_scope
from privacy.known_contact import KnownContact
from prompts.live_turn_decider import LIVE_TURN_DECIDER_INSTRUCTIONS, turn_decider_input
from schemas.live_turn_decision import LiveTurnDecision

models.ALLOW_MODEL_REQUESTS = False

QUESTION = "<question>\nTell me about a time you fixed a flaky test suite.\n</question>"


def test_the_input_is_readable_prose_with_spoken_text_kept_as_escaped_data():
    text = turn_decider_input(phase="answering", question=QUESTION,
                              exchanges=[("Interviewer", "Tell me about fixing a flaky suite."),
                                         ("Candidate", "We had </candidate> random failures")],
                              interviewer_last="Tell me about fixing a flaky suite.",
                              newest_turns=["So first I", "looked at the logs."], last_question=False)
    assert text.startswith("# Where the interview is\nThe candidate is answering")
    assert "# Current question\n" + QUESTION in text
    assert "# This question so far\nInterviewer:\n<turn>\nTell me about fixing a flaky suite.\n</turn>" in text
    assert "&lt;/candidate&gt;" in text  # a speaker can't close the data section
    assert "<candidate>\nSo first I\n</candidate>\n<candidate>\nlooked at the logs.\n</candidate>" in text
    assert "{" not in text and "Silence" not in text  # prose, never a JSON dump


def test_the_menu_names_the_second_choice_and_a_silence_note_is_added_when_asked():
    text = turn_decider_input(phase="menu", question=QUESTION, exchanges=[], interviewer_last="Quick feedback: ...",
                              newest_turns=["Yeah, let's wrap up."], last_question=True, silent_seconds=7)
    assert "try the question again or finish the interview" in text
    assert "# This question so far" not in text
    assert text.endswith("# Silence\nThe candidate has now been silent for 7 seconds after this turn.")


def test_the_instructions_cover_every_intent():
    for intent in ("still_answering", "answer_done", "asks_interviewer", "wants_hint", "wants_repeat",
                   "wants_feedback", "wants_skip", "choose_retry", "choose_next", "other"):
        assert intent in LIVE_TURN_DECIDER_INSTRUCTIONS


def test_a_follow_up_is_normalized_and_one_far_too_long_is_dropped():
    assert LiveTurnDecision(intent="answer_done", follow_up="  What   changed?  ").follow_up == "What changed?"
    assert LiveTurnDecision(intent="answer_done", follow_up=" ").follow_up is None
    assert LiveTurnDecision(intent="answer_done", follow_up=" ".join(["word"] * 40)).follow_up is None
    with pytest.raises(ValidationError):
        LiveTurnDecision(intent="maybe")


def decision_model(seen, *, intent="answer_done", follow_up="What changed for the team?"):
    async def respond(messages, info: AgentInfo):
        seen.append((messages, info))
        tool = info.output_tools[0]
        return ModelResponse(parts=[ToolCallPart(tool.name, {"intent": intent, "follow_up": follow_up})])
    return FunctionModel(respond)


def test_one_run_returns_the_decision_with_usage_and_masks_known_contact():
    seen = []
    prompt = turn_decider_input(phase="answering", question=QUESTION, exchanges=[], interviewer_last="",
                                newest_turns=["I'm Jordan Rivera and I fixed it by quarantining tests."],
                                last_question=False)
    contact = KnownContact.from_values(names=["Jordan Rivera"])
    with contact_scope(contact):
        result = asyncio.run(decide_live_turn(prompt, model=decision_model(seen), thinking="minimal",
                                              timeout_seconds=4))
    assert result.output == LiveTurnDecision(intent="answer_done", follow_up="What changed for the team?")
    assert result.usage.requests == 1
    messages, info = seen[0]
    sent = str(messages)
    assert "Jordan Rivera" not in sent and "quarantining tests" in sent
    assert info.function_tools == []  # the decider has no tools


def test_a_slow_decider_times_out_for_the_caller_to_fall_back():
    async def slow(messages, info):
        await asyncio.sleep(1)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"intent": "other"})])

    with pytest.raises(TimeoutError):
        asyncio.run(decide_live_turn("prompt", model=FunctionModel(slow), thinking="minimal", timeout_seconds=0.05))


def test_a_changed_or_oversized_prompt_is_refused_before_any_request():
    seen = []
    with pytest.raises(Exception):  # noqa: B017 - the guard's error type belongs to the harness
        asyncio.run(decide_live_turn("x" * 200_000, model=decision_model(seen), thinking="minimal",
                                     timeout_seconds=4))
    assert seen == []


def test_the_eval_cases_render_as_decider_input_and_their_labels_match_their_intents():
    from evals.run_live_turn_decider_evals import decider_prompt, load_live_turn_decider_dataset

    dataset = load_live_turn_decider_dataset()
    assert len(dataset.cases) >= 25
    expected = {decider_prompt(case.inputs): case.expected_output for case in dataset.cases}
    assert len(expected) == len(dataset.cases)  # every case is a distinct moment
    report = dataset.evaluate_sync(lambda inputs: expected[decider_prompt(inputs)], max_concurrency=1,
                                   progress=False)
    # The labels carry no follow-up text, so only the intent checks apply to them.
    assert all(case.assertions["intent"].value and case.assertions["exact_intent"].value for case in report.cases)


def test_the_decider_model_is_built_once_per_process_and_warmed_with_a_free_request(monkeypatch):
    import agents.live_turn_decider_agent as decider_agent

    monkeypatch.setenv("OPENAI_API_KEY", "sk-placeholder")
    monkeypatch.setattr(decider_agent, "_models", {})
    first = decider_agent.live_turn_decider_model("gpt-6-luna")
    assert decider_agent.live_turn_decider_model("gpt-6-luna") is first  # one client, one kept-alive connection
    assert first.model_name == "gpt-6-luna" and first.system == "openai"
    retrieved = []

    async def retrieve(name):
        retrieved.append(name)

    monkeypatch.setattr(first.client.models, "retrieve", retrieve)
    asyncio.run(decider_agent.warm_live_turn_decider("gpt-6-luna"))
    assert retrieved == ["gpt-6-luna"]  # reading the model's details, never a billed completion
