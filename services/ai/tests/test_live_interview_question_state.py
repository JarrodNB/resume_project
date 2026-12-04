"""Check the live interview's place-keeping: limits Rails enforces and what each step reports."""

import pytest

from live_interviews.question_state import (
    ANSWER_LIMIT,
    LiveQuestionState,
    Resume,
    StepRefused,
    bounded_answer,
)
from live_interviews.reports import ReportAnswerFinished, ReportFeedbackGiven, ReportPromptAsked


def started(answer_cap=3, total=2):
    state = LiveQuestionState(question_total=total, answer_cap=answer_cap, position=0)
    state.start_question(0)
    return state


def spoken_follow_up(state, question, answered=True):
    """Plan a follow-up and have it spoken; returns the planning reports."""
    reports, receipt = state.follow_up(question, answered=answered)
    state.follow_up_spoken(receipt, "So, " + question)
    return reports, receipt


def test_follow_up_keys_name_the_question_retry_and_answers_so_far():
    state = started()
    state.heard("First answer.", state.open_prompt())
    (opening, answer), receipt = state.follow_up("What changed?", answered=True)
    # The opening's speech had not ended yet, so it is reported first: the answer needs its prompt.
    assert isinstance(opening, ReportPromptAsked) and opening.receipt is answer.receipt
    assert isinstance(answer, ReportAnswerFinished) and answer.receipt.kind == "opening"
    # The follow-up becomes the prompt being answered only once its speech starts, and is reported
    # only once spoken, with the words spoken.
    assert receipt.prompt_key == "q0-r0-f1" and state.prompt is not receipt
    assert state.follow_up_started(receipt) == []
    assert state.prompt is receipt and not receipt.reported
    (prompt,) = state.follow_up_spoken(receipt, "So, what changed?")
    assert isinstance(prompt, ReportPromptAsked) and prompt.text == "So, what changed?"
    state.heard("Second answer.", state.open_prompt())
    _reports, second = spoken_follow_up(state, "And then?")
    assert second.prompt_key == "q0-r0-f2"
    state.heard("Third answer.", state.open_prompt())
    with pytest.raises(StepRefused, match="No follow-ups are left"):
        state.follow_up("One more?", answered=True)


def test_words_before_a_follow_up_is_spoken_stay_with_the_answer():
    state = started()
    state.heard("First answer.", state.open_prompt())
    _reports, receipt = state.follow_up("What changed?", answered=True)
    assert state.heard("And one more thing.", state.open_prompt())  # still the opening's answer
    reports = state.follow_up_started(receipt)
    assert reports[-1].transcript == "First answer. And one more thing."


def test_a_follow_up_or_feedback_on_a_question_only_saves_nothing():
    state = started()
    state.heard("How am I doing so far?", state.open_prompt())
    with pytest.raises(StepRefused, match="not answered"):
        state.check_follow_up("What else?", answered=False)
    with pytest.raises(StepRefused, match="nothing to coach"):
        state.feedback("Clear.", "Fix.", answered=False)
    state.heard("I rebuilt the scheduler.", state.open_prompt())
    spoken_follow_up(state, "What changed?")
    state.heard("How did I do?", state.open_prompt())
    assert state.feedback("Clear.", "Add numbers.", answered=False) == []  # the earlier answer is coached
    assert state.answered == 1


def test_feedback_is_reported_once_spoken_and_closes_the_answer():
    state = started()
    state.heard("My answer.", state.open_prompt())
    reports = state.feedback("Clear.", "Add a number.", answered=True)
    assert not any(isinstance(report, ReportFeedbackGiven) for report in reports)
    (spoken,) = state.feedback_spoken("Clear.", "Add a number.")
    assert isinstance(spoken, ReportFeedbackGiven) and spoken.text == "Clear. Add a number."
    assert not state.heard("Move on please.", state.open_prompt())  # after feedback: conversation, not the answer
    _reports, receipt = spoken_follow_up(state, "What was the result?")
    assert receipt.prompt_key == "q0-r0-f1"


def test_a_retry_resets_the_attempt_and_a_new_question_resets_the_counts():
    state = started()
    state.heard("Answer.", state.open_prompt())
    assert [type(report).__name__ for report in state.retry()] == ["ReportQuestionRetried"]
    state.start_question(0)
    assert (state.retries, state.answered, state.answer_heard) == (1, 0, False)
    state.advance()
    state.start_question(1)
    assert (state.retries, state.answered, state.last_question) == (0, 0, True)


def test_a_resumed_question_with_unheard_answers_captures_nothing():
    state = LiveQuestionState(question_total=2, answer_cap=2, position=0)
    state.start_question(0, Resume(retries=1, answered=1, unheard=True))
    assert not state.heard("Some words.", state.open_prompt())
    with pytest.raises(StepRefused, match="taken over"):
        state.feedback("Good.", "Better.", answered=True)
    assert state.advance()[-1].question_position == 0  # moving on still works


def test_a_long_answer_is_cut_between_words_at_rails_limit():
    text = "word " * (ANSWER_LIMIT // 5 + 10)
    cut = bounded_answer(text)
    assert len(cut) <= ANSWER_LIMIT and cut.endswith("word")


def test_words_stamped_with_an_earlier_prompt_never_join_a_newer_one():
    state = started()
    opening = state.open_prompt()
    state.retry()
    state.start_question(0)
    assert not state.heard("Let me try that again.", opening)  # transcribed after the retry
    assert state.heard("My new answer.", state.open_prompt())


def test_a_follow_up_never_spoken_saves_nothing_and_the_earlier_prompt_stays():
    state = started()
    state.heard("My answer.", state.open_prompt())
    _reports, receipt = state.follow_up("What changed?", answered=True)
    state.follow_up_started(receipt)  # it started playing, then was cut off before a word
    assert state.follow_up_spoken(receipt, "") == []
    assert state.prompt is not receipt and state.prompt.kind == "opening"
    assert not state.heard("More words.", state.open_prompt())
    _reports, again = state.follow_up("What changed, then?", answered=True)  # the slot is still free
    assert again.prompt_key == "q0-r0-f1"
