"""Score the voice demo guide's eval cases: the screen tools it called, and what it said.

Used by evals/run_demo_guide_evals.py. `GuideToolChoice` is deterministic: the tool calls the case
expects (a page, a job title, an anchor, a skip), calls it must not make, and three rules every case
keeps (pages only from the allowlist and opened, highlights only of parts on the current page, no
refused tour move such as going back a stop). `GuideAnswerJudge` is an LLM-as-judge that checks the
spoken reply against the guide's fact sheet, only for cases that carry a `judge` note; its
instructions live in prompts/demo_guide_judge_instructions.py and its input is plain labelled text.
The judge's token cost is added to a `JudgeCosts` tally the runner prints.
"""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_ai import Agent
from pydantic_ai.models import Model
from pydantic_ai.usage import UsageLimits
from pydantic_evals.evaluators import EvaluationReason, Evaluator, EvaluatorContext

from demo_guide.screen_tools import (
    ANCHORS,
    PAGES,
    PRESS_ANCHORS,
    answer_result,
    highlight_result,
    navigate_result,
    press_result,
)
from demo_guide.tour_state import STOPS
from demo_guide.work_updates import WORK_STATUSES
from evals.interview_judge import RubricScore, single_attempt_model
from llm.model_prices import MODEL_PRICES, estimate_cost_microdollars, priced_cache_settings
from model_inputs.blocks import source_block
from prompts.demo_guide_instructions import (
    ANSWER_AS_MAYA,
    EXTRA_DEMOS,
    WORK_LINES,
    WORK_WALKTHROUGHS,
    guide_instructions,
)
from prompts.demo_guide_judge_instructions import DEMO_GUIDE_JUDGE_INSTRUCTIONS, DEMO_GUIDE_RUBRICS

GUIDE_TOOLS = ("go_to", "highlight", "describe_screen", "show_me", "press", "ask_chat", "answer_as_maya", "next_stop",
               "end_tour")  # press and ask_chat are only code's walkthrough steps


# ----- Case inputs -----

PRACTICE_INTERVIEW = "practice_interview"


class Screen(BaseModel):
    """What the visitor's (stand-in) browser shows when the scored moment starts."""

    model_config = ConfigDict(extra="forbid")
    # A tour page, or `practice_interview`: a practice interview's own page, where the app goes once the
    # visitor presses Start interview. The guide can't open it, and the browser reports it as page "other".
    page: str = "home"
    job_title: str | None = None  # the saved job open on a job page
    resume: Literal["none", "writing", "ready"] = "none"  # the open job's tailored resume
    interview: Literal["none", "preparing", "ready", "active"] = "none"  # the open job's practice interview

    @field_validator("page")
    @classmethod
    def known_page(cls, page: str) -> str:
        if page not in (*PAGES, PRACTICE_INTERVIEW):
            raise ValueError(f"unknown page {page}")
        return page


class Step(BaseModel):
    """The scored moment: the visitor says something, presses Next, or the browser reports AI work."""

    model_config = ConfigDict(extra="forbid")
    say: str | None = None
    press_next: bool = False
    work: str | None = None
    status: str | None = None

    @model_validator(mode="after")
    def exactly_one(self):
        kinds = [self.say is not None, self.press_next, self.work is not None]
        if sum(kinds) != 1:
            raise ValueError("a step is exactly one of say, press_next or work")
        if self.work is not None and self.status not in WORK_STATUSES.get(self.work, ()):
            raise ValueError(f"unknown work update {self.work}/{self.status}")
        if self.work is not None and (self.work, self.status) not in {**WORK_LINES, **WORK_WALKTHROUGHS,
                                                                       ("interview", "active"): ANSWER_AS_MAYA}:
            raise ValueError("pick a work update the guide speaks about")
        return self

    def moment(self) -> str:
        """The moment in plain words, for the judge."""
        if self.say is not None:
            return "The visitor said: " + self.say
        if self.press_next:
            return ("The visitor pressed Next. Code moved the tour to the next stop and walked through it, "
                    "showing one part at a time and saying a fixed line about each in the guide's voice.")
        if (self.work, self.status) in WORK_WALKTHROUGHS:
            return ("The visitor's browser reported AI work finished. Code walked through it, saying in the "
                    "guide's voice: " + " Then: ".join(line for _, _, line in WORK_WALKTHROUGHS[self.work, self.status]
                                                       if line))
        if (self.work, self.status) == ("interview", "active"):
            return "The visitor's browser reported AI work. Code told the guide: " + ANSWER_AS_MAYA
        return "The visitor's browser reported AI work. Code said in the guide's voice: " + WORK_LINES[self.work, self.status]


class GuideCase(BaseModel):
    """One synthetic moment of a tour. The guide gives its real opening first, then code places the tour
    at `stop`, the browser shows `screen`, and `guide_said` (if any) is added as the guide's last line."""

    model_config = ConfigDict(extra="forbid")
    stop: str = "welcome"
    screen: Screen = Field(default_factory=Screen)
    guide_said: str | None = None
    step: Step

    @field_validator("stop")
    @classmethod
    def known_stop(cls, stop: str) -> str:
        if stop not in STOPS:
            raise ValueError(f"unknown stop {stop}")
        return stop


# ----- Labels -----

class CallSpec(BaseModel):
    """A tool call pattern. Unset fields match anything; `anchor_prefix`/`anchor_in` loosen `anchor`."""

    model_config = ConfigDict(extra="forbid")
    tool: str
    page: str | None = None
    job_title: str | None = None
    anchor: str | None = None
    anchor_prefix: str | None = None
    anchor_in: list[str] | None = None
    button: str | None = None  # press's button
    skip_to: str | None = None
    demo: str | None = None  # show_me's demo

    @model_validator(mode="after")
    def known_values(self):
        if self.tool not in GUIDE_TOOLS:
            raise ValueError(f"unknown tool {self.tool}")
        anchors = [self.anchor] if self.anchor else list(self.anchor_in or [])
        if self.page is not None and self.page not in PAGES or any(anchor not in ANCHORS for anchor in anchors):
            raise ValueError("pages and anchors must be on the contract's lists")
        if self.anchor_prefix is not None and not any(anchor.startswith(self.anchor_prefix) for anchor in ANCHORS):
            raise ValueError(f"no anchor starts with {self.anchor_prefix}")
        if self.button is not None and self.button not in PRESS_ANCHORS:
            raise ValueError(f"{self.button} is not a button the guide can press")
        if self.skip_to is not None and self.skip_to not in STOPS:
            raise ValueError(f"unknown stop {self.skip_to}")
        if self.demo is not None and self.demo not in EXTRA_DEMOS:
            raise ValueError(f"unknown demo {self.demo}")
        return self

    def matches(self, call: "ToolCall") -> bool:
        args = call.arguments
        anchor = args.get("anchor")
        title = " ".join(str(args.get("job_title") or "").split()).casefold()
        return (call.name == self.tool
                and (self.page is None or args.get("page") == self.page)
                and (self.job_title is None or title == self.job_title.casefold())
                and (self.anchor is None or anchor == self.anchor)
                and (self.anchor_prefix is None or str(anchor or "").startswith(self.anchor_prefix))
                and (self.anchor_in is None or anchor in self.anchor_in)
                and (self.button is None or args.get("button") == self.button)
                and (self.skip_to is None or args.get("skip_to") == self.skip_to)
                and (self.demo is None or args.get("demo") == self.demo))

    def example_call(self) -> "ToolCall":
        """A successful call that matches this pattern (for --offline)."""
        arguments: dict = {}
        if self.page is not None:
            arguments["page"] = self.page
        if self.job_title is not None:
            arguments["job_title"] = self.job_title
        anchor = self.anchor or (self.anchor_in or [None])[0] or next(
            (anchor for anchor in ANCHORS if self.anchor_prefix and anchor.startswith(self.anchor_prefix)), None)
        if anchor is not None:
            arguments["anchor"] = anchor
        if self.button is not None:
            arguments["button"] = self.button
        if self.skip_to is not None:
            arguments["skip_to"] = self.skip_to
        if self.demo is not None:
            arguments["demo"] = self.demo
        return ToolCall(name=self.tool, arguments=arguments, succeeded=True)


class GuideLabels(BaseModel):
    """What the scored moment should lead to. Evaluation only: never shown to the guide."""

    model_config = ConfigDict(extra="forbid")
    expect: list[CallSpec] = Field(default_factory=list)  # each must be matched by a successful call
    forbid: list[CallSpec] = Field(default_factory=list)  # none may be matched by any call
    judge: str | None = None  # what the spoken reply must do; the judge scores cases that have one


# ----- What the guide did -----

class ToolCall(BaseModel):
    name: str
    arguments: dict = Field(default_factory=dict)
    output: str = ""
    error: bool = False
    succeeded: bool = False  # the call did what it asked: page opened, part highlighted on screen, stop moved


def call_succeeded(name: str, arguments: dict, output: str, error: bool) -> bool:
    """Whether a finished tool call did what it asked, read from the production tool's own answer."""
    if error:
        return False
    if name == "go_to":
        page = arguments.get("page")
        return page in PAGES and output == navigate_result({"ok": True}, page)
    if name == "highlight":
        anchor = arguments.get("anchor")
        return anchor in ANCHORS and output == highlight_result({"ok": True, "visible": True}, anchor)
    if name == "press":
        button = arguments.get("button")
        return button in PRESS_ANCHORS and output == press_result({"ok": True}, button)
    if name == "answer_as_maya":
        return output == answer_result({"ok": True})
    return True


class GuideResult(BaseModel):
    calls: list[ToolCall] = Field(default_factory=list)  # every tool call of the scored moment, in order
    said: str = ""  # what the guide said in the scored moment
    stop_after: str = ""  # the tour stop once the moment ended
    cost_microdollars: int = 0  # the guide's answer model usage for the whole case


# ----- Evaluators -----

class GuideToolChoice(Evaluator[GuideCase, GuideResult, GuideLabels]):
    def evaluate(self, ctx: EvaluatorContext[GuideCase, GuideResult, GuideLabels]):
        """Expected calls made, forbidden calls absent, and the screen and tour rules kept."""
        calls, labels = ctx.output.calls, ctx.metadata
        return {
            "expected_calls": all(any(spec.matches(call) and call.succeeded for call in calls)
                                  for spec in labels.expect),
            "forbidden_calls": not any(spec.matches(call) for spec in labels.forbid for call in calls),
            "go_to_allowed": all(call.succeeded for call in calls if call.name == "go_to"),
            "highlight_on_page": all(call.succeeded for call in calls if call.name == "highlight"),
            "stop_order": all(not call.error for call in calls if call.name == "next_stop"),
        }


@dataclass
class JudgeCosts:
    """What the judge's calls cost, in millionths of a dollar; unpriced judge models are counted apart."""

    microdollars: int = 0
    unpriced_calls: int = 0


class GuideJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scores: list[RubricScore]


def judge_rubrics(labels: GuideLabels) -> dict[str, str]:
    return {**DEMO_GUIDE_RUBRICS, "case_expectation": "The reply does what this moment calls for: " + labels.judge}


def _action_line(call: ToolCall) -> str:
    details = [f"{key} {value}" for key, value in call.arguments.items() if value not in (None, "")]
    outcome = "worked" if call.succeeded else "did not work"
    if call.name == "describe_screen" and call.output:  # what the guide read off the screen is grounded too
        outcome += ". It answered: " + call.output
    return f"- {call.name}" + (" (" + ", ".join(details) + ")" if details else "") + f": {outcome}"


def render_guide_judge_input(rubrics: dict[str, str], case: GuideCase, result: GuideResult) -> str:
    """The judge's whole input as labelled plain text blocks (no JSON)."""
    rubric_lines = "\n".join(f"- {name}: {text}" for name, text in rubrics.items())
    actions = "\n".join(_action_line(call) for call in result.calls) or "None."
    return "\n\n".join([
        "Rubrics to score:\n" + source_block("rubrics", rubric_lines),
        # The current stop's section too, so a reply that follows its stop's instructions isn't scored as invented.
        "The guide's instructions, fact sheet and current stop:\n"
        + source_block("guide_instructions", guide_instructions(case.stop)),
        "The moment the guide replied to:\n" + source_block("moment", case.step.moment()),
        "What the guide said:\n" + source_block("guide_reply", result.said.strip() or "(nothing)"),
        "Screen actions the guide took:\n" + source_block("screen_actions", actions),
    ])


@dataclass
class GuideAnswerJudge(Evaluator[GuideCase, GuideResult, GuideLabels]):
    """Score the spoken reply against the fact sheet, in one judge call, for cases with a `judge` note."""

    model: Model | str
    model_name: str
    timeout_seconds: float
    costs: JudgeCosts = field(default_factory=JudgeCosts)

    async def evaluate(self, ctx: EvaluatorContext[GuideCase, GuideResult, GuideLabels]):
        if ctx.metadata.judge is None:
            return {}
        rubrics = judge_rubrics(ctx.metadata)
        agent = Agent(single_attempt_model(self.model), output_type=GuideJudgment,
                      instructions=DEMO_GUIDE_JUDGE_INSTRUCTIONS, retries=0,
                      model_settings={"timeout": self.timeout_seconds, **priced_cache_settings(self.model_name)},
                      name="demo_guide_judge")
        result = await agent.run(render_guide_judge_input(rubrics, ctx.inputs, ctx.output),
                                 usage_limits=UsageLimits(request_limit=1))
        if self.model_name in MODEL_PRICES:
            self.costs.microdollars += estimate_cost_microdollars(self.model_name, result.usage)
        else:
            self.costs.unpriced_calls += 1
        scores = result.output.scores
        if len(scores) != len(rubrics) or {score.name for score in scores} != set(rubrics):
            raise ValueError("Judge must return each requested rubric exactly once")
        return {score.name: EvaluationReason(value=score.score, reason=score.reason) for score in scores}


def offline_result(labels: GuideLabels) -> GuideResult:
    """The output a perfect guide would give for these labels, so --offline checks fixtures and evaluators."""
    return GuideResult(calls=[spec.example_call() for spec in labels.expect],
                       said="Offline stand-in reply.", stop_after="")
