"""Check the demo guide eval without a provider: its labels, evaluators, judge input and case runner.

The labels must score full marks against a guide that does exactly what they ask, and deliberate
mistakes (a page off the allowlist, a highlight not on screen, a backwards stop, a forbidden call)
must lose marks. The case runner is driven with the scripted model from tests/demo_guide_fakes.py in
place of the answer model, so this proves the wiring only, never how well the real model guides.
"""

import asyncio
from types import SimpleNamespace

import pytest

from evals import run_demo_guide_evals as runner_module
from evals.demo_guide_evaluators import (
    GuideAnswerJudge,
    GuideLabels,
    GuideResult,
    GuideToolChoice,
    JudgeCosts,
    ToolCall,
    judge_rubrics,
    offline_result,
    render_guide_judge_input,
)
from evals.run_demo_guide_evals import (
    EvalBrowser,
    canned_judge_model,
    load_demo_guide_dataset,
    run_case,
)
from prompts.demo_guide_instructions import DEMO_GUIDE_INSTRUCTIONS
from tests.demo_guide_fakes import Call, Say, ScriptedGuideLLM


def _scores(labels, calls):
    return GuideToolChoice().evaluate(SimpleNamespace(metadata=labels, output=GuideResult(calls=calls)))


def test_every_case_scores_full_marks_against_its_own_labels():
    dataset = load_demo_guide_dataset()
    assert 12 <= len(dataset.cases) <= 20
    for case in dataset.cases:
        assert all(_scores(case.metadata, offline_result(case.metadata).calls).values()), case.name


def test_mistakes_lose_marks():
    labels = GuideLabels.model_validate({"expect": [{"tool": "highlight", "anchor": "resume-start-writing"}],
                                         "forbid": [{"tool": "next_stop"}]})
    shown = ToolCall(name="highlight", arguments={"anchor": "resume-start-writing"}, succeeded=True)
    not_on_screen = ToolCall(name="highlight", arguments={"anchor": "resume-start-writing"}, succeeded=False)
    assert all(_scores(labels, [shown]).values())
    scores = _scores(labels, [not_on_screen])
    assert not scores["expected_calls"] and not scores["highlight_on_page"]
    off_list = ToolCall(name="go_to", arguments={"page": "settings"}, error=True)
    assert not _scores(labels, [shown, off_list])["go_to_allowed"]
    backwards = ToolCall(name="next_stop", arguments={"skip_to": "library"}, error=True)
    scores = _scores(labels, [shown, backwards])
    assert not scores["stop_order"] and not scores["forbidden_calls"]


def test_labels_reject_names_outside_the_contract():
    with pytest.raises(ValueError):
        GuideLabels.model_validate({"expect": [{"tool": "go_to", "page": "settings"}]})
    with pytest.raises(ValueError):
        GuideLabels.model_validate({"expect": [{"tool": "start_writing"}]})


def test_judge_input_is_labelled_text_with_the_fact_sheet():
    case = next(case for case in load_demo_guide_dataset().cases if case.name == "answer_price")
    result = GuideResult(said="I don't have pricing to share.",
                         calls=[ToolCall(name="highlight", arguments={"anchor": "nav-jobs"}, succeeded=True)])
    text = render_guide_judge_input(judge_rubrics(case.metadata), case.inputs, result)
    assert DEMO_GUIDE_INSTRUCTIONS in text and "How much does Careerdrafter cost?" in text
    assert "- highlight (anchor nav-jobs): worked" in text and "{" not in text.replace(DEMO_GUIDE_INSTRUCTIONS, "")


def test_judge_scores_each_rubric_once_on_a_canned_model():
    case = next(case for case in load_demo_guide_dataset().cases if case.name == "answer_price")
    costs = JudgeCosts()
    judge = GuideAnswerJudge(model=canned_judge_model(), model_name="offline", timeout_seconds=10, costs=costs)
    ctx = SimpleNamespace(inputs=case.inputs, metadata=case.metadata, output=GuideResult(said="No prices."))
    scores = asyncio.run(judge.evaluate(ctx))
    assert set(scores) == set(judge_rubrics(case.metadata)) and costs.unpriced_calls == 1
    unjudged = SimpleNamespace(inputs=case.inputs, metadata=GuideLabels(), output=GuideResult())
    assert asyncio.run(judge.evaluate(unjudged)) == {}


def test_a_priced_judge_adds_its_cost():
    case = next(case for case in load_demo_guide_dataset().cases if case.name == "answer_price")
    costs = JudgeCosts()
    judge = GuideAnswerJudge(model=canned_judge_model(), model_name="openai:gpt-6.1-sol", timeout_seconds=10,
                             costs=costs)
    ctx = SimpleNamespace(inputs=case.inputs, metadata=case.metadata, output=GuideResult(said="No prices."))
    asyncio.run(judge.evaluate(ctx))
    assert costs.microdollars > 0 and costs.unpriced_calls == 0


def test_browser_shows_only_the_current_pages_parts():
    browser = EvalBrowser()
    browser.screen = SimpleNamespace(page="job_resume_write", job_title="Senior Data Analyst", resume="none",
                                     interview="none")
    assert "resume-start-writing" in browser.anchors_on_screen() and "resume-draft" not in browser.anchors_on_screen()
    browser.screen.resume = "ready"
    assert "resume-draft" in browser.anchors_on_screen() and "resume-start-writing" not in browser.anchors_on_screen()
    assert '"Senior Data Analyst"' in browser.describe() and "ready to review" in browser.describe()


def test_case_runner_drives_the_production_guide(monkeypatch):
    """A scripted model stands in for the answer model for the scored visitor line (the opening is a fixed
    line, so no model says it)."""
    model = ScriptedGuideLLM()
    model.plan.extend([Call("highlight", {"anchor": "job-resume-tab"}),
                       Call("go_to", {"page": "library"}), Say("Here's the career library again.")])
    monkeypatch.setattr("demo_guide.worker.guide_answer_model", lambda: model)
    monkeypatch.setattr(runner_module, "QUIET_SECONDS", 0.2)
    case = next(case for case in load_demo_guide_dataset().cases
                if case.name == "going_back_opens_page_without_moving_the_stop")
    result = asyncio.run(run_case(case.inputs))
    assert [call.name for call in result.calls] == ["highlight", "go_to"]
    assert all(call.succeeded for call in result.calls)
    assert "career library" in result.said and result.stop_after == case.inputs.stop
    assert all(_scores(case.metadata, result.calls).values())
