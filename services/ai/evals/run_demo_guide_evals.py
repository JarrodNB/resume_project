"""Measure the voice demo guide on scripted tour moments: where it moves the screen, and what it says.

Runs the production guide (demo_guide/agent.py `run_demo_guide`: its runner, tools, RPC handlers,
prompts, fixed lines and the answer model from demo_guide/worker.py) in text mode, once per synthetic case in
datasets/demo_guide_cases.yaml, with stand-ins for Rails and the visitor's browser. The stand-in
browser keeps a current page and answers `guide.navigate`, `guide.highlight`,
`guide.describe_screen`, `guide.press`, `guide.answer` and `guide.ask_chat` the way the web app does (same page names,
anchors per page, saved job titles, AI work sentences, the interviewer's question). Each case lets
the guide give its real opening, places the tour at a stop (as a skip would, without that stop's
walkthrough), optionally adds the guide's last line, then plays one scored moment: a visitor line, a Next press (`guide.next`) or a work update (`guide.work_update`).
`GuideToolChoice` checks the tool calls of that moment deterministically; `GuideAnswerJudge` checks the
spoken reply against the fact sheet for cases with a `judge` note (evals/demo_guide_evaluators.py).

Paid by default: one short text-only session with the answer model per case plus a judge call for
judged cases. The run prints the answer model and judge cost. It measures tool choice and grounded
answers in text, not speech, timing or voice turn-taking.
Run: docker compose run --rm ai-demo-guide python -m evals.run_demo_guide_evals
`--offline` checks the fixtures and evaluators (judge included, on a canned model) with no network or key.
"""

import argparse
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import yaml
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_evals import Case, Dataset

from demo_guide.screen_tools import JOB_PAGES
from evals.demo_guide_evaluators import (
    PRACTICE_INTERVIEW,
    GuideAnswerJudge,
    GuideCase,
    GuideLabels,
    GuideResult,
    GuideToolChoice,
    JudgeCosts,
    ToolCall,
    call_succeeded,
    offline_result,
)
from prompts.demo_guide_instructions import DEMO_GUIDE_PROMPT_VERSION
from prompts.demo_guide_judge_instructions import DEMO_GUIDE_JUDGE_PROMPT_VERSION

VISITOR = "demo-visitor-eval"
SAVED_JOBS = ("Senior Data Analyst", "Analytics Engineer", "Product Data Scientist")  # Maya's made-up saved jobs
STEP_TIMEOUT_SECONDS = 45  # longest wait for one moment's replies and tool calls to finish
QUIET_SECONDS = 1.0  # the guide counts as done once nothing has been said or run for this long


def load_demo_guide_dataset() -> Dataset[GuideCase, GuideResult, GuideLabels]:
    rows = yaml.safe_load((Path(__file__).parent / "datasets/demo_guide_cases.yaml").read_text())
    label_fields = set(GuideLabels.model_fields)
    dataset = Dataset(name="demo-guide", cases=[
        Case(name=row["name"],
             inputs=GuideCase.model_validate({key: value for key, value in row.items()
                                              if key != "name" and key not in label_fields}),
             metadata=GuideLabels.model_validate({key: value for key, value in row.items() if key in label_fields}))
        for row in rows], evaluators=[GuideToolChoice()])
    for case in dataset.cases:
        title = case.inputs.screen.job_title
        if (case.inputs.screen.page in JOB_PAGES) != (title is not None) or title not in (None, *SAVED_JOBS):
            raise ValueError(f"{case.name}: a job page needs one of the saved job titles, other pages none")
    if len({case.inputs.model_dump_json() for case in dataset.cases}) != len(dataset.cases):
        raise ValueError("two cases have the same inputs")
    return dataset


# ----- Stand-ins for Rails and the visitor's browser -----

NAV_ANCHORS = ("nav-library", "nav-jobs", "nav-practice", "nav-chat")
JOB_ANCHORS = ("job-posting", "job-resume-tab", "job-interview-tab")
PAGE_WORDS = {"home": "Home", "library": "the career library", "jobs": "the saved jobs list", "job": "a saved job",
              "job_resume": "a saved job's Resume tab", "job_resume_write": "a saved job's write-a-resume page",
              "job_interview": "a saved job's Interview tab", "practice": "the practice questions page",
              "chat": "Chat",
              PRACTICE_INTERVIEW: "a practice interview"}  # the web app's TOUR_PAGE_NAMES (apps/web/src/features/demo-guide/tourTargets.ts)
RESUME_WORDS = {"writing": "A resume draft is being written; it usually takes about a minute.",
                "ready": "The resume draft is ready to review."}
INTERVIEW_WORDS = {"preparing": "The interview questions are being prepared.", "ready": "The interview is ready to enter.",
                   "active": 'The interview is on question 1 of 5. The interviewer asked: "Tell me about a time '
                             'your analysis changed a decision your team was about to make."'}
SETUP_ANCHORS = ("interview-setup-conversation", "interview-setup-type", "interview-setup-difficulty",
                 "interview-setup-interviewer", "interview-setup-length", "interview-length-short", "interview-start")
SCREEN_AFTER_WORK = {("tailor_resume", "started"): ("resume", "writing"),
                     ("tailor_resume", "completed"): ("resume", "ready"),
                     ("interview", "preparing"): ("interview", "preparing"),
                     ("interview", "ready"): ("interview", "ready"),
                     ("interview", "active"): ("interview", "active")}


class EvalBrowser:
    """The agent's own participant: answers the guide's screen calls from a small model of the web app's
    pages, and keeps the RPC methods the agent registers for the visitor to call."""

    def __init__(self):
        self.screen = SimpleNamespace(page="home", job_title=None, resume="none", interview="none")
        self.rpc_methods: dict = {}

    def register_rpc_method(self, method_name, handler):
        self.rpc_methods[method_name] = handler

    def anchors_on_screen(self) -> list[str]:
        screen, anchors = self.screen, list(NAV_ANCHORS)
        page_anchors = {"library": ["library-summary", "library-experience", "library-skills", "library-career-context"],
                        "jobs": ["jobs-list"], "practice": ["practice-questions"], "chat": ["chat-new", "chat-message"]}
        anchors += page_anchors.get(screen.page, [])
        if screen.page in JOB_PAGES:
            anchors += JOB_ANCHORS
        if screen.page == "job":
            anchors += ["job-gap-analysis", "job-gap-open"]  # the saved jobs all have open gaps
        if screen.page == "job_resume_write" and screen.resume == "none":
            anchors.append("resume-start-writing")
        if screen.page in ("job_resume", "job_resume_write") and screen.resume != "none":
            anchors.append("resume-draft")
        if screen.page in ("job_resume", "job_resume_write") and screen.resume == "ready":
            anchors += ["resume-save", "resume-export"]
        if screen.page == "job_interview" and screen.interview == "none":
            anchors += SETUP_ANCHORS  # the setup's first step (the answer settings step isn't modelled)
        if screen.page == PRACTICE_INTERVIEW and screen.interview == "ready":
            anchors.append("interview-enter-room")
        if screen.page == PRACTICE_INTERVIEW and screen.interview == "active":
            anchors.append("interview-answer")
        return anchors

    def describe(self) -> str:
        screen, anchors = self.screen, self.anchors_on_screen()
        where = f"The visitor is on {PAGE_WORDS[screen.page]}" + (f', "{screen.job_title}"' if screen.page in JOB_PAGES
                                                                  else "") + "."
        if screen.page == PRACTICE_INTERVIEW:
            where = "The visitor is in a practice interview."  # the web app's words for that page
        shown = ["Highlightable parts on screen: " + ", ".join(anchors)]
        if screen.page == "jobs":
            shown.append("saved jobs listed: " + "; ".join(SAVED_JOBS))
        work = []
        if screen.page in ("job_resume", "job_resume_write") and screen.resume in RESUME_WORDS:
            work.append(RESUME_WORDS[screen.resume])
        if screen.page == PRACTICE_INTERVIEW and screen.interview in INTERVIEW_WORDS:
            work.append(INTERVIEW_WORDS[screen.interview])
        return " ".join([where, "; ".join(shown) + ".", *work])

    async def perform_rpc(self, *, destination_identity, method, payload, response_timeout=None):
        request = json.loads(payload)
        await asyncio.sleep(0)
        if method == "guide.navigate":
            page, title = request["page"], request.get("jobTitle")
            if page in JOB_PAGES:
                match = next((job for job in SAVED_JOBS if job.casefold() == title.strip().casefold()), None)
                if match is None:
                    return json.dumps({"ok": False, "error": f'No saved job is titled "{title.strip()}". '
                                                             f"Saved jobs: {'; '.join(SAVED_JOBS)}."})
                if match != self.screen.job_title:
                    self.screen.resume = self.screen.interview = "none"
                self.screen.job_title = match
            self.screen.page = page
            return json.dumps({"ok": True, "page": page})
        if method == "guide.highlight":
            return json.dumps({"ok": True, "visible": request["anchor"] in self.anchors_on_screen()})
        if method == "guide.press":  # pressed when on screen; the work it starts is a later, scored moment
            if request["anchor"] in self.anchors_on_screen():
                return json.dumps({"ok": True, "pressed": True})
            return json.dumps({"ok": False, "error": f"The {request['anchor']} button isn't on screen."})
        if method == "guide.ask_chat":  # the fixed sample question; its reply is a later, scored moment
            if "chat-message" in self.anchors_on_screen():
                return json.dumps({"ok": True, "sent": True})
            return json.dumps({"ok": False, "error": "There's no chat message box to type in right now."})
        if method == "guide.answer":
            if self.screen.page == PRACTICE_INTERVIEW and self.screen.interview == "active":
                return json.dumps({"ok": True, "submitted": True})
            return json.dumps({"ok": False, "error": "There's no interview answer box to type in right now."})
        page = "other" if self.screen.page == PRACTICE_INTERVIEW else self.screen.page
        return json.dumps({"ok": True, "page": page, "description": self.describe(), "jobTitles": list(SAVED_JOBS)})


class EvalRoom:
    def __init__(self):
        from livekit import rtc

        self.name = "eval-room"
        self.local_participant = EvalBrowser()
        self.remote_participants = {VISITOR: SimpleNamespace(
            identity=VISITOR, kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD, attributes={})}

    def on(self, *_args):
        pass


class EvalRails:
    """Rails' demo guide callbacks, answering like Rails: a fresh 15-minute connection that carries on."""

    async def claim(self, connection_id, *, room_name):
        from demo_guide.client import GuideClaim

        return GuideClaim(seconds_left=900, heartbeat_sequence=0)

    async def heartbeat(self, connection_id, **values):
        from demo_guide.client import GuideHeartbeatReply

        return GuideHeartbeatReply(action="continue")

    async def tour_stop(self, connection_id, **values):
        return {}

    async def finish(self, connection_id, **values):
        return {}

    async def aclose(self):
        pass


class EvalContext:
    def __init__(self):
        self.job = SimpleNamespace(metadata=json.dumps({"demo_guide_connection_id": "eval"}),
                                   room=SimpleNamespace(name="eval-room"))
        self.room = EvalRoom()
        self.shutdown_callbacks = []

    async def connect(self):
        return None

    def add_shutdown_callback(self, callback):
        self.shutdown_callbacks.append(callback)

    def shutdown(self, reason=""):
        pass


# ----- One case -----

async def wait_until_quiet(session, runner, timeout: float = STEP_TIMEOUT_SECONDS) -> None:
    """Wait until the guide has said and run nothing for QUIET_SECONDS (replies code asked for run as
    runner tasks; tool follow-ups as session speech)."""
    loop = asyncio.get_running_loop()
    deadline, quiet_since = loop.time() + timeout, None
    while loop.time() < deadline:
        busy = session.current_speech is not None or bool(runner._tasks)
        quiet_since = None if busy else (quiet_since or loop.time())
        if quiet_since is not None and loop.time() - quiet_since >= QUIET_SECONDS:
            return
        await asyncio.sleep(0.1)


def code_move_call(method: str, payload: dict) -> ToolCall:
    """A screen move code made (a stop start or a walkthrough step), as the tool call it stands for."""
    if method == "guide.navigate":
        arguments = {"page": payload["page"], "job_title": payload.get("jobTitle")}
        return ToolCall(name="go_to", arguments=arguments, output="opened by code", succeeded=True)
    if method == "guide.press":
        return ToolCall(name="press", arguments={"button": payload["anchor"]}, output="pressed by code", succeeded=True)
    if method == "guide.ask_chat":
        return ToolCall(name="ask_chat", output="asked by code", succeeded=True)
    return ToolCall(name="highlight", arguments={"anchor": payload["anchor"]}, output="highlighted by code",
                    succeeded=True)


async def run_case(case: GuideCase) -> GuideResult:
    from livekit.agents import AgentSession

    from demo_guide.agent import MAX_TOOL_STEPS, run_demo_guide
    from demo_guide.usage import GuideUsageTotals
    from demo_guide.worker import guide_answer_model

    class TextSession(AgentSession):
        async def start(self, agent, *, room=None, record=False, room_options=None):
            return await super().start(agent)

    session = TextSession(llm=guide_answer_model(), max_tool_steps=MAX_TOOL_STEPS)
    calls: list[ToolCall] = []
    said: list[str] = []
    session.on("function_tools_executed", lambda event: calls.extend(
        ToolCall(name=call.name, arguments=json.loads(call.arguments or "{}"), output=str(output.output),
                 error=output.is_error,
                 succeeded=call_succeeded(call.name, json.loads(call.arguments or "{}"), str(output.output),
                                          output.is_error))
        for call, output in event.zipped()))
    session.on("conversation_item_added", lambda event: said.append(event.item.text_content or "")
               if getattr(event.item, "role", None) == "assistant" else None)
    ctx = EvalContext()
    browser = ctx.room.local_participant
    try:
        # Each case plays one scored moment, so the tour never moves on by itself.
        await run_demo_guide(ctx, rails=EvalRails(), make_session=lambda: session, tick_seconds=3600,
                             heartbeat_seconds=3600, auto_advance_seconds=3600)
        runner = session.current_agent._runner
        # The visitor has clicked on the page, so the browser plays sound and the opening can start.
        await browser.rpc_methods["guide.sound_on"](SimpleNamespace(caller_identity=VISITOR, payload=""))
        await wait_until_quiet(session, runner)  # the real opening (welcome stop) is said first
        if case.stop != runner.tour.stop:
            # As a skip would (swaps in the stop's instructions), without its walkthrough: the case's
            # `guide_said` stands for where the walkthrough had got to.
            await runner._move_on(case.stop, walk=False)
        browser.screen = SimpleNamespace(**case.screen.model_dump())
        if case.screen.job_title:
            runner._job_title = case.screen.job_title  # the saved job the tour has been showing
        if case.guide_said:
            chat_ctx = session.current_agent.chat_ctx.copy()
            chat_ctx.add_message(role="assistant", content=case.guide_said)
            await session.current_agent.update_chat_ctx(chat_ctx)
        calls.clear()
        said.clear()
        moves_before = len(runner.screen_moves)
        step = case.step
        if step.say is not None:
            await asyncio.wait_for(session.run(user_input=step.say), STEP_TIMEOUT_SECONDS)
        elif step.press_next:
            await browser.rpc_methods["guide.next"](SimpleNamespace(caller_identity=VISITOR, payload=""))
        else:
            field_name, value = SCREEN_AFTER_WORK.get((step.work, step.status), (None, None))
            if field_name is not None:  # the page shows the change before the browser reports it
                setattr(browser.screen, field_name, value)
            if step.work == "interview" and step.status in ("preparing", "ready", "active"):
                browser.screen.page, browser.screen.job_title = PRACTICE_INTERVIEW, None  # Start interview opened it
            payload = json.dumps({"work": step.work, "status": step.status})
            await browser.rpc_methods["guide.work_update"](SimpleNamespace(caller_identity=VISITOR, payload=payload))
        await wait_until_quiet(session, runner)
        totals = GuideUsageTotals.from_model_usage(session.usage.model_usage)
        # Screen moves code made at a stop start count as the moment's screen actions, like the model's own.
        code_moves = [code_move_call(method, payload) for method, payload in runner.screen_moves[moves_before:]]
        return GuideResult(calls=[*code_moves, *calls], said=" ".join(text for text in said if text).strip(),
                           stop_after=runner.tour.stop, cost_microdollars=totals.cost_microdollars())
    finally:
        for callback in ctx.shutdown_callbacks:
            await callback()
        await session.aclose()


def run_demo_guide_evals():
    from demo_guide.settings import ANSWER_MODEL
    from evals.telemetry import evaluate_dataset
    from settings import load_settings

    settings = load_settings()
    costs = JudgeCosts()
    judge = GuideAnswerJudge(model=settings.eval_judge_model, model_name=settings.eval_judge_model,
                             timeout_seconds=settings.llm_run_timeout_seconds, costs=costs)

    def load():
        dataset = load_demo_guide_dataset()
        dataset.add_evaluator(judge)
        return dataset

    report = evaluate_dataset(load, run_case, name="evals.demo_guide",
                              metadata={"model": f"openai:{ANSWER_MODEL}", "judge_model": settings.eval_judge_model,
                                        "judge_prompt_version": DEMO_GUIDE_JUDGE_PROMPT_VERSION},
                              version=DEMO_GUIDE_PROMPT_VERSION, max_concurrency=2,
                              print_options={"include_input": False, "include_output": True, "include_reasons": True,
                                             "include_durations": True})
    print_costs(sum(case.output.cost_microdollars for case in report.cases), costs, settings.eval_judge_model)
    if report.failures or any(case.evaluator_failures for case in report.cases):
        raise RuntimeError("Demo guide evaluation had execution or evaluator failures")
    return report


def print_costs(answer_microdollars: int, costs: JudgeCosts, judge_model: str) -> None:
    judge = f"US${costs.microdollars / 1_000_000:.4f}"
    if costs.unpriced_calls:
        judge += f" (plus {costs.unpriced_calls} call(s) to {judge_model}, which has no price in llm/model_prices.py)"
    print(f"Answer model cost: US${answer_microdollars / 1_000_000:.4f}. Judge cost: {judge}. "
          f"Total known: US${(answer_microdollars + costs.microdollars) / 1_000_000:.4f}")


def canned_judge_model() -> FunctionModel:
    """A judge stand-in for --offline: returns 1.0 for every rubric the prompt asks for."""

    def judge(messages, info: AgentInfo) -> ModelResponse:
        prompt = messages[-1].parts[-1].content
        rubrics = prompt.split("<rubrics>\n", 1)[1].split("\n</rubrics>", 1)[0]
        names = [line[2:].split(":", 1)[0] for line in rubrics.splitlines() if line.startswith("- ")]
        scores = [{"name": name, "score": 1.0, "reason": "Offline stand-in score."} for name in names]
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"scores": scores})])

    return FunctionModel(judge)


def run_offline() -> None:
    print("Offline fixture/evaluator checks only; the guide and the judge are not measured.")
    dataset = load_demo_guide_dataset()
    costs = JudgeCosts()
    dataset.add_evaluator(GuideAnswerJudge(model=canned_judge_model(), model_name="offline", timeout_seconds=10,
                                           costs=costs))
    expected = {case.name: offline_result(case.metadata) for case in dataset.cases}
    by_inputs = {case.inputs.model_dump_json(): case.name for case in dataset.cases}
    report = dataset.evaluate_sync(lambda inputs: expected[by_inputs[inputs.model_dump_json()]], max_concurrency=1)
    report.print(include_input=False, include_output=False, include_durations=False)
    print(f"No paid model calls; the canned judge scored {costs.unpriced_calls} case(s).")
    failed = [case.name for case in report.cases if case.evaluator_failures or any(
        not (result.value is True or result.value == 1.0) for result in
        [*case.assertions.values(), *case.scores.values()])]
    if report.failures or failed:
        raise SystemExit(f"Offline checks failed: {failed or [failure.name for failure in report.failures]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true",
                        help="Check fixtures and evaluators without the answer model or a paid judge")
    if parser.parse_args().offline:
        run_offline()
    else:
        run_demo_guide_evals()
