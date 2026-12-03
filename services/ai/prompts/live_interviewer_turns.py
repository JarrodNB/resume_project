"""Turn instructions for the live (real-time voice) practice interviewer.

Input: the live interview controller (live_interviews/controller.py) picks one of these for each
step and fills in the zero-based question position where a builder takes one. Output: the words
the realtime model is told to follow as a `generate_reply` turn instruction. The interviewer has no
tools: every turn it speaks is one the controller asked for, and each instruction says exactly what
that one turn is (ask this question, answer the candidate's question, give quick feedback, say
goodbye). Questions are numbered from 1 for the model. The session instructions hold no questions:
a builder that asks one is given that question's escaped data section (`live_question_blocks` in
live_interviews/instructions.py).

These texts and the framing in prompts/live_interviewer_instructions.py are one prompt, labelled
by LIVE_INTERVIEWER_PROMPT_VERSION there: bump it when either file changes what the model is told.
"""

from html import escape

# Every turn that asks something must ask it in that same turn. The model once answered "move on"
# with "Whenever you're ready, I'll bring up a new question." and then waited, so the interview
# stalled; the controller also refuses a prompt turn with no question mark in it.
ASK_NOW = ("Ask it now, in this same turn, as a spoken question that ends with a question mark. Never say you will "
           "ask it later, that a question is coming, or that you will wait until they are ready.")


def ask_question_instructions(question_position: int, question: str) -> str:
    """The end of an instruction to ask one prepared question ("...then ask question 2: ...")."""
    return (f"question {question_position + 1}, which is:\n{question}\nKeep its meaning and ask it as one clear "
            f"question in your own natural spoken words. {ASK_NOW} Then stop and let the candidate answer.")


def next_question_instructions(question_position: int, question: str) -> str:
    """The candidate chose to move on: acknowledge briefly and ask the next question in the same turn."""
    return ("The candidate chose to move on. In this same turn, acknowledge that in at most a few words, then ask "
            + ask_question_instructions(question_position, question)
            + " Do not answer, explain or discuss the previous question.")


def resume_instructions(question_position: int, question: str) -> str:
    """A fresh agent taking over mid-question greets the candidate and repeats the question."""
    return ("Greet the candidate briefly and say you will continue the interview, then repeat "
            + ask_question_instructions(question_position, question))


# Why a prompt is asked again decides how it starts. Only words the candidate really said are
# acknowledged; after a dropped connection or a turn that asked nothing, thanking them for
# "sharing" something they never said confused a real candidate.
ASK_AGAIN_LEAD = {
    "candidate": "Acknowledge what the candidate just said in a few words, then ",
    "plain": ("The candidate has not said anything to acknowledge, so do not thank them or refer to anything they "
              "said. "),
    "system": ("Your last turn did not come through because of a connection problem. Start with a very short "
               "lead-in such as \"Sorry, let me start that again.\" Do not thank the candidate or refer to anything "
               "they said. Then "),
}


def ask_again_instructions(kind: str, question_position: int, question: str, *, reason: str = "candidate") -> str:
    """Ask the current prompt again. `reason` is "candidate" (they cut it off with real words),
    "plain" (it asked nothing, or never started) or "system" (the connection lost it)."""
    lead = ASK_AGAIN_LEAD[reason]
    ask = "ask" if lead.endswith(("then ", "Then ")) else "Ask"
    if kind == "follow_up":
        return (f"{lead}{ask} your follow-up question now in one short, natural spoken question. {ASK_NOW} Then stop "
                "and let the candidate answer.")
    return f"{lead}{ask} " + ask_question_instructions(question_position, question)


def opening_instructions(question_position: int, question: str) -> str:
    """The greeting and the current question at the start (a warmer greeting for question 1)."""
    greeting = ("Greet the candidate warmly in one short sentence in your interviewer style. They have not "
                "said anything yet, so do not thank them or refer to anything they said. Then ask "
                if question_position == 0 else
                "Greet the candidate briefly and say you will continue the interview, then ask ")
    return greeting + ask_question_instructions(question_position, question)


def ask_follow_up_instructions(follow_up: str) -> str:
    """Ask the follow-up the turn decider chose, in the interviewer's own words. The follow-up was
    written by a model from the candidate's speech, so it is passed as data."""
    return ("Ask this follow-up about the candidate's answer now, in your own words, as one short, natural spoken "
            f"question:\n<follow_up>\n{escape(follow_up, quote=False)}\n</follow_up>\nKeep its meaning. {ASK_NOW} Do not give "
            "feedback or ask anything else. Then stop and let the candidate answer.")


def repeat_question_instructions(question_position: int, question: str) -> str:
    """The candidate asked to hear the prepared question again."""
    return "The candidate asked to hear the question again. Repeat " + ask_question_instructions(question_position,
                                                                                                 question)


REPEAT_FOLLOW_UP = ("The candidate asked to hear the question again. Say your most recent follow-up question again "
                    "with the same meaning, in one short sentence, and let them answer.")
# The candidate can ask the interviewer something at any point. The answer is never saved and never
# moves the interview; the controller then carries on where it was.
# Practice is wasted if the interviewer answers its own question, so an answer to the candidate's
# question only clarifies terms or what is wanted; asking for the answer itself gets a hint instead.
NO_ANSWER_GIVEN = ("Never give the answer to the interview question, a model answer or the steps of one: only clarify "
                   "terms or what you are looking for, or give a small hint.")
ANSWER_QUESTION = ("The candidate asked you something. Answer their question directly in a sentence or two, then let "
                   "them carry on with their answer. " + NO_ANSWER_GIVEN + " Do not ask anything new.")
# While a prompt or feedback was being spoken: the prompt or feedback is given again in the next turn.
ANSWER_QUESTION_FIRST = ("The candidate asked you something. Answer their question directly in a sentence or two. "
                         + NO_ANSWER_GIVEN + " Say nothing else in this turn: do not ask the interview question or "
                         "give feedback yet.")
ANSWER_QUESTION_AT_MENU = ("The candidate asked you something. Answer their question directly in a sentence or two "
                           "(about this question, you may now explain what a strong answer would include), then ask in one short sentence whether they want to try the question again or {move_on}. "
                           "Do not ask the next question.")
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
# The candidate cut the feedback off with something real: pick up where it stopped, never restart.
FEEDBACK_CONTINUE = ("Your quick feedback was cut off. Briefly pick up where you left off and finish it, without "
                     "repeating what you already said or starting over.")
FEEDBACK_AGAIN = ("Start with \"Quick feedback:\" and, in about 20 seconds, give the candidate one specific strength "
                  "and one specific fix for their answers to this question. " + CHOICE_AFTER_FEEDBACK)
FEEDBACK_CONTINUE_AT_END = FEEDBACK_CONTINUE + " " + CHOICE_AFTER_FEEDBACK
FEEDBACK_CONTINUE_SO_FAR = FEEDBACK_CONTINUE + " Then invite them to carry on with their answer. Do not ask anything new."
FEEDBACK_REPEAT = ("The candidate asked about your quick feedback. Sum it up again in one sentence without adding new "
                   "points, then ask in one short sentence whether they want to try the question again or {move_on}.")
NOTHING_TO_COACH = ("The candidate asked for feedback but has not answered yet. Say in one short sentence that you can "
                    "give feedback once they have answered, and let them answer.")
NO_FEEDBACK_AFTER_RECONNECT = (
    "You reconnected partway through this question and did not hear the candidate's earlier answers. Say briefly "
    "that you can't give feedback on that part after the reconnect, then ask in one short sentence whether they "
    "want to try the question again or {move_on}. Wait for their choice.")
CHOOSING = ("Acknowledge what the candidate said in a few words, then ask in one short sentence whether they want to "
            "try the question again or {move_on}. Do not ask the next question.")
MENU_AGAIN = ("Ask the candidate again in one short sentence whether they want to try the question again or {move_on}. "
              "Then wait for their choice.")
# The candidate went quiet after what sounded like an unfinished answer.
CHECK_IN = ("The candidate has gone quiet. In one short sentence, ask whether they would like to add anything or "
            "whether that is their answer. Do not give feedback or ask anything new.")
RETRY = ("The candidate chose to try this question again, and it starts over now. Do not offer the choices again. "
         "In this same turn, acknowledge that in at most a few words, then ask {question}")
NO_RETRIES_AT_MENU = ("The candidate asked to try the question again, but they have already used both retries for this "
                      "question, so the only choice left is to {move_on}. Tell them politely and wait until they "
                      "choose it.")
NO_RETRIES_ANSWERING = ("The candidate asked to start the question over, but they have already used both retries for "
                        "this question. Tell them politely; they can carry on with their answer, ask for a hint or move "
                        "on.")
HINT_RULE = ("Give one short hint that points to an approach, such as a structure to follow or the kind of example "
             "to pick. Never give a finished answer or words for them to recite.")
HINT = HINT_RULE + " Then let them answer."
NUDGE = ("The candidate has been answering this for about three minutes. Politely cut in once, in one short "
         "sentence, and ask them to wrap that answer up in a sentence or two.")
IDLE_GOODBYE = ("The candidate has not chosen anything for three minutes. Say in one or two short sentences that you "
                "will stop here for now, thank them and say goodbye. Do not ask anything else.")
CLOSING = ("That was the last question, and the interview is over. In one short sentence, thank the candidate "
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


# The model learns of a room button from the reply the controller asks for.
# The press joins the model's conversation as the candidate's message, in brackets ("[The candidate
# pressed the "Move on" button.]"), and the turn instruction starts with the same words. Without the
# message the conversation ended with the model's own offer of the choices, and it offered them
# again instead of asking the next question.
BUTTON_PRESSED = {
    "retry": "The candidate pressed the \"Try again\" button.",
    "next": "The candidate pressed the \"{move_on_button}\" button.",
    "feedback": "The candidate pressed the \"How was that?\" button.",
}
