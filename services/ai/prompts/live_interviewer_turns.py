"""Step texts for the live (real-time voice) practice interviewer.

Input: the live agent (live_interviews/agent.py) uses these when code, not the conversation, starts
a step: opening a question, speaking a follow-up or feedback the model chose with a tool, resuming
after a takeover, the time warning, a quiet room, a candidate who reconnected, and the closing. The
current question's section (`question_section`) goes into the agent's instructions with the
question's escaped data block. Output: per-reply instructions for the realtime model; the model
says each in its own words. Questions are numbered from 1 for the model.

These texts and the framing in prompts/live_interviewer_instructions.py are one prompt, labelled
by LIVE_INTERVIEWER_PROMPT_VERSION there: bump it when either file changes what the model is told.
"""


def question_section(*, position: int, total: int, question: str, answer_cap: int, retries_left: int) -> str:
    """The current question and the facts about it the interviewer needs, as prose."""
    last = " It is the last question." if position + 1 >= total else ""
    follow_ups = answer_cap - 1
    follow_up_rule = ("It allows no follow-ups: after the answer, give quick feedback." if follow_ups <= 0 else
                      f"It allows up to {follow_ups} follow-up(s) after the first answer.")
    retries = {0: "The candidate has no retries left for it.", 1: "The candidate has 1 retry left for it."}.get(
        retries_left, f"The candidate has {retries_left} retries left for it.")
    return (f"# Current question\nThis is question {position + 1} of {total}.{last} {follow_up_rule} {retries}\n"
            f"{question}")


# Opening a question. Every one must ask the question in the same turn: the model once put a
# question off ("Whenever you're ready, I'll bring up a new question.") and the interview stalled.
ASK_NOW = ("Ask the current question now, in this same turn, as one clear spoken question in your own words. "
           "Never say you will ask it later. Then stop and let the candidate answer.")
OPENING_FIRST = ("Greet the candidate in one short sentence (do not thank them for anything; they have not said "
                 "anything yet). " + ASK_NOW)
OPENING_NEXT = "In at most a few words, say you are moving on. " + ASK_NOW + " Do not discuss the previous question."
OPENING_RETRY = "The candidate is trying this question again. In a few words, say you will start it over. " + ASK_NOW
RESUME_OPENING = ("You are picking the interview up again after a connection problem. Greet the candidate briefly "
                  "and say you will continue. " + ASK_NOW)
RESUME_UNHEARD = ("You are picking the interview up again after a connection problem, and you did not hear what the "
                  "candidate already said for this question. Greet them briefly, say you will pick up where you "
                  "left off, and ask in one short sentence whether they want another go at this question or to "
                  "move on. Wait for their choice.")

# What the model decided with a tool, spoken by a separate reply that may call no tool.


def ask_follow_up_instructions(question: str) -> str:
    """Ask the follow-up the model chose (`ask_follow_up`)."""
    return ("Ask this follow-up now, in your own words, as one short spoken question, then stop and listen. "
            f"The follow-up: \"{question}\"")


def feedback_instructions(strength: str, fix: str, *, last_question: bool) -> str:
    """Speak the quick feedback the model chose (`give_feedback`) and offer the choices."""
    move_on = "to finish the interview" if last_question else "to move on"
    return ("Step out of the interviewer role now and give your quick feedback, in about 20 seconds: start with "
            f"\"Quick feedback:\", then say this strength: \"{strength}\" and this fix: \"{fix}\", in your own "
            f"words. Then ask in one short sentence whether they want another go at this question or {move_on}.")


# Steps the clock or the room starts. They never change any record.
TIME_WARNING = ("In one short sentence, tell the candidate there are about two minutes left, so they can start to "
                "wrap up. Then carry on where you were.")
CHECK_IN = ("The candidate has been quiet for a while. Check in briefly, in one short sentence: offer to repeat the "
            "question, give a hint, or move on.")
WELCOME_BACK = ("The candidate's connection dropped and they are back. Welcome them back in one short sentence, then "
                "pick up where you left off: repeat what you last asked, or ask them to carry on.")

# The closing, by why the interview ends. Nothing the candidate says is heard any more.
CLOSING = {
    "completed": ("That was the last question, and the interview is over. In one short sentence, thank the candidate "
                  "and say goodbye. Say nothing else: no feedback, summary, advice or questions."),
    "ended_by_candidate": ("The candidate chose to end the interview here. In one short sentence, thank them and say "
                           "goodbye. Say nothing else."),
    "idle": ("The candidate has been quiet for several minutes. In one or two short sentences, say you will stop "
             "here for now, thank them and say goodbye. Do not ask anything else."),
    "time_limit": ("We are out of time for this practice interview. In one or two short sentences, say that time is "
                   "up, thank the candidate warmly and say goodbye. Do not ask anything else."),
    "allowance": ("The candidate has reached their live practice limit for now. In one or two short sentences, say "
                  "that live practice is used up for now, thank them warmly and say goodbye. Do not ask anything "
                  "else."),
}
