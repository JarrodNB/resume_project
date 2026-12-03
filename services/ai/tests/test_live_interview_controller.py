"""Drive the live interview controller through its event -> actions interface (no LiveKit).

The tests play the adapter's part: they hand the controller the interviewer's turns (tagged with
the purpose the controller asked for), the candidate's transcripts, the turn decider's answers
and the clock, and check what it reports, says and publishes.
"""

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from live_interviews.controller import (
    AnswerNotSaved,
    CandidateJoined,
    CandidateLeft,
    CandidateTurnFinished,
    ChoiceIgnored,
    ClosingSpoken,
    ConnectionEnded,
    DecideTurn,
    EndRequested,
    EndSession,
    ForgetEarlierTurns,
    GenerateReply,
    HeartbeatDue,
    HeartbeatReplied,
    InterviewerTurnFinished,
    InterviewerTurnStarted,
    LiveInterviewController,
    MenuChoice,
    ProgressNotSaved,
    PromptNotSaved,
    PromptRecorded,
    PublishRoomState,
    ReportAnswerFinished,
    ReportFeedbackGiven,
    ReportFinish,
    ReportPromptAsked,
    ReportQuestionAdvanced,
    ReportQuestionRetried,
    RequestDiscarded,
    SendHeartbeat,
    SessionClosed,
    SpeakingChanged,
    Started,
    Tick,
    TurnDecided,
    asks_the_interviewer,
    is_candidate_speech,
    request_only,
)
from prompts.live_interviewer_turns import (
    ANSWER_QUESTION,
    ANSWER_QUESTION_AT_MENU,
    ANSWER_QUESTION_FIRST,
    CHECK_IN,
    CHOOSING,
    HINT,
    NO_FEEDBACK_AFTER_RECONNECT,
    NOTHING_TO_COACH,
    REPEAT_FOLLOW_UP,
    with_choices,
)
from schemas.live_turn_decision import LiveTurnDecision


class RoomController(LiveInterviewController):
    """The controller plus what the browser shows: the counter of the last room state published,
    which a room button press echoes back."""

    shown_seq = 0

    def handle(self, event):
        actions = super().handle(event)
        for action in actions:
            if isinstance(action, PublishRoomState):
                self.shown_seq = action.state_seq
        return actions


@dataclass(frozen=True)
class Shown:
    """A published room state as the browser shows it. Equal to a `PublishRoomState` with any
    `state_seq`: the counter has its own tests, so other tests do not pin its value."""

    question_position: int
    question_total: int
    phase: str
    seconds_left: int
    menu_offered: bool = False
    time_warning: bool = False
    answer_heard: bool | None = None  # None: not checked (it has its own tests)

    def __eq__(self, other):
        if not isinstance(other, PublishRoomState):
            return NotImplemented
        skipped = {"state_seq"} | ({"answer_heard"} if self.answer_heard is None else set())
        mine = {key: value for key, value in vars(self).items() if key not in skipped}
        return mine == {key: value for key, value in vars(other).items() if key not in skipped}


def started_controller(position=0, total=5, answer_cap=2):
    controller = RoomController()
    actions = controller.handle(Started(question_position=position, question_total=total, answer_cap=answer_cap,
                                         session_seconds_left=1_500,
                                         questions=tuple(f"<question>\nPrepared question {number}?\n</question>"
                                                         for number in range(1, total + 1))))
    return controller, actions


def opening(controller, position=0, text="Tell me about a project.", message_id=None):
    """The interviewer asks the current question and Rails saves it."""
    controller.handle(InterviewerTurnFinished(text=text, purpose="prompt_opening", item_id=f"item-q{position}"))
    assert controller.handle(PromptRecorded(question_position=position, message_id=message_id or f"opening-{position}")) == []


def follow_up_spoken(controller, text="What changed for the team?", key="q0-r0-f1", message_id="follow-1", position=0):
    actions = controller.handle(InterviewerTurnFinished(text=text, purpose="prompt_follow_up"))
    controller.handle(PromptRecorded(question_position=position, message_id=message_id, prompt_key=key))
    return actions


def decision_of(actions):
    decisions = [action for action in actions if isinstance(action, DecideTurn)]
    assert len(decisions) == 1, actions
    return decisions[0]


def decide(controller, actions, intent, follow_up=None):
    """The turn decider answers the decision `actions` asked for."""
    return controller.handle(TurnDecided(decision_of(actions).decision_id,
                                         LiveTurnDecision(intent=intent, follow_up=follow_up)))


def turn(controller, text, intent, follow_up=None):
    """The candidate says `text` and the decider judges it `intent`."""
    return decide(controller, controller.handle(CandidateTurnFinished(text=text)), intent, follow_up)


def replies(actions):
    return [action for action in actions if isinstance(action, GenerateReply)]


def reply(actions):
    said = replies(actions)
    assert len(said) == 1, actions
    return said[0]


def reports(actions):
    kinds = (ReportPromptAsked, ReportAnswerFinished, ReportFeedbackGiven, ReportQuestionAdvanced,
             ReportQuestionRetried, ReportFinish)
    return [action for action in actions if isinstance(action, kinds)]


def spoken(actions):
    """Leave out the clock's room-state updates."""
    return [action for action in actions if not isinstance(action, PublishRoomState)]


def finishes_with(actions, reason):
    return [action for action in actions if isinstance(action, ReportFinish)] == [ReportFinish(reason, final_sequence=1)]


def menu_controller(position=0, total=5, answer_cap=2):
    """A controller whose current question was answered, given feedback and is now at the menu."""
    controller, _ = started_controller(position=position, total=total, answer_cap=answer_cap)
    opening(controller, position=position)
    turn(controller, "My answer.", "answer_done")
    controller.handle(InterviewerTurnFinished(text="Quick feedback: clear example. Lead with the result.",
                                              purpose="feedback"))
    assert controller._phase == "menu"
    return controller


def click(controller, option):
    """Press a room button the browser shows now."""
    return controller.handle(MenuChoice(option, state_seq=controller.shown_seq))


# ----- Starting and asking -----


def test_start_publishes_progress_and_asks_for_a_greeting_and_the_current_question():
    _controller, actions = started_controller()
    assert actions[0] == Shown(seconds_left=1_500, question_position=0, question_total=5, phase="asking")
    assert len(actions) == 2
    assert actions[1].purpose == "prompt_opening"
    assert "greet" in actions[1].instructions.lower() and "question 1" in actions[1].instructions.lower()
    assert "Prepared question 1?" in actions[1].instructions and "Prepared question 2?" not in actions[1].instructions


def test_start_asks_the_question_rails_says_is_current():
    _controller, actions = started_controller(position=2, total=8)
    assert actions[0] == Shown(seconds_left=1_500, question_position=2, question_total=8, phase="asking")
    assert "question 3" in actions[1].instructions.lower()


def test_only_the_turn_asked_for_as_the_prompt_is_reported_and_only_once():
    controller, _ = started_controller()
    spoken_text = "Hi, I'm glad you're here. Tell me about a project you're proud of."
    assert controller.handle(InterviewerTurnFinished(text="Hello there.", purpose="chatter")) == []
    assert controller.handle(InterviewerTurnFinished(text="Unknown turn.")) == []
    assert controller.handle(InterviewerTurnFinished(text=f"  {spoken_text} ", purpose="prompt_opening",
                                                     item_id="item-1")) == [
        ReportPromptAsked(question_position=0, kind="opening", text=spoken_text),
        ForgetEarlierTurns("item-1"),
        Shown(seconds_left=1_500, question_position=0, question_total=5, phase="answering"),
    ]
    assert controller.handle(InterviewerTurnFinished(text="Take your time.", purpose="prompt_opening")) == []


def test_turns_before_start_are_ignored_and_a_repeated_start_does_not_greet_twice():
    controller = RoomController()
    assert controller.handle(InterviewerTurnFinished(text="Hello", purpose="prompt_opening")) == []
    assert controller.handle(CandidateTurnFinished(text="Hi there, I am ready.")) == []
    controller, _ = started_controller()
    assert controller.handle(Started(question_position=0, question_total=5, answer_cap=2, session_seconds_left=1_500)) == []


def test_the_controller_loads_without_livekit_openai_or_http_clients():
    probe = ("import sys, live_interviews.controller; "
             "print(sorted(m for m in ('livekit', 'openai', 'httpx', 'aiohttp', 'pydantic_ai') if m in sys.modules))")
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True,
                            cwd=Path(__file__).resolve().parents[1])
    assert result.stdout.strip() == "[]"


def test_a_cut_off_question_is_asked_again_a_bounded_number_of_times_then_the_words_heard_stand():
    controller, _ = started_controller()
    for _ in range(2):
        actions = controller.handle(InterviewerTurnFinished(text="Tell me about", purpose="prompt_opening",
                                                            interrupted=True))
        again = reply(actions)  # the candidate's cut-in was echo, so nothing waits on a decision
        assert again.purpose == "prompt_opening" and "question 1" in again.instructions.lower()
    actions = controller.handle(InterviewerTurnFinished(text="Tell me about a project", purpose="prompt_opening",
                                                        interrupted=True))
    assert actions[0] == ReportPromptAsked(question_position=0, kind="opening", text="Tell me about a project")


def test_a_question_never_spoken_with_words_is_asked_again_and_a_cut_off_follow_up_stays_a_follow_up():
    controller, _ = started_controller()
    assert reply(controller.handle(InterviewerTurnFinished(text="", purpose="prompt_opening"))).purpose == "prompt_opening"
    opening(controller)
    turn(controller, "I rebuilt the scheduler.", "answer_done", follow_up="What changed?")
    again = reply(controller.handle(InterviewerTurnFinished(text="What", purpose="prompt_follow_up", interrupted=True)))
    assert again.purpose == "prompt_follow_up" and "follow-up" in again.instructions


# ----- Deciding what the candidate meant -----


def test_each_candidate_turn_asks_the_decider_with_readable_context_and_a_pause_gets_no_reply():
    controller, _ = started_controller()
    opening(controller)
    actions = controller.handle(CandidateTurnFinished(text="So at my last job I"))
    decision = decision_of(actions)
    assert "# Where the interview is\nThe candidate is answering" in decision.context_text
    assert "Prepared question 1?" in decision.context_text
    assert "Interviewer:\n<turn>\nTell me about a project.\n</turn>" in decision.context_text
    assert "<candidate>\nSo at my last job I\n</candidate>" in decision.context_text
    assert replies(decide(controller, actions, "still_answering")) == []
    actions = controller.handle(CandidateTurnFinished(text="rebuilt the lab scheduler."))
    context = decision_of(actions).context_text
    assert "Candidate:\n<turn>\nSo at my last job I\n</turn>" in context  # the answer so far
    done = decide(controller, actions, "answer_done")
    assert reports(done)[0] == ReportAnswerFinished(prompt_message_id="opening-0",
                                                    transcript="So at my last job I rebuilt the lab scheduler.")


def test_noise_and_echo_never_ask_the_decider():
    controller, _ = started_controller()
    opening(controller)
    assert controller.handle(CandidateTurnFinished(text="  ...  ")) == []
    assert controller.handle(CandidateTurnFinished(text="Thank you.", seconds_after_interviewer=0.4)) == []
    assert decision_of(controller.handle(CandidateTurnFinished(text="Yes.", seconds_after_interviewer=2.0)))


def test_the_decision_waits_until_the_candidate_is_quiet_and_every_transcript_is_in():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(SpeakingChanged("candidate", True))
    controller.handle(SpeakingChanged("candidate", False))
    controller.handle(SpeakingChanged("candidate", True))
    controller.handle(SpeakingChanged("candidate", False))  # two turns ended, two transcripts owed
    assert controller.handle(CandidateTurnFinished(text="First part.")) == [
        Shown(seconds_left=1_500, question_position=0, question_total=5, phase="answering", answer_heard=True)]
    controller.handle(SpeakingChanged("candidate", True))  # speaking again
    assert controller.handle(CandidateTurnFinished(text="Second part.")) == []
    actions = controller.handle(SpeakingChanged("candidate", False))
    assert not any(isinstance(action, DecideTurn) for action in actions)  # a third transcript is coming
    actions = controller.handle(CandidateTurnFinished(text="Third part."))
    assert "<candidate>\nFirst part.\n</candidate>\n<candidate>\nSecond part.\n</candidate>" in decision_of(actions).context_text


def test_a_stale_or_superseded_decision_is_ignored():
    controller, _ = started_controller()
    opening(controller)
    first = controller.handle(CandidateTurnFinished(text="I rebuilt the scheduler."))
    second = controller.handle(CandidateTurnFinished(text="It halved missed runs."))
    assert decision_of(first).decision_id != decision_of(second).decision_id
    assert decide(controller, first, "answer_done") == []  # a newer turn is being decided
    assert reports(decide(controller, second, "answer_done"))[0].transcript == "I rebuilt the scheduler. It halved missed runs."
    assert decide(controller, second, "answer_done") == []  # answered once already


def test_a_decision_for_a_moved_on_interview_is_ignored():
    controller, _ = started_controller()
    opening(controller)
    pending = controller.handle(CandidateTurnFinished(text="I rebuilt the scheduler."))
    click(controller, "feedback")  # the press moves the interview before the decision comes back
    assert decide(controller, pending, "answer_done", follow_up="Why?") == []


# ----- Follow-ups, the cap and feedback -----


def test_a_finished_answer_with_a_follow_up_saves_it_and_asks_the_follow_up_which_is_saved_as_spoken():
    controller, _ = started_controller()
    opening(controller)
    actions = turn(controller, "I rebuilt the scheduler.", "answer_done", follow_up="What changed for the team?")
    assert actions[:2] == [ReportAnswerFinished(prompt_message_id="opening-0", transcript="I rebuilt the scheduler."),
                           Shown(seconds_left=1_500, question_position=0, question_total=5, phase="asking")]
    asked = reply(actions)
    assert asked.purpose == "prompt_follow_up" and "What changed for the team?" in asked.instructions
    assert follow_up_spoken(controller, "Nice. What changed for the team?") == [
        ReportPromptAsked(question_position=0, kind="follow_up", text="Nice. What changed for the team?",
                          prompt_key="q0-r0-f1"),
        Shown(seconds_left=1_500, question_position=0, question_total=5, phase="answering"),
    ]
    actions = turn(controller, "Fewer failed runs.", "answer_done", follow_up="Anything else?")
    # The cap of 2 is reached, so the follow-up is not asked: the question goes to feedback.
    assert reports(actions) == [ReportAnswerFinished(prompt_message_id="follow-1", transcript="Fewer failed runs.")]
    feedback = reply(actions)
    assert feedback.purpose == "feedback" and "Quick feedback:" in feedback.instructions
    assert "try the question again or move on" in feedback.instructions


def test_a_finished_answer_without_a_follow_up_goes_to_feedback_then_the_menu_with_no_extra_turn():
    controller, _ = started_controller()
    opening(controller)
    actions = turn(controller, "My answer.", "answer_done")
    assert reply(actions).purpose == "feedback"
    assert actions[1] == Shown(seconds_left=1_500, question_position=0, question_total=5, phase="feedback")
    actions = controller.handle(InterviewerTurnFinished(text="Quick feedback: clear. Again or move on?", purpose="feedback"))
    assert actions == [ReportFeedbackGiven(question_position=0, text="Quick feedback: clear. Again or move on?"),
                       Shown(seconds_left=1_500, question_position=0, question_total=5, phase="menu", menu_offered=True)]


def test_long_feedback_is_cut_to_the_rails_limit():
    from live_interviews.controller import FEEDBACK_LIMIT

    assert FEEDBACK_LIMIT == 1_500
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "My answer.", "answer_done")
    text = "Quick feedback: " + "clear example and a strong result. " * 80
    report = controller.handle(InterviewerTurnFinished(text=text, purpose="feedback"))[0]
    assert 1_400 < len(report.text) <= FEEDBACK_LIMIT and text.startswith(report.text)


def test_a_long_answer_is_cut_at_a_word_to_the_rails_limit():
    from live_interviews.controller import ANSWER_LIMIT

    assert ANSWER_LIMIT == 4_000
    controller, _ = started_controller()
    opening(controller)
    words = " ".join(f"word{index}" for index in range(1_000))
    turn(controller, words, "still_answering")
    report = reports(turn(controller, "the end", "answer_done"))[0]
    assert len(report.transcript) <= ANSWER_LIMIT and words.startswith(report.transcript)
    assert words[len(report.transcript)] == " " and len(report.transcript) > ANSWER_LIMIT - 20


# ----- The candidate's own questions, at any point -----


def test_a_question_while_answering_is_answered_and_never_uses_up_a_follow_up_or_joins_the_answer():
    """With a cap of 2: answer, ask, answer, ask again, answer... the follow-up is still allowed."""
    controller, _ = started_controller(answer_cap=2)
    opening(controller)
    turn(controller, "I led the migration to the new queue.", "still_answering")
    actions = turn(controller, "What do you mean by impact?", "asks_interviewer")
    assert reply(actions) == GenerateReply(ANSWER_QUESTION, "chatter")
    assert reports(actions) == []
    assert controller.handle(InterviewerTurnFinished(text="Impact means what changed.", purpose="chatter")) == []
    turn(controller, "It cut failures by half.", "still_answering")
    turn(controller, "Should I include numbers?", "asks_interviewer")
    controller.handle(InterviewerTurnFinished(text="Yes, numbers help.", purpose="chatter"))
    actions = turn(controller, "About forty percent fewer pages.", "answer_done", follow_up="How did you measure it?")
    assert reports(actions) == [ReportAnswerFinished(
        prompt_message_id="opening-0",
        transcript="I led the migration to the new queue. It cut failures by half. About forty percent fewer pages.")]
    assert reply(actions).purpose == "prompt_follow_up"  # the cap still allows the follow-up
    assert follow_up_spoken(controller)[0].prompt_key == "q0-r0-f1"


def test_a_question_before_answering_is_not_part_of_the_answer_but_a_mixed_turn_is_kept_whole():
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "Can you tell me more about the role?", "asks_interviewer")
    turn(controller, "Do you mean at work? At FinSync I rebuilt billing.", "asks_interviewer")
    actions = turn(controller, "That's it.", "answer_done")
    assert reports(actions)[0].transcript == "Do you mean at work? At FinSync I rebuilt billing. That's it."


def test_a_question_at_the_menu_is_answered_with_the_choice_asked_again_and_nothing_moves():
    controller = menu_controller()
    actions = turn(controller, "What would a stronger result sound like?", "asks_interviewer")
    assert reply(actions) == GenerateReply(with_choices(ANSWER_QUESTION_AT_MENU, last_question=False), "chatter")
    assert reports(actions) == [] and controller._phase == "menu"
    assert controller.handle(InterviewerTurnFinished(text="Lead with the number. Again or move on?",
                                                     purpose="chatter")) == []
    assert reports(turn(controller, "Okay, let's move on.", "choose_next"))[0] == ReportQuestionAdvanced(0)


def test_a_question_that_cuts_off_the_feedback_is_answered_then_the_feedback_is_given_again_and_saved_once():
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "My answer.", "answer_done")
    controller.handle(SpeakingChanged("candidate", True))
    assert controller.handle(InterviewerTurnFinished(text="Quick feedback: clear", purpose="feedback",
                                                     interrupted=True)) == []
    controller.handle(SpeakingChanged("candidate", False))
    actions = turn(controller, "Sorry, what do you mean by structure?", "asks_interviewer")
    assert reply(actions) == GenerateReply(ANSWER_QUESTION_FIRST, "chatter") and reports(actions) == []
    actions = controller.handle(InterviewerTurnFinished(text="I mean the order of your story.", purpose="chatter"))
    again = reply(actions)
    # It picks up where it was cut off rather than starting the feedback over.
    assert again.purpose == "feedback" and "pick up where you left off" in again.instructions
    assert "Quick feedback:" not in again.instructions and reports(actions) == []
    actions = controller.handle(InterviewerTurnFinished(text="and lead with the result. Again or move on?",
                                                        purpose="feedback"))
    assert reports(actions) == [ReportFeedbackGiven(
        question_position=0, text="Quick feedback: clear and lead with the result. Again or move on?")]


def test_a_choice_that_cuts_off_the_feedback_is_carried_out():
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "My answer.", "answer_done")
    controller.handle(InterviewerTurnFinished(text="Quick feedback:", purpose="feedback", interrupted=True))
    actions = turn(controller, "Let's just move on.", "choose_next")
    assert reports(actions) == [ReportQuestionAdvanced(0)] and reply(actions).purpose == "prompt_opening"


def test_carrying_on_with_the_answer_over_feedback_on_it_so_far_goes_back_to_the_answer():
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "I rebuilt the scheduler.", "still_answering")
    turn(controller, "How am I doing?", "wants_feedback")
    controller.handle(InterviewerTurnFinished(text="Quick feedback:", purpose="feedback", interrupted=True))
    actions = turn(controller, "Oh wait, and then I measured the result.", "still_answering")
    assert actions[0] == Shown(seconds_left=1_500, question_position=0, question_total=5, phase="answering")
    assert replies(actions) == [] and reports(actions) == []
    assert reports(turn(controller, "That's all.", "answer_done"))[0].transcript == (
        "I rebuilt the scheduler. Oh wait, and then I measured the result. That's all.")


def test_a_question_that_cuts_off_the_interview_question_is_answered_then_the_question_is_asked_again():
    controller, _ = started_controller()
    controller.handle(SpeakingChanged("candidate", True))  # the candidate cuts in
    assert controller.handle(InterviewerTurnFinished(text="Tell me about", purpose="prompt_opening", interrupted=True,
                                                     item_id="item-q0")) == []
    controller.handle(SpeakingChanged("candidate", False))
    actions = turn(controller, "Sorry, is this about work projects only?", "asks_interviewer")
    assert reply(actions) == GenerateReply(ANSWER_QUESTION_FIRST, "chatter") and reports(actions) == []
    again = reply(controller.handle(InterviewerTurnFinished(text="Any project counts.", purpose="chatter")))
    assert again.purpose == "prompt_opening"
    actions = controller.handle(InterviewerTurnFinished(text="So, tell me about a project.", purpose="prompt_opening",
                                                        item_id="item-again"))
    assert reports(actions) == [ReportPromptAsked(question_position=0, kind="opening", text="So, tell me about a project.")]


def test_a_candidate_who_starts_answering_over_the_question_keeps_the_words_heard_as_the_prompt():
    controller, _ = started_controller()
    controller.handle(InterviewerTurnFinished(text="Tell me about a project you led", purpose="prompt_opening",
                                              interrupted=True, item_id="item-q0"))
    actions = turn(controller, "Sure, I led the billing rebuild.", "still_answering")
    assert actions[:2] == [ReportPromptAsked(question_position=0, kind="opening", text="Tell me about a project you led"),
                           ForgetEarlierTurns("item-q0")]
    assert replies(actions) == []
    controller.handle(PromptRecorded(question_position=0, message_id="opening-0"))
    assert reports(turn(controller, "It shipped on time.", "answer_done"))[0].transcript == (
        "Sure, I led the billing rebuild. It shipped on time.")


# ----- Hints, repeats, feedback so far, skipping -----


def test_a_hint_and_a_repeat_save_nothing():
    controller, _ = started_controller()
    opening(controller)
    actions = turn(controller, "Can I get a hint?", "wants_hint")
    assert reply(actions) == GenerateReply(HINT, "chatter") and reports(actions) == []
    controller.handle(InterviewerTurnFinished(text="Think of a time a plan changed.", purpose="chatter"))
    repeat = reply(turn(controller, "Could you repeat the question?", "wants_repeat"))
    assert repeat.purpose == "chatter" and "Prepared question 1?" in repeat.instructions
    controller.handle(InterviewerTurnFinished(text="Sure: tell me about a project.", purpose="chatter"))
    assert reports(turn(controller, "I rebuilt billing.", "answer_done", follow_up="Why?"))[0].transcript == "I rebuilt billing."
    follow_up_spoken(controller)
    assert reply(turn(controller, "Sorry, say that again?", "wants_repeat")).instructions == REPEAT_FOLLOW_UP


def test_a_short_request_is_not_part_of_the_answer_but_a_long_turn_is_kept():
    assert request_only("Can I get a hint", "wants_hint")
    assert request_only("Move on please.", "choose_next")
    assert not request_only("I would cache the reads and then measure, can I get a hint on the rest", "wants_hint")
    assert not request_only("I would cache the reads.", "answer_done")
    assert request_only("What do you mean?", None)
    assert not request_only("Why did it work? Because we tested it.", "asks_interviewer")


def test_feedback_so_far_returns_to_the_answer_and_needs_an_answer_first():
    controller, _ = started_controller()
    opening(controller)
    assert reply(turn(controller, "How am I doing?", "wants_feedback")) == GenerateReply(NOTHING_TO_COACH, "chatter")
    turn(controller, "I rebuilt the scheduler.", "still_answering")
    actions = turn(controller, "How was that so far?", "wants_feedback")
    assert reports(actions) == [ReportAnswerFinished(prompt_message_id="opening-0", transcript="I rebuilt the scheduler.")]
    assert reply(actions).purpose == "feedback" and "answer so far" in reply(actions).instructions
    actions = controller.handle(InterviewerTurnFinished(text="Quick feedback: good start.", purpose="feedback"))
    assert actions[1].phase == "answering"
    assert reports(turn(controller, "Then I measured it.", "answer_done"))[0].transcript == (
        "I rebuilt the scheduler. Then I measured it.")


def test_skipping_gives_feedback_on_an_answer_or_moves_straight_on_without_one():
    controller, _ = started_controller()
    opening(controller)
    actions = turn(controller, "I don't know this one, can we skip it?", "wants_skip")
    assert reports(actions) == [ReportQuestionAdvanced(0)] and reply(actions).purpose == "prompt_opening"
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "I rebuilt the scheduler.", "still_answering")
    actions = turn(controller, "Let's skip ahead.", "wants_skip")
    assert reports(actions)[0].transcript == "I rebuilt the scheduler." and reply(actions).purpose == "feedback"


# ----- The menu -----


def test_the_menu_carries_out_a_spoken_choice_and_asks_again_for_anything_else():
    controller = menu_controller()
    actions = turn(controller, "Hmm, okay.", "other")
    assert reply(actions) == GenerateReply(with_choices(CHOOSING, last_question=False), "chatter")
    assert reports(actions) == []
    actions = turn(controller, "What did you say about the result?", "wants_feedback")
    assert reply(actions).purpose == "chatter" and "sum it up" in reply(actions).instructions.lower()
    actions = turn(controller, "Next one please.", "choose_next")
    assert actions[:2] == [ReportQuestionAdvanced(question_position=0),
                           Shown(seconds_left=1_500, question_position=1, question_total=5, phase="asking")]
    assert reply(actions).purpose == "prompt_opening" and "question 2" in reply(actions).instructions.lower()
    assert reports(controller.handle(InterviewerTurnFinished(text="Next: tell me about a conflict.", purpose="prompt_opening")))


def test_try_again_restarts_the_whole_question_and_a_third_try_is_refused():
    controller = menu_controller()
    for retry_number in (1, 2):
        actions = turn(controller, "Let me try that again.", "choose_retry")
        assert reports(actions) == [ReportQuestionRetried(question_position=0, retry_number=retry_number)]
        assert reply(actions).purpose == "prompt_opening"
        opening(controller, text="Let's try again: tell me about a project.")
        turn(controller, "A sharper answer.", "answer_done")
        controller.handle(InterviewerTurnFinished(text="Quick feedback: sharper.", purpose="feedback"))
    actions = turn(controller, "One more time?", "choose_retry")
    assert reports(actions) == [] and "both retries" in reply(actions).instructions
    assert controller._phase == "menu"


def test_the_last_question_ends_with_a_closing_that_finishes_the_interview():
    controller = menu_controller(position=4)
    actions = turn(controller, "I'm done, let's finish.", "choose_next")
    assert actions[:2] == [ReportQuestionAdvanced(question_position=4),
                           Shown(seconds_left=1_500, question_position=4, question_total=5, phase="closing")]
    assert reply(actions).purpose == "closing" and "thank" in reply(actions).instructions.lower()
    assert controller.handle(InterviewerTurnFinished(text="Thanks, goodbye!", purpose="closing")) == [
        SendHeartbeat(sequence=1, billed_seconds_delta=0, final=True),
        ReportFinish(reason="completed", final_sequence=1),
        Shown(seconds_left=1_500, question_position=4, question_total=5, phase="ended"),
        EndSession(),
    ]
    assert controller.handle(ClosingSpoken()) == []
    assert controller.handle(EndRequested()) == []


def test_a_menu_left_waiting_three_minutes_says_goodbye_then_finishes_as_idle():
    controller = menu_controller()
    assert controller.handle(Tick(now=50.0)) == []
    assert controller.handle(Tick(now=229.0)) == []
    actions = controller.handle(Tick(now=230.0))
    assert actions[0] == Shown(seconds_left=1_500, question_position=0, question_total=5, phase="closing")
    assert actions[1].purpose == "closing" and "goodbye" in actions[1].instructions.lower()
    assert finishes_with(controller.handle(ClosingSpoken()), "idle")


def test_anything_said_at_the_menu_restarts_its_idle_wait():
    controller = menu_controller()
    controller.handle(Tick(now=0.0))
    controller.handle(Tick(now=170.0))
    turn(controller, "Hmm.", "other")
    controller.handle(InterviewerTurnFinished(text="Again or move on?", purpose="chatter"))
    controller.handle(Tick(now=171.0))
    assert controller.handle(Tick(now=350.0)) == []
    assert controller.handle(Tick(now=351.0))[1].purpose == "closing"


# ----- Room buttons -----


def test_menu_buttons_run_the_same_steps_and_name_the_press_in_the_conversation():
    controller = menu_controller()
    actions = click(controller, "next")
    assert reports(actions) == [ReportQuestionAdvanced(question_position=0)]
    pressed = reply(actions)
    assert pressed.purpose == "prompt_opening"
    assert pressed.instructions.startswith('The candidate pressed the "Move on" button.')
    assert pressed.button_note == '[The candidate pressed the "Move on" button.]'
    controller = menu_controller()
    actions = click(controller, "retry")
    assert reports(actions) == [ReportQuestionRetried(question_position=0, retry_number=1)]
    assert reply(actions).button_note == '[The candidate pressed the "Try again" button.]'
    controller = menu_controller(position=4)
    assert reply(click(controller, "next")).button_note == '[The candidate pressed the "Finish interview" button.]'


def test_how_was_that_while_answering_gives_feedback_on_the_answer_so_far_and_settles_undecided_words():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(CandidateTurnFinished(text="I rebuilt the scheduler."))  # its decision is still out
    actions = click(controller, "feedback")
    assert reports(actions) == [ReportAnswerFinished(prompt_message_id="opening-0", transcript="I rebuilt the scheduler.")]
    assert reply(actions).purpose == "feedback" and "answer so far" in reply(actions).instructions


def test_a_room_button_that_no_longer_matches_the_interview_is_ignored():
    controller = menu_controller()
    shown = controller.shown_seq
    assert controller.handle(MenuChoice("next", state_seq=shown - 1)) == [ChoiceIgnored()]
    assert controller.handle(MenuChoice("feedback", state_seq=shown)) == [ChoiceIgnored()]  # not offered at the menu
    turn(controller, "Let me try again.", "choose_retry")  # by voice, while the click was on its way
    assert controller.handle(MenuChoice("retry", state_seq=shown)) == [ChoiceIgnored()]
    assert RoomController().handle(MenuChoice("next", state_seq=0)) == [ChoiceIgnored()]


def test_how_was_that_is_offered_only_once_the_candidate_has_said_something():
    controller, _ = started_controller()
    opening(controller)
    assert controller._published_view[2] is False
    actions = controller.handle(CandidateTurnFinished(text="I rebuilt it."))
    assert actions[0] == Shown(seconds_left=1_500, question_position=0, question_total=5, phase="answering",
                               answer_heard=True)


def test_the_room_state_counter_changes_with_the_phase_but_not_with_a_clock_refresh():
    controller, actions = started_controller()
    first = actions[0].state_seq
    controller.handle(Tick(now=0.0))
    refreshed = [action for action in controller.handle(Tick(now=10.0)) if isinstance(action, PublishRoomState)]
    assert refreshed and refreshed[0].state_seq == first
    opening(controller)
    assert controller.shown_seq == first + 1


# ----- The watchdog -----


def test_a_late_decision_lets_the_candidate_go_on_until_they_stay_quiet():
    # Feedback started over a candidate who only paused cuts them off, so a decision that never
    # comes keeps them answering, however long the answer. Once they have stayed quiet, the
    # silence watchdog asks again, and that late decision finishes a long enough answer.
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    controller.handle(CandidateTurnFinished(text="So I think"))
    controller.handle(Tick(now=1.0))
    assert spoken(controller.handle(Tick(now=5.0))) == []  # timed out: still answering, so nothing said
    long_answer = "I rebuilt the scheduler so that every lab run is checked before it starts and the team saw far fewer failed runs"
    controller.handle(CandidateTurnFinished(text=long_answer))
    controller.handle(Tick(now=6.0))
    assert spoken(controller.handle(Tick(now=10.0))) == []  # timed out again right after a turn: still nothing
    actions, now = [], 10.0
    while not reports(actions) and now < 40.0:
        now += 1.0
        actions = controller.handle(Tick(now=now))
    assert now > 17.0  # only after the silence watchdog asked again
    assert reports(actions)[0].transcript == "So I think " + long_answer
    assert reply(actions).purpose == "feedback"  # no follow-up without the decider


def test_a_failed_decision_falls_back_at_once_and_at_the_menu_asks_for_the_choice_again():
    controller = menu_controller()
    pending = controller.handle(CandidateTurnFinished(text="Hmm, let me think."))
    actions = controller.handle(TurnDecided(decision_of(pending).decision_id, None))
    assert reply(actions) == GenerateReply(with_choices(CHOOSING, last_question=False), "chatter")


def test_a_requested_turn_that_never_starts_is_asked_again_once_then_the_room_moves_to_a_safe_state():
    # An unspoken prompt is asked again.
    controller, actions = started_controller()
    controller.handle(Tick(now=0.0))
    assert spoken(controller.handle(Tick(now=5.0))) == []
    assert spoken(controller.handle(Tick(now=6.0))) == [actions[1]]  # the same request, once more
    again = spoken(controller.handle(Tick(now=12.0)))
    assert len(again) == 1 and again[0].purpose == "prompt_opening" and "question 1" in again[0].instructions.lower()

    # Unspoken feedback leads to the menu.
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    turn(controller, "My answer.", "answer_done")
    controller.handle(Tick(now=1.0))
    controller.handle(Tick(now=7.0))
    actions = controller.handle(Tick(now=13.0))
    assert Shown(seconds_left=1_487, question_position=0, question_total=5, phase="menu", menu_offered=True) in actions
    assert reply(actions).purpose == "chatter" and "try the question again" in reply(actions).instructions
    assert not any(isinstance(action, ReportFeedbackGiven) for action in actions)

    # An unspoken closing finishes.
    controller = menu_controller(position=4)
    turn(controller, "Let's finish.", "choose_next")
    controller.handle(Tick(now=0.0))
    controller.handle(Tick(now=6.0))
    assert finishes_with(controller.handle(Tick(now=12.0)), "completed")


def test_a_requested_turn_that_starts_or_waits_behind_another_turn_is_not_repeated():
    controller, _ = started_controller()
    controller.handle(Tick(now=0.0))
    controller.handle(InterviewerTurnStarted("prompt_opening"))
    assert spoken(controller.handle(Tick(now=30.0))) == []
    controller, _ = started_controller()
    controller.handle(Tick(now=0.0))
    controller.handle(InterviewerTurnStarted("chatter"))  # another turn is playing first
    assert spoken(controller.handle(Tick(now=30.0))) == []
    controller.handle(SpeakingChanged("interviewer", False))
    controller.handle(Tick(now=31.0))
    assert len(spoken(controller.handle(Tick(now=37.0)))) == 1


def test_a_transcript_that_never_arrives_stops_holding_the_decision_after_eight_seconds():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    controller.handle(SpeakingChanged("candidate", True))
    controller.handle(SpeakingChanged("candidate", False))
    controller.handle(SpeakingChanged("candidate", True))
    controller.handle(SpeakingChanged("candidate", False))
    assert controller.handle(CandidateTurnFinished(text="I rebuilt the scheduler.")) == [
        Shown(seconds_left=1_500, question_position=0, question_total=5, phase="answering", answer_heard=True)]
    controller.handle(Tick(now=1.0))
    assert not any(isinstance(action, DecideTurn) for action in controller.handle(Tick(now=8.0)))
    assert decision_of(controller.handle(Tick(now=9.0)))


def test_a_pause_mid_answer_is_decided_again_after_seven_seconds_of_quiet():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    turn(controller, "I rebuilt the scheduler.", "still_answering")
    controller.handle(Tick(now=1.0))
    assert spoken(controller.handle(Tick(now=7.0))) == []
    actions = controller.handle(Tick(now=8.0))
    assert "silent for 7 seconds" in decision_of(actions).context_text
    assert "<candidate>\nI rebuilt the scheduler.\n</candidate>" in decision_of(actions).context_text
    done = decide(controller, actions, "answer_done")
    assert reports(done)[0].transcript == "I rebuilt the scheduler." and reply(done).purpose == "feedback"


def test_a_candidate_who_stays_quiet_is_checked_in_on_and_then_the_answer_is_finished():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    turn(controller, "I rebuilt the scheduler and", "still_answering")
    controller.handle(Tick(now=1.0))
    decide(controller, controller.handle(Tick(now=8.0)), "still_answering")
    controller.handle(Tick(now=9.0))
    assert reply(controller.handle(Tick(now=16.0))) == GenerateReply(CHECK_IN, "chatter")
    controller.handle(InterviewerTurnStarted("chatter"))
    controller.handle(InterviewerTurnFinished(text="Anything to add?", purpose="chatter"))
    controller.handle(SpeakingChanged("interviewer", False))
    controller.handle(Tick(now=18.0))
    actions = controller.handle(Tick(now=25.0))
    assert reports(actions)[0].transcript == "I rebuilt the scheduler and" and reply(actions).purpose == "feedback"


def test_a_final_answer_followed_by_silence_reaches_feedback_the_menu_the_closing_and_the_finish():
    """The stall at the end of an interview: the last answer, then nothing from the candidate."""
    controller, _ = started_controller(position=4, total=5)
    opening(controller, position=4)
    controller.handle(Tick(now=0.0))
    turn(controller, "And that's how we shipped it on time.", "still_answering")
    controller.handle(Tick(now=1.0))
    feedback = decide(controller, controller.handle(Tick(now=8.0)), "answer_done")
    assert reports(feedback) == [ReportAnswerFinished(prompt_message_id="opening-4",
                                                      transcript="And that's how we shipped it on time.")]
    assert reply(feedback).purpose == "feedback" and "finish the interview" in reply(feedback).instructions
    controller.handle(InterviewerTurnStarted("feedback"))
    menu = controller.handle(InterviewerTurnFinished(text="Quick feedback: strong. Again or finish?", purpose="feedback"))
    assert reports(menu) == [ReportFeedbackGiven(question_position=4, text="Quick feedback: strong. Again or finish?")]
    assert menu[1].phase == "menu"
    controller.handle(SpeakingChanged("interviewer", False))
    controller.handle(Tick(now=20.0))
    closing = controller.handle(Tick(now=200.0))  # nobody chose: the idle goodbye
    assert closing[0].phase == "closing" and reply(closing).purpose == "closing"
    controller.handle(Tick(now=201.0))
    controller.handle(InterviewerTurnStarted("closing"))
    assert finishes_with(controller.handle(Tick(now=221.0)), "idle")  # even if the goodbye is never heard


def test_a_closing_that_is_never_heard_as_a_turn_still_finishes_after_twenty_seconds():
    controller = menu_controller(position=4)
    controller.handle(Tick(now=0.0))
    turn(controller, "Let's finish.", "choose_next")
    controller.handle(InterviewerTurnStarted("closing"))
    assert controller.handle(Tick(now=1.0)) == []
    assert not finishes_with(controller.handle(Tick(now=20.9)), "completed")
    assert finishes_with(controller.handle(Tick(now=21.0)), "completed")
    assert controller.handle(Tick(now=60.0)) == []


# ----- Ending -----


def test_end_requested_saves_the_pending_answer_then_finishes_for_the_candidate():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(CandidateTurnFinished(text="Partial answer."))
    assert controller.handle(EndRequested()) == [
        ReportAnswerFinished(prompt_message_id="opening-0", transcript="Partial answer."),
        SendHeartbeat(sequence=1, billed_seconds_delta=0, final=True),
        ReportFinish(reason="ended_by_candidate", final_sequence=1),
        Shown(seconds_left=1_500, question_position=0, question_total=5, phase="ended"),
        EndSession(),
    ]
    assert controller.handle(EndRequested()) == []
    assert controller.handle(CandidateTurnFinished(text="More.")) == []


def test_rails_ending_the_connection_leaves_at_once_without_saving_or_finishing_again():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(CandidateTurnFinished(text="Partial answer."))
    assert controller.handle(ConnectionEnded()) == [EndSession()]
    assert controller.handle(ConnectionEnded()) == []
    assert controller.handle(HeartbeatDue()) == []
    assert controller.handle(Tick(now=500.0)) == []
    assert click(controller, "next") == [ChoiceIgnored()]
    controller, _ = started_controller()
    controller.handle(CandidateLeft(now=0.0))
    assert controller.handle(ConnectionEnded()) == [EndSession()]


def test_a_closed_session_saves_the_answer_and_finishes_as_failed_once():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    controller.handle(CandidateTurnFinished(text="Partial answer."))
    controller.handle(Tick(now=20.0))
    assert controller.handle(SessionClosed()) == [
        ReportAnswerFinished(prompt_message_id="opening-0", transcript="Partial answer."),
        SendHeartbeat(sequence=1, billed_seconds_delta=20, final=True),
        ReportFinish(reason="failed", final_sequence=1),
        Shown(seconds_left=1_480, question_position=0, question_total=5, phase="ended"),
        EndSession(),
    ]
    assert controller.handle(SessionClosed()) == []


def test_a_move_rails_did_not_save_finishes_as_failed():
    controller = menu_controller()
    turn(controller, "Next.", "choose_next")
    actions = controller.handle(ProgressNotSaved(question_position=0))
    assert finishes_with(actions, "failed") and actions[-1] == EndSession()
    assert controller.handle(ProgressNotSaved(question_position=0)) == []


# ----- Time, the live budget and warnings -----


def clock_states(actions):
    return [(action.seconds_left, action.time_warning) for action in actions if isinstance(action, PublishRoomState)]


def test_counted_time_excludes_the_waiting_menu_and_is_billed_in_heartbeats():
    controller, _ = started_controller()
    controller.handle(Tick(now=0.0))
    opening(controller)
    controller.handle(Tick(now=40.4))
    assert controller.handle(HeartbeatDue()) == [SendHeartbeat(sequence=1, billed_seconds_delta=40)]
    turn(controller, "My answer.", "answer_done")
    controller.handle(InterviewerTurnFinished(text="Quick feedback: clear.", purpose="feedback"))
    for now in (60.0, 120.0, 200.0):
        controller.handle(Tick(now=now))  # the menu waits for free
    assert controller.handle(HeartbeatDue()) == [SendHeartbeat(sequence=2, billed_seconds_delta=0)]
    turn(controller, "Next.", "choose_next")
    controller.handle(Tick(now=210.0))
    assert controller.handle(HeartbeatDue()) == [SendHeartbeat(sequence=3, billed_seconds_delta=10)]


def test_two_minutes_left_is_said_once_after_a_prompt_has_been_heard():
    controller, _ = started_controller()
    controller.handle(InterviewerTurnStarted("prompt_opening"))
    controller.handle(Tick(now=0.0))
    actions = controller.handle(Tick(now=1_390.0))
    assert clock_states(actions) == [(110, True)] and replies(actions) == []  # the opening is still to come
    actions = controller.handle(InterviewerTurnFinished(text="Tell me about a project.", purpose="prompt_opening"))
    assert actions[0] == ReportPromptAsked(question_position=0, kind="opening", text="Tell me about a project.")
    warning = reply(actions)
    assert warning.purpose == "chatter" and "two minutes" in warning.instructions.lower()
    assert controller.handle(InterviewerTurnFinished(text="About two minutes left.", purpose="chatter")) == []
    assert replies(controller.handle(Tick(now=1_395.0))) == []


def test_a_warning_waits_for_the_candidates_turn_to_be_decided():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    pending = controller.handle(CandidateTurnFinished(text="I rebuilt"))
    assert replies(controller.handle(Tick(now=1_381.0))) == []
    warning = reply(decide(controller, pending, "still_answering"))
    assert "two minutes" in warning.instructions.lower()


def test_time_up_waits_for_the_candidate_then_closes_and_finishes_with_time_limit():
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "My answer", "still_answering")
    controller.handle(Tick(now=0.0))
    assert "two minutes" in reply(controller.handle(Tick(now=1_380.0))).instructions
    controller.handle(InterviewerTurnStarted("chatter"))
    controller.handle(InterviewerTurnFinished(text="About two minutes left.", purpose="chatter"))
    controller.handle(SpeakingChanged(who="interviewer", speaking=False))
    controller.handle(SpeakingChanged(who="candidate", speaking=True))
    assert replies(controller.handle(Tick(now=1_500.0))) == []  # the candidate is mid-sentence
    assert click(controller, "feedback") == [ChoiceIgnored()]  # shown, but time is up
    assert controller.handle(SpeakingChanged(who="candidate", speaking=False)) == []  # their words are coming
    actions = controller.handle(CandidateTurnFinished(text="and that was the result."))
    assert actions[0] == ReportAnswerFinished(prompt_message_id="opening-0",
                                              transcript="My answer and that was the result.")
    assert actions[1] == Shown(seconds_left=0, question_position=0, question_total=5, phase="closing", time_warning=True)
    assert reply(actions).purpose == "closing" and "time" in reply(actions).instructions.lower()
    assert controller.handle(ClosingSpoken())[1] == ReportFinish(reason="time_limit", final_sequence=1)


def test_a_live_budget_wrap_up_closes_once_with_no_warning_first():
    controller = menu_controller()
    actions = controller.handle(HeartbeatReplied(action="wrap_up", reason="allowance"))
    assert [type(action) for action in actions] == [PublishRoomState, GenerateReply]
    assert actions[1].purpose == "closing" and "live practice" in actions[1].instructions
    assert controller.handle(HeartbeatReplied(action="wrap_up", reason="time_limit")) == []
    assert controller.handle(InterviewerTurnFinished(text="That's all for now, goodbye!", purpose="closing"))[1] == (
        ReportFinish(reason="allowance", final_sequence=1))


def test_the_long_answer_nudge_comes_once_per_prompt():
    controller, _ = started_controller()
    opening(controller)
    assert spoken(controller.handle(Tick(now=1_000.0))) == []
    assert spoken(controller.handle(Tick(now=1_179.0))) == []
    nudge = spoken(controller.handle(Tick(now=1_180.0)))
    assert len(nudge) == 1 and "wrap" in nudge[0].instructions.lower()
    controller.handle(InterviewerTurnStarted("chatter"))
    controller.handle(SpeakingChanged("interviewer", False))
    assert spoken(controller.handle(Tick(now=1_500.0))) == []


# ----- Dropped connections -----


def test_a_candidate_who_leaves_for_two_minutes_has_the_answer_saved_and_the_interview_finished():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(Tick(now=0.0))
    turn(controller, "Half an answer.", "still_answering")
    controller.handle(Tick(now=10.0))
    assert controller.handle(CandidateLeft(now=10.0)) == []
    assert spoken(controller.handle(Tick(now=129.0))) == []
    actions = controller.handle(Tick(now=130.0))
    assert actions[0] == ReportAnswerFinished(prompt_message_id="opening-0", transcript="Half an answer.")
    assert finishes_with(actions, "disconnected")


def test_nothing_is_said_while_the_candidate_is_away_and_they_are_welcomed_back_where_they_were():
    controller, _ = started_controller()
    opening(controller)
    controller.handle(CandidateLeft(now=0.0))
    assert replies(turn(controller, "My answer.", "answer_done")) == []  # the feedback request is held
    actions = controller.handle(CandidateJoined(now=30.0))
    welcome = reply(actions)
    assert welcome.purpose == "feedback" and "welcome" in welcome.instructions.lower()
    controller = menu_controller()
    controller.handle(CandidateLeft(now=0.0))
    welcome = reply(controller.handle(CandidateJoined(now=10.0)))
    assert welcome.purpose == "chatter" and "move on" in welcome.instructions


def test_a_wrap_up_while_the_candidate_is_away_finishes_without_a_closing():
    controller, _ = started_controller()
    opening(controller)
    turn(controller, "My answer.", "still_answering")
    controller.handle(CandidateLeft(now=0.0))
    actions = controller.handle(HeartbeatReplied(action="wrap_up", reason="allowance"))
    assert actions[0] == ReportAnswerFinished(prompt_message_id="opening-0", transcript="My answer.")
    assert finishes_with(actions, "allowance") and actions[-1] == EndSession()


# ----- A fresh agent taking over -----


def resumed(**restore):
    controller = RoomController()
    actions = controller.handle(Started(question_position=1, question_total=5, answer_cap=2, session_seconds_left=900,
                                        questions=("<question>\nQ1\n</question>", "<question>\nQ2\n</question>"),
                                        **restore))
    return controller, actions


def test_a_resumed_agent_continues_the_heartbeat_sequence_rails_last_applied():
    controller, _ = resumed(heartbeat_sequence=7)
    assert controller.handle(HeartbeatDue()) == [SendHeartbeat(sequence=8, billed_seconds_delta=0)]


def test_a_resumed_agent_repeats_an_asked_opening_and_saves_the_answer_to_it_without_reporting_it_again():
    controller, actions = resumed(current_prompt_message_id="opening-1", current_prompt_kind="opening")
    assert actions[0] == Shown(seconds_left=900, question_position=1, question_total=5, phase="answering")
    assert actions[1].purpose == "chatter" and "repeat question 2" in actions[1].instructions.lower()
    assert controller.handle(InterviewerTurnFinished(text="Welcome back. Q2?", purpose="chatter")) == []
    assert reports(turn(controller, "We disagreed on scope.", "answer_done"))[0] == ReportAnswerFinished(
        prompt_message_id="opening-1", transcript="We disagreed on scope.")


def test_a_resumed_agent_offers_the_menu_and_never_gives_feedback_on_answers_it_did_not_hear():
    for restore in ({"current_prompt_kind": "opening", "feedback_given": True},
                    {"current_prompt_kind": "follow_up", "current_prompt_answered": True}):
        controller, actions = resumed(current_prompt_message_id="prompt", answer_count=1, **restore)
        assert actions[0] == Shown(seconds_left=900, question_position=1, question_total=5, phase="menu", menu_offered=True)
        actions = turn(controller, "How did I do?", "wants_feedback")
        assert reply(actions).instructions == with_choices(NO_FEEDBACK_AFTER_RECONNECT, last_question=False)
        assert reports(actions) == []
        assert reports(turn(controller, "Let me try again.", "choose_retry")) == [
            ReportQuestionRetried(question_position=1, retry_number=1)]


def test_a_resumed_answered_opening_counts_toward_the_cap_and_keys_its_follow_up_like_the_first_agent_did():
    controller, _ = resumed(current_prompt_message_id="opening-1", current_prompt_kind="opening",
                            current_prompt_answered=True, answer_count=1)
    actions = turn(controller, "We disagreed on scope.", "answer_done", follow_up="Why?")  # replaces the unheard answer
    assert reports(actions) == [ReportAnswerFinished(prompt_message_id="opening-1", transcript="We disagreed on scope.")]
    assert reply(actions).purpose == "prompt_follow_up"
    assert follow_up_spoken(controller, "Why did it matter?", key="q1-r0-f1", position=1)[0] == ReportPromptAsked(
        question_position=1, kind="follow_up", text="Why did it matter?", prompt_key="q1-r0-f1")


def test_an_agent_that_starts_in_an_empty_room_waits_for_the_candidate_before_asking():
    controller = RoomController()
    assert controller.handle(CandidateLeft(now=0.0)) == []
    actions = controller.handle(Started(question_position=0, question_total=5, answer_cap=2, session_seconds_left=1_500))
    assert actions == [Shown(seconds_left=1_500, question_position=0, question_total=5, phase="asking")]
    welcome = reply(controller.handle(CandidateJoined(now=30.0)))
    assert welcome.purpose == "prompt_opening" and "ask the current question" in welcome.instructions.lower()
    assert controller.handle(InterviewerTurnFinished(text="Welcome. Tell me about a project.",
                                                     purpose="prompt_opening"))[0].kind == "opening"


# ----- Rails receipts -----


def test_answers_to_a_prompt_rails_has_not_recorded_yet_are_reported_once_it_is():
    controller, _ = started_controller()
    controller.handle(InterviewerTurnFinished(text="Tell me about a project.", purpose="prompt_opening"))  # report lost
    actions = turn(controller, "I rebuilt the scheduler.", "answer_done", follow_up="What changed?")
    assert not any(isinstance(action, ReportAnswerFinished) for action in actions)
    follow_up_actions = controller.handle(InterviewerTurnFinished(text="What changed?", purpose="prompt_follow_up"))
    assert follow_up_actions[0].prompt_key == "q0-r0-f1"
    assert controller.handle(PromptRecorded(question_position=0, message_id="opening-0")) == [
        ReportAnswerFinished(prompt_message_id="opening-0", transcript="I rebuilt the scheduler.")]
    assert controller.handle(PromptRecorded(question_position=0, message_id="opening-0")) == []


def test_an_answer_rails_refused_is_not_counted_as_saved():
    controller, _ = started_controller(answer_cap=3)
    opening(controller)
    turn(controller, "My answer.", "still_answering")
    click(controller, "feedback")  # saves the answer so far
    assert controller.handle(AnswerNotSaved(prompt_message_id="opening-0", transcript="My answer.")) == []
    controller.handle(InterviewerTurnFinished(text="Quick feedback: good start.", purpose="feedback"))
    actions = turn(controller, "That's all.", "answer_done", follow_up="Why?")
    assert reports(actions)[0].transcript == "My answer. That's all."
    assert follow_up_spoken(controller)[0].prompt_key == "q0-r0-f1"  # counted once


def test_an_answer_to_a_follow_up_rails_refused_is_dropped_and_not_counted():
    controller, _ = started_controller(answer_cap=3)
    opening(controller)
    turn(controller, "I rebuilt the scheduler.", "answer_done", follow_up="What changed?")
    controller.handle(InterviewerTurnFinished(text="What changed?", purpose="prompt_follow_up"))
    assert controller.handle(PromptNotSaved(question_position=0, prompt_key="q0-r0-f1")) == []
    actions = turn(controller, "Fewer failed runs.", "answer_done", follow_up="Anything else?")
    assert not any(isinstance(action, ReportAnswerFinished) for action in actions)
    assert controller.handle(InterviewerTurnFinished(text="Anything else?", purpose="prompt_follow_up"))[0].prompt_key == "q0-r0-f1"


def test_a_retry_drops_an_answer_still_waiting_for_its_prompt_to_be_recorded():
    controller, _ = started_controller()
    controller.handle(InterviewerTurnFinished(text="Tell me about a project.", purpose="prompt_opening"))
    turn(controller, "Abandoned words.", "still_answering")
    turn(controller, "Actually let me start over.", "choose_retry")
    controller.handle(InterviewerTurnFinished(text="Let's try again: tell me about a project.", purpose="prompt_opening"))
    assert controller.handle(PromptRecorded(question_position=0, message_id="opening-0")) == []


def test_an_event_the_controller_does_not_know_changes_nothing(caplog):
    @dataclass(frozen=True)
    class Mystery:
        pass

    controller, _ = started_controller()
    assert controller.handle(Mystery()) == []
    assert "Mystery" in caplog.text


# ----- Speech, echo and questions -----


def test_a_transcript_with_no_words_is_never_speech():
    for text in ("", "   ", ".", "...", "?!"):
        assert not is_candidate_speech(text)


def test_a_short_phrase_right_after_the_interviewer_stops_is_echo_not_speech():
    assert not is_candidate_speech("Thank you.", 0.4)
    assert not is_candidate_speech("Okay, bye now.", 0.5)
    assert is_candidate_speech("Move on.", 1.28)  # a quick choice at the menu is not echo
    assert is_candidate_speech("Thank you.", 2.0)
    assert is_candidate_speech("Thank you.", None)
    assert is_candidate_speech("I would start with the logs first.", 0.3)


@pytest.mark.parametrize(("text", "question"), [
    ("Can you tell me more about the role?", True),
    ("What do you mean? Is it about work?", True),
    ("Do you mean at work? At FinSync I rebuilt billing.", False),
    ("I would cache the reads. Can you give an example?", False),
    ("I would cache the reads.", False),
    ("", False),
])
def test_only_a_turn_made_of_questions_asks_the_interviewer(text, question):
    assert asks_the_interviewer(text) is question


# ----- A prompt turn must ask something -----


def test_a_prompt_turn_with_no_question_is_not_saved_and_the_question_is_asked_again():
    """A real interview: after "Let's move on." the interviewer said it would ask later and waited,
    and that turn was saved as question 2. A prompt turn with no "?" is not the prompt."""
    controller = menu_controller()
    advance = turn(controller, "Let's move on.", "choose_next")
    asked = reply(advance)
    assert asked.purpose == "prompt_opening" and "chose to move on" in asked.instructions
    assert "Never say you will ask it later" in asked.instructions and "Prepared question 2?" in asked.instructions
    stalled = "Okay, we can move on from that. Whenever you're ready, I'll bring up a new question."
    actions = controller.handle(InterviewerTurnFinished(text=stalled, purpose="prompt_opening", item_id="item-q1"))
    assert reports(actions) == [] and not any(isinstance(action, ForgetEarlierTurns) for action in actions)
    again = reply(actions)
    assert again.purpose == "prompt_opening" and "question 2" in again.instructions.lower()
    assert controller._phase == "asking"
    actions = controller.handle(InterviewerTurnFinished(text="Sure. How do you handle conflict on a team?",
                                                        purpose="prompt_opening", item_id="item-q1b"))
    assert reports(actions) == [ReportPromptAsked(question_position=1, kind="opening",
                                                  text="Sure. How do you handle conflict on a team?")]


def test_a_follow_up_turn_with_no_question_is_asked_again_and_the_asks_are_bounded():
    controller, _ = started_controller()
    opening(controller)
    asked = reply(turn(controller, "I rebuilt the scheduler.", "answer_done", follow_up="What changed?"))
    assert "Never say you will ask it later" in asked.instructions
    for _ in range(2):
        again = reply(controller.handle(InterviewerTurnFinished(text="Great, I'll follow up on that shortly.",
                                                                purpose="prompt_follow_up")))
        assert again.purpose == "prompt_follow_up"
    # Asked often enough and never asking anything: the existing safe end, as for a prompt never spoken.
    actions = controller.handle(InterviewerTurnFinished(text="Let me think of a follow-up.", purpose="prompt_follow_up"))
    assert not any(isinstance(action, ReportPromptAsked) for action in actions)
    assert finishes_with(actions, "failed")


@pytest.mark.parametrize(("text", "asks"), [
    ("Okay, we can move on from that. Whenever you're ready, I'll bring up a new question.", False),
    ("Great, I'll follow up on that shortly.", False),
    ("Sure. Tell me about a project you're proud of.", True),
    ("Walk me through how you measured it.", True),
    ("How do you handle conflict on a team?", True),
    ("Next: prepared question two, in your words.", True),  # most of the prepared question's words
])
def test_a_prompt_turn_counts_only_when_it_asks_something(text, asks):
    from live_interviews.controller import asks_something

    assert asks_something(text, "<question>\nPrepared question two, in your words\n</question>") is asks


def test_retry_and_advance_instructions_ask_in_the_same_turn():
    controller = menu_controller()
    retry = reply(turn(controller, "Let me try again.", "choose_retry"))
    assert "In this same turn" in retry.instructions and "Never say you will ask it later" in retry.instructions


def test_moving_on_never_answers_the_previous_question_and_hints_never_give_answers():
    controller = menu_controller()
    asked = reply(turn(controller, "Let's move on.", "choose_next"))
    assert "Do not answer, explain or discuss the previous question" in asked.instructions
    opening(controller, position=1, text="How do you handle conflict on a team?")
    answer = reply(turn(controller, "What do you mean by conflict?", "asks_interviewer"))
    assert "Never give the answer to the interview question" in answer.instructions


# ----- One requested turn at a time, and turns the system lost -----


def test_a_turn_for_a_superseded_request_is_ignored_completely():
    controller, start = started_controller()
    first = start[1].request_id
    again = reply(controller.handle(InterviewerTurnFinished(text="Let's dive in.", purpose="prompt_opening",
                                                            request_id=first)))
    assert again.request_id != first and "do not thank them" in again.instructions
    # A late turn of the first request: never saved, never "asked nothing", never another ask-again.
    assert controller.handle(InterviewerTurnFinished(text="Nice, thanks for sharing that.", purpose="prompt_opening",
                                                     request_id=first)) == []
    actions = controller.handle(InterviewerTurnFinished(text="How would you organize a retrieval workflow?",
                                                        purpose="prompt_opening", request_id=again.request_id))
    assert reports(actions) == [ReportPromptAsked(question_position=0, kind="opening",
                                                  text="How would you organize a retrieval workflow?")]


def test_a_request_the_system_lost_is_asked_again_once_without_thanking_the_candidate():
    controller, start = started_controller()
    controller.handle(InterviewerTurnStarted("prompt_opening", start[1].request_id))
    again = reply(controller.handle(RequestDiscarded(start[1].request_id)))
    assert again.purpose == "prompt_opening" and "Sorry, let me start that again" in again.instructions
    assert "Acknowledge" not in again.instructions and "Do not thank the candidate" in again.instructions
    assert controller.handle(RequestDiscarded(start[1].request_id)) == []  # superseded: nothing twice
    lost_again = controller.handle(RequestDiscarded(again.request_id))  # lost again: the never-spoken path
    assert reply(lost_again).purpose == "prompt_opening" and "do not thank them" in reply(lost_again).instructions


def test_a_question_cut_off_by_the_candidates_words_is_acknowledged_but_one_that_asked_nothing_is_not():
    controller, _ = started_controller()
    controller.handle(SpeakingChanged("candidate", True))
    controller.handle(InterviewerTurnFinished(text="Tell me about", purpose="prompt_opening", interrupted=True))
    controller.handle(SpeakingChanged("candidate", False))
    acknowledged = reply(turn(controller, "Hmm, sorry, go on.", "other"))
    assert acknowledged.instructions.startswith("Acknowledge what the candidate just said")
    plain = reply(controller.handle(InterviewerTurnFinished(text="Great, let's get started.", purpose="prompt_opening",
                                                            request_id=acknowledged.request_id)))
    assert "Acknowledge" not in plain.instructions and "do not thank them" in plain.instructions


def test_a_button_press_asks_for_one_turn_that_names_the_press():
    controller = menu_controller()
    before = controller._request_ids
    actions = click(controller, "next")
    replies = [action for action in actions if isinstance(action, GenerateReply)]
    assert len(replies) == 1 and replies[0].request_id == before + 1 == controller._request_ids
    assert replies[0].button_note and replies[0].purpose == "prompt_opening"
    assert controller._latest.action is replies[0]  # a lost turn is asked again with the press named
