"""Turn a live interview's running provider usage into the priced deltas each heartbeat reports.

LiveKit's `AgentSession.usage` keeps running totals per model: the realtime model's tokens
(`LLMModelUsage`, with audio, text and cached-read splits) and its separately billed input
transcription (`STTModelUsage`, audio seconds, priced per minute). The turn decider (a small
Pydantic AI text agent, agents/live_turn_decider_agent.py) runs outside LiveKit, so the runner adds
up its runs here (`LiveDeciderUsage`). The runner keeps the totals Rails last acknowledged; a
heartbeat reports only what is new since then. Each delta is priced here from
the AI service's price table, so Rails stores a known cost. Anything without a known price (image
tokens, an unexpected model, token-billed transcription) is reported without a cost, which keeps
it unknown on the ledger instead of free. No text ever passes through here, only counts.
"""

import math
from dataclasses import dataclass, fields
from decimal import ROUND_CEILING, Decimal

from livekit.agents.metrics import LLMModelUsage, STTModelUsage
from pydantic_ai.usage import RunUsage

from live_interviews.settings import TRANSCRIPTION_MICRODOLLARS_PER_MINUTE
from llm.model_prices import (
    RealtimeUsage,
    estimate_cost_microdollars,
    estimate_realtime_cost_microdollars,
)

MODEL_FIELDS = ("realtime_model", "transcription_model", "decider_model")
# What a decider run that failed or timed out is priced as: four times a usual run's input (about
# 2,000 tokens) and the most output it may write (`max_tokens` in agents/live_turn_decider_agent.py).
FAILED_RUN_USAGE = RunUsage(input_tokens=8_000, output_tokens=400)


@dataclass
class LiveDeciderUsage:
    """Running totals of the turn decider's runs in one live session, each run priced as it ends.

    A run that failed or timed out may still have been billed with no usage we can see, so it is
    priced as a costly run instead (`FAILED_RUN_USAGE`, or the priciest run so far if that cost
    more), never as free. It used to leave the decider's cost unknown, and then Rails counted the
    whole session at its conservative per-second rate: one timed-out decision (worth a fraction of
    a cent) made a 13.5-minute, US$0.33 interview count as US$0.81 against the live limit. A run
    whose model has no price is still counted as unpriced."""

    model: str
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    cost_microdollars: int = 0
    unpriced_runs: int = 0
    priciest_run_microdollars: int = 0

    def add(self, usage: RunUsage) -> None:
        """Add one finished run's usage."""
        self.input_tokens += usage.input_tokens
        self.cached_input_tokens += usage.cache_read_tokens
        self.output_tokens += usage.output_tokens
        try:
            cost = estimate_cost_microdollars(f"openai:{self.model}", usage)
        except (KeyError, ValueError):
            self.unpriced_runs += 1
            return
        self.cost_microdollars += cost
        self.priciest_run_microdollars = max(self.priciest_run_microdollars, cost)

    def add_failed(self) -> None:
        """Count a run that ended without usage (an error or the time limit) at a costly run's price."""
        try:
            floor = estimate_cost_microdollars(f"openai:{self.model}", FAILED_RUN_USAGE)
        except (KeyError, ValueError):
            self.unpriced_runs += 1
            return
        self.cost_microdollars += max(floor, self.priciest_run_microdollars)


@dataclass(frozen=True)
class LiveUsageTotals:
    """Running usage counts of one live session; cached counts are included in input counts."""

    realtime_model: str = ""
    transcription_model: str = ""
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    text_input_tokens: int = 0
    cached_text_input_tokens: int = 0
    audio_input_tokens: int = 0
    cached_audio_input_tokens: int = 0
    text_output_tokens: int = 0
    audio_output_tokens: int = 0
    unpriced_tokens: int = 0  # realtime tokens with no known price (images, another model)
    transcription_seconds: float = 0.0
    transcription_input_tokens: int = 0  # token-billed transcription has no known price
    transcription_output_tokens: int = 0
    decider_model: str = ""
    decider_input_tokens: int = 0
    decider_cached_input_tokens: int = 0
    decider_output_tokens: int = 0
    decider_cost_microdollars: int = 0
    decider_unpriced_runs: int = 0  # decider runs with no known price (failed, timed out, or unpriced)

    @classmethod
    def from_model_usage(cls, model_usage: list, *, realtime_model: str, transcription_model: str,
                         decider: LiveDeciderUsage | None = None) -> "LiveUsageTotals":
        """Sum `AgentSession.usage.model_usage` and the decider's runs; any other LLM model counts as
        unpriced realtime use."""
        counts = {field.name: 0 for field in fields(cls) if field.name not in MODEL_FIELDS}
        counts["transcription_seconds"] = 0.0
        if decider is not None:
            counts |= {"decider_input_tokens": decider.input_tokens,
                       "decider_cached_input_tokens": decider.cached_input_tokens,
                       "decider_output_tokens": decider.output_tokens,
                       "decider_cost_microdollars": decider.cost_microdollars,
                       "decider_unpriced_runs": decider.unpriced_runs}
        for usage in model_usage:
            if isinstance(usage, LLMModelUsage):
                counts["input_tokens"] += usage.input_tokens
                counts["cached_input_tokens"] += usage.input_cached_tokens
                counts["output_tokens"] += usage.output_tokens
                if usage.model != realtime_model:
                    counts["unpriced_tokens"] += usage.input_tokens + usage.output_tokens
                    continue
                counts["text_input_tokens"] += usage.input_text_tokens
                counts["cached_text_input_tokens"] += usage.input_cached_text_tokens
                counts["audio_input_tokens"] += usage.input_audio_tokens
                counts["cached_audio_input_tokens"] += usage.input_cached_audio_tokens
                counts["text_output_tokens"] += usage.output_text_tokens
                counts["audio_output_tokens"] += usage.output_audio_tokens
                counts["unpriced_tokens"] += usage.input_image_tokens
            elif isinstance(usage, STTModelUsage) and usage.model == transcription_model:
                counts["transcription_seconds"] += usage.audio_duration
                counts["transcription_input_tokens"] += usage.input_tokens
                counts["transcription_output_tokens"] += usage.output_tokens
        return cls(realtime_model=realtime_model, transcription_model=transcription_model,
                   decider_model=decider.model if decider else "", **counts)

    def minus(self, earlier: "LiveUsageTotals") -> "LiveUsageTotals":
        """The usage added since `earlier` (the totals Rails last acknowledged)."""
        return LiveUsageTotals(**{name: getattr(self, name) for name in MODEL_FIELDS}, **{
            field.name: getattr(self, field.name) - getattr(earlier, field.name)
            for field in fields(self) if field.name not in MODEL_FIELDS})

    def _realtime_cost(self) -> int | None:
        if self.unpriced_tokens:
            return None
        try:
            return estimate_realtime_cost_microdollars(f"openai:{self.realtime_model}", RealtimeUsage(
                text_input_tokens=self.text_input_tokens - self.cached_text_input_tokens,
                cached_text_input_tokens=self.cached_text_input_tokens,
                audio_input_tokens=self.audio_input_tokens - self.cached_audio_input_tokens,
                cached_audio_input_tokens=self.cached_audio_input_tokens,
                text_output_tokens=self.text_output_tokens, audio_output_tokens=self.audio_output_tokens))
        except (KeyError, ValueError):
            return None

    def _transcription_cost(self) -> int | None:
        if self.transcription_input_tokens or self.transcription_output_tokens:
            return None
        seconds = Decimal(str(self.transcription_seconds))
        return int((seconds * TRANSCRIPTION_MICRODOLLARS_PER_MINUTE / 60).to_integral_value(rounding=ROUND_CEILING))

    def cost_microdollars(self) -> int:
        """The known realtime and transcription cost, for the session span (unknown parts add
        nothing). The decider's cost is left out: its own Pydantic AI spans in the same trace
        already carry it, and adding it here would count it twice."""
        return (self._realtime_cost() or 0) + (self._transcription_cost() or 0)


def heartbeat_usage(current: LiveUsageTotals, acknowledged: LiveUsageTotals) -> list[dict]:
    """The heartbeat's `usage` list: one priced delta per model that used anything new."""
    delta = current.minus(acknowledged)
    entries = []
    if delta.input_tokens or delta.output_tokens:
        entry = {"model": current.realtime_model, "input_tokens": delta.input_tokens,
                 "cached_input_tokens": delta.cached_input_tokens, "output_tokens": delta.output_tokens}
        cost = delta._realtime_cost()
        if cost is not None:
            entry["cost_microdollars"] = cost
        entries.append(entry)
    if delta.transcription_seconds > 0 or delta.transcription_input_tokens or delta.transcription_output_tokens:
        entry = {"model": current.transcription_model}
        if delta.transcription_seconds > 0:
            entry["audio_milliseconds"] = math.ceil(delta.transcription_seconds * 1000)
        if delta.transcription_input_tokens or delta.transcription_output_tokens:
            entry |= {"input_tokens": delta.transcription_input_tokens, "output_tokens": delta.transcription_output_tokens}
        cost = delta._transcription_cost()
        if cost is not None:
            entry["cost_microdollars"] = cost
        entries.append(entry)
    if (delta.decider_input_tokens or delta.decider_output_tokens or delta.decider_cost_microdollars
            or delta.decider_unpriced_runs):
        entry = {"model": current.decider_model, "input_tokens": delta.decider_input_tokens,
                 "cached_input_tokens": delta.decider_cached_input_tokens, "output_tokens": delta.decider_output_tokens}
        if not delta.decider_unpriced_runs:
            entry["cost_microdollars"] = delta.decider_cost_microdollars
        entries.append(entry)
    return entries
