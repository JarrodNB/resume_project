"""Judge what a live interview candidate meant by their newest spoken turn.

The live interview controller (live_interviews/controller.py) asks this small text agent once per
candidate turn: are they still answering, done, asking the interviewer something, asking for a hint,
choosing at the menu, and so on. It answers with a `LiveTurnDecision`; the controller then decides
the next step in code. The agent has no tools, never talks to the candidate and saves nothing.

Limits: one model request with no fallback and no output retry, a few seconds at most (the
candidate is waiting in silence), minimal thinking. The OpenAI model is built once per process
(`live_turn_decider_model`) so its HTTP connection stays open between decisions; a fresh model per
run opened a new TLS connection each time, and the first decision of an interview timed out.
`warm_live_turn_decider` opens that connection at the start of an interview with a free request. Spoken interview turns are an approved
no-classifier exception to injection screening (screening/AGENTS.md); the input guard only checks
that the exact rendered prompt is sent and is within the prompt limit. Known contact details are
masked on the request. Traces keep token counts and cost but never the spoken text
(`include_content=False`).
"""

import asyncio

from pydantic_ai import Agent
from pydantic_ai.agent import AgentRunResult
from pydantic_ai.capabilities import Hooks
from pydantic_ai.models import Model
from pydantic_ai.models.instrumented import InstrumentationSettings
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.settings import ModelSettings, ThinkingLevel
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness import InputGuardrail

from privacy.contact_mask import _mask_request, _unmask_response
from prompts.live_turn_decider import (
    LIVE_TURN_DECIDER_INSTRUCTIONS,
    LIVE_TURN_DECIDER_PROMPT_VERSION,
)
from schemas.live_turn_decision import LiveTurnDecision
from telemetry.tracing import record_prompt_version
from text_limits import MAX_PROMPT_TEXT

_models: dict[str, OpenAIResponsesModel] = {}


def live_turn_decider_model(model_name: str) -> OpenAIResponsesModel:
    """The process's one OpenAI model for `model_name` (for example "gpt-6-luna"), built on first
    use. The same model class and name as the "openai:<name>" string, so traces and their cost
    are unchanged; reusing it keeps its HTTP connection alive between decisions."""
    if model_name not in _models:
        _models[model_name] = OpenAIResponsesModel(model_name)
    return _models[model_name]


async def warm_live_turn_decider(model_name: str) -> None:
    """Open the decider's connection to OpenAI with a free request (reading the model's details),
    so the first decision does not pay for the connection. Raises on failure; callers ignore it."""
    await live_turn_decider_model(model_name).client.models.retrieve(model_name)


def make_live_turn_decider(prompt: str) -> Agent[None, LiveTurnDecision]:
    """A fresh single-run agent whose input guard accepts exactly `prompt`."""
    async def exact_prompt(_ctx, final_prompt) -> bool:
        if final_prompt != prompt or len(prompt) > MAX_PROMPT_TEXT:
            raise ValueError("Live turn decider input changed or is too long")
        return True

    agent = Agent(name="live_turn_decider", output_type=LiveTurnDecision, instructions=LIVE_TURN_DECIDER_INSTRUCTIONS,
                  defer_model_check=True, retries=0,
                  capabilities=[Hooks(before_model_request=_mask_request, after_model_request=_unmask_response),
                                InputGuardrail(guard=exact_prompt)])
    # Spoken words stay out of traces, as for the rest of the live interview; usage and cost stay.
    agent.instrument = InstrumentationSettings(include_content=False)
    return agent


async def decide_live_turn(prompt: str, *, model: Model | str, thinking: ThinkingLevel,
                           timeout_seconds: float) -> AgentRunResult[LiveTurnDecision]:
    """Run one decision; returns Pydantic AI's run result (`output` and `usage`).

    Raises TimeoutError past `timeout_seconds`, and the provider's or Pydantic AI's error when the
    request fails or the output is invalid; the caller falls back to a safe step."""
    async with asyncio.timeout(timeout_seconds):
        with record_prompt_version(LIVE_TURN_DECIDER_PROMPT_VERSION):
            return await make_live_turn_decider(prompt).run(
                prompt, model=model, model_settings=ModelSettings(thinking=thinking, max_tokens=400),
                usage_limits=UsageLimits(request_limit=1, tool_calls_limit=0, output_tokens_limit=400))
