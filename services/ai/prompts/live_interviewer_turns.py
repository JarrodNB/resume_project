"""Turn instructions and tool results for the live (real-time voice) practice interviewer.

Input: the live interview controller (live_interviews/controller.py) picks one of these for each
step and fills in the zero-based question position where a builder takes one. Output: the words
the realtime model is told to follow, either as a `generate_reply` turn instruction or as the
result of one of its interview tools (ask_follow_up, finish_answer, repeat_question,
next_question, give_feedback, offer_menu, give_hint, retry_question). Tool results state what was
recorded or what changed, plus facts the model lacks (the next question, the coaching format, the
choices left); they never script its conversation, so it still answers what the candidate asks. Questions are numbered from
1 for the model. The session instructions hold no questions: a builder that asks one is given
that question's escaped data section (`live_question_blocks` in live_interviews/instructions.py).

These texts and the framing in prompts/live_interviewer_instructions.py are one prompt, labelled
by LIVE_INTERVIEWER_PROMPT_VERSION there: bump it when either file changes what the model is told.
"""


def ask_question_instructions(question_position: int, question: str) -> str:
    """The end of an instruction to ask one prepared question ("...then ask question 2: ...")."""
    return (f"question {question_position + 1}, which is:\n{question}\nKeep its meaning and ask it as one clear "
            "question in your own natural spoken words. Then stop and let the candidate answer.")


def resume_instructions(question_position: int, question: str) -> str:
    """A fresh agent taking over mid-question greets the candidate and repeats the question."""
    return ("Greet the candidate briefly and say you will continue the interview, then repeat "
            + ask_question_instructions(question_position, question))


def ask_again_instructions(kind: str, question_position: int, question: str) -> str:
    """Ask the current prompt after the candidate cut it off, or after a reply the model made on
    its own instead of asking it."""
    if kind == "follow_up":
        return ("Acknowledge what the candidate just said in a few words, then ask your follow-up question now in "
                "one short, natural spoken question. Then stop and let the candidate answer.")
    return ("Acknowledge what the candidate just said in a few words, then ask "
            + ask_question_instructions(question_position, question))


def opening_instructions(question_position: int, question: str) -> str:
    """The greeting and the current question at the start (a warmer greeting for question 1)."""
    greeting = ("Greet the candidate warmly in one short sentence in your interviewer style. They have not "
                "said anything yet, so do not thank them or refer to anything they said. Then ask "
                if question_position == 0 else
                "Greet the candidate briefly and say you will continue the interview, then ask ")
    return greeting + ask_question_instructions(question_position, question)


NOT_STARTED = "The interview has not started yet, so nothing was recorded."
ENDED = "The interview has ended, so nothing was recorded. Do not ask anything else."
NOT_ANSWERED = "Nothing was recorded: the candidate has not answered the current question yet."
ANSWER_SAVED = ("The answer is saved; nothing else changed. A follow-up (ask_follow_up) is still possible, and "
                "next_question moves on when you are done with this question.")
# ask_follow_up is called before the follow-up is spoken: its reply is the follow-up Rails saves.
ASK_FOLLOW_UP = ("Recorded as your next follow-up. Ask it in your reply, in your own words (if the candidate has "
                 "just asked you something, answer that first).")
LAST_FOLLOW_UP = " It is the last follow-up this question allows."
REPEAT_FOLLOW_UP = ("Nothing changed. The current prompt is the follow-up you asked most recently; say it again with "
                    "the same meaning.")
# End-of-question feedback offers the choices in the same turn; the controller then waits at the
# menu without another turn.
CHOICE_AFTER_FEEDBACK = ("Then, in the same turn, ask in one short sentence whether they want to try the question "
                         "again or {move_on}, and wait for their choice. Do not ask the next question.")
FEEDBACK_AT_END = ("This question is done. Step out of the interviewer role now: start with \"Quick feedback:\" "
                   "and, in about 20 seconds, give one specific strength and one specific fix for the candidate's "
                   "answers to this question. " + CHOICE_AFTER_FEEDBACK)
FEEDBACK_SO_FAR = ("Step out of the interviewer role now: start with \"Quick feedback:\" and, in about 20 seconds, "
                   "give one specific strength and one specific fix for the candidate's answer so far. Then invite "
                   "them to carry on with their answer. Do not ask anything new.")
FEEDBACK_AGAIN = ("Start with \"Quick feedback:\" and, in about 20 seconds, give the candidate one specific strength "
                  "and one specific fix for their answers to this question. " + CHOICE_AFTER_FEEDBACK)
NOTHING_TO_COACH = "The candidate has not answered yet, so there is nothing to give feedback on. Let them answer."
NO_FEEDBACK_AFTER_RECONNECT = (
    "You reconnected partway through this question and did not hear the candidate's earlier answers. Say briefly "
    "that you can't give feedback on that part after the reconnect, then ask in one short sentence whether they "
    "want to try the question again or {move_on}. Wait for their choice.")
# The model sometimes gives a question's feedback in its own reply to the candidate, with no tool
# call. The controller then counts that turn as the feedback, asks for the choices with
# OWN_FEEDBACK_CHOICES, and answers a give_feedback at that menu with FEEDBACK_ALREADY_GIVEN.
OWN_FEEDBACK_CHOICES = ("Your quick feedback for this question is recorded and the question is done. Do not repeat "
                        "the feedback or ask the next question. In one short sentence, ask whether they want to try "
                        "the question again or {move_on}, and wait for their choice.")
FEEDBACK_ALREADY_GIVEN = ("Nothing changed: you have already given this question's quick feedback, so do not give it "
                          "again. If the candidate asked to hear it, sum it up in a sentence. The only two choices now "
                          "are to try the question again or {move_on}; wait for their choice.")
FEEDBACK_FIRST = ("You are already giving this question's quick feedback. Do not start it again and do not add "
                  "anything else now.")
STILL_ANSWERING = ("Nothing was recorded: the answer so far is very short, so the candidate has probably only paused "
                   "to think. A follow-up or moving on can come once they have said more. Let them carry on (a brief "
                   "\"Mm-hm, go on.\" is enough), or answer them if they asked you something.")
CHOOSING = ("Nothing changed: after feedback the only two choices are to try the question again or {move_on}, and "
            "the candidate has not picked one. Answer anything they ask you, but do not ask anything new; wait for "
            "their choice.")
MENU_AGAIN = ("Ask the candidate again in one short sentence whether they want to try the question again or {move_on}. "
              "Then wait for their choice.")
NOT_CHOSEN = ("Nothing changed: the candidate has not chosen yet whether to try the question again or {move_on}, and "
              "only their choice moves the interview on. Do not offer the choices again; wait for their choice.")
NOT_ASKED = "Nothing was recorded: the question has not been asked yet."
RETRY = ("Recorded: the candidate chose to try this question again, and it starts over now. Do not offer the choices "
         "again. Ask {question}")
NO_RETRIES_AT_MENU = ("Nothing changed: the candidate has already used both retries for this question, so the only "
                      "choice left is to {move_on}. Tell them politely and wait until they choose it.")
NO_RETRIES_ANSWERING = ("Nothing changed: the candidate has already used both retries for this question. Tell them "
                        "politely; they can carry on with their answer, ask for a hint or move on.")
HINT_RULE = ("Give one short hint that points to an approach, such as a structure to follow or the kind of example "
             "to pick. Never give a finished answer or words for them to recite.")
HINT = HINT_RULE + " Then let them answer."
NUDGE = ("The candidate has been answering this for about three minutes. Politely cut in once, in one short "
         "sentence, and ask them to wrap that answer up in a sentence or two.")
IDLE_GOODBYE = ("The candidate has not chosen anything for three minutes. Say in one or two short sentences that you "
                "will stop here for now, thank them and say goodbye. Do not ask anything else.")
CLOSING = ("Recorded: that was the last question, and the interview is over. In one short sentence, thank the candidate "
           "and say goodbye. Say nothing else: no feedback, summary, advice or questions.")
RESUME_AT_MENU = ("Greet the candidate briefly and say you will pick up where you left off. Then ask in one short "
                  "sentence whether they want to try the question again or {move_on}. Wait for their choice.")
WELCOME_BACK = "The candidate's connection dropped and they are back. Welcome them back in one short sentence, then "
WELCOME_BACK_TO = {
    "asking": WELCOME_BACK + ("ask the current question or follow-up clearly, with the same meaning, and let them "
                              "answer."),
    "answering": WELCOME_BACK + ("repeat the current question or follow-up clearly, with the same meaning, and let "
                                 "them answer."),
    "feedback": WELCOME_BACK + "give your quick feedback. " + FEEDBACK_AGAIN,
    "feedback_so_far": WELCOME_BACK + "give your quick feedback on their answer so far. " + FEEDBACK_SO_FAR,
    "menu": WELCOME_BACK + MENU_AGAIN[0].lower() + MENU_AGAIN[1:],
}
TIME_WARNING = ("In one short sentence, tell the candidate there are about two minutes left, so they can start to "
                "wrap up. Then carry on where you were.")
TIME_UP = "Nothing was recorded: time is up and the interview is closing. Do not ask anything new."
CHOSEN_IN_ROOM = ("This call was not done: the candidate pressed a button in the room while it was running, and "
                  "their choice is followed instead. Do not mention this call.")
WRAP_UP = {
    "time_limit": ("We are out of time for this practice interview. In one or two short sentences, say that time is "
                   "up, thank the candidate warmly and say goodbye. Do not ask anything else."),
    "allowance": ("The candidate has reached their live practice limit for now. In one or two short sentences, say "
                  "that live practice is used up for now, thank them warmly and say goodbye. Do not ask anything "
                  "else."),
}


# The second choice after feedback: moving on to the next question, or, after the last question,
# finishing the interview. The controller fills in `{move_on}` and `{move_on_button}` (`with_choices`).
MOVE_ON = {False: ("move on", "Move on"), True: ("finish the interview", "Finish interview")}


def with_choices(text: str, *, last_question: bool) -> str:
    """`text` with the second choice named for where the interview is."""
    words, button = MOVE_ON[last_question]
    return text.replace("{move_on}", words).replace("{move_on_button}", button)


# A room button has no tool call, so the model learns of it from the reply the controller asks for.
# The press joins the model's conversation as the candidate's message, in brackets ("[The candidate
# pressed the "Move on" button.]"), and the turn instruction starts with the same words. Without the
# message the conversation ended with the model's own offer of the choices, and it offered them
# again instead of asking the next question.
BUTTON_PRESSED = {
    "retry": "The candidate pressed the \"Try again\" button.",
    "next": "The candidate pressed the \"{move_on_button}\" button.",
    "feedback": "The candidate pressed the \"How was that?\" button.",
}
