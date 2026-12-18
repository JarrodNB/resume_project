"""Turn the demo guide's running provider usage into the priced deltas each heartbeat reports.

The guide is a cascade of three models (demo_guide/settings.py), and LiveKit's
`AgentSession.usage` keeps running totals for each: the answer model's tokens (`LLMModelUsage`),
the transcription model's audio seconds (`STTModelUsage`, priced per minute like live interviews)
and the speech model's tokens (`TTSModelUsage`: text in, generated audio out). The reporter keeps
the totals Rails last acknowledged; a heartbeat reports only what is new since then, one entry per
model in the shape Rails' live bills take. Each delta is priced from the AI service's price table
(llm/model_prices.py). Anything without a known price (another model, token-billed transcription,
speech with characters but no token counts) is reported without a cost, which keeps it unknown on
the ledger instead of free. No text ever passes through here, only counts.
"""

import math
from dataclasses import dataclass, fields
from decimal import ROUND_CEILING, Decimal

from livekit.agents.metrics import LLMModelUsage, STTModelUsage, TTSModelUsage
from pydantic_ai.usage import RunUsage

from demo_guide.settings import ANSWER_MODEL, SPEECH_MODEL, TRANSCRIPTION_MODEL
from live_interviews.settings import TRANSCRIPTION_MICRODOLLARS_PER_MINUTE
from llm.model_prices import estimate_cost_microdollars


@dataclass(frozen=True)
class GuideUsageTotals:
    """Running usage counts of one tour. Cached and cache-write counts are included in input counts."""

    answer_input_tokens: int = 0
    answer_cached_input_tokens: int = 0
    answer_cache_write_tokens: int = 0
    answer_output_tokens: int = 0
    unpriced_answer_tokens: int = 0  # tokens of any other text model (none is expected)
    transcription_seconds: float = 0.0
    transcription_tokens: int = 0  # token-billed transcription has no known price
    speech_input_tokens: int = 0
    speech_output_tokens: int = 0
    speech_characters: int = 0

    @classmethod
    def from_model_usage(cls, model_usage: list) -> "GuideUsageTotals":
        """Sum `AgentSession.usage.model_usage`."""
        counts = {field.name: 0 for field in fields(cls)}
        counts["transcription_seconds"] = 0.0
        for usage in model_usage:
            if isinstance(usage, LLMModelUsage):
                if usage.model != ANSWER_MODEL:
                    counts["unpriced_answer_tokens"] += usage.input_tokens + usage.output_tokens
                    continue
                counts["answer_input_tokens"] += usage.input_tokens
                counts["answer_cached_input_tokens"] += usage.input_cached_tokens
                counts["answer_cache_write_tokens"] += usage.input_cache_creation_tokens
                counts["answer_output_tokens"] += usage.output_tokens
            elif isinstance(usage, STTModelUsage) and usage.model == TRANSCRIPTION_MODEL:
                counts["transcription_seconds"] += usage.audio_duration
                counts["transcription_tokens"] += usage.input_tokens + usage.output_tokens
            elif isinstance(usage, TTSModelUsage) and usage.model == SPEECH_MODEL:
                counts["speech_input_tokens"] += usage.input_tokens
                counts["speech_output_tokens"] += usage.output_tokens
                counts["speech_characters"] += usage.characters_count
        return cls(**counts)

    def minus(self, earlier: "GuideUsageTotals") -> "GuideUsageTotals":
        """The usage added since `earlier` (the totals Rails last acknowledged)."""
        return GuideUsageTotals(**{field.name: getattr(self, field.name) - getattr(earlier, field.name)
                                   for field in fields(self)})

    def _answer_cost(self) -> int | None:
        if self.unpriced_answer_tokens:
            return None
        try:
            return estimate_cost_microdollars(f"openai:{ANSWER_MODEL}", RunUsage(
                input_tokens=self.answer_input_tokens, cache_read_tokens=self.answer_cached_input_tokens,
                cache_write_tokens=self.answer_cache_write_tokens, output_tokens=self.answer_output_tokens))
        except (KeyError, ValueError):
            return None

    def _transcription_cost(self) -> int | None:
        if self.transcription_tokens:
            return None
        seconds = Decimal(str(self.transcription_seconds))
        return int((seconds * TRANSCRIPTION_MICRODOLLARS_PER_MINUTE / 60).to_integral_value(rounding=ROUND_CEILING))

    def _speech_cost(self) -> int | None:
        if self.speech_characters and not self.speech_output_tokens:
            return None  # speech was made but its token counts never came back
        try:
            return estimate_cost_microdollars(f"openai:{SPEECH_MODEL}", RunUsage(
                input_tokens=self.speech_input_tokens, output_tokens=self.speech_output_tokens))
        except (KeyError, ValueError):
            return None

    def cost_microdollars(self) -> int:
        """The known cost of all three models, for the session span (unknown parts add nothing)."""
        return (self._answer_cost() or 0) + (self._transcription_cost() or 0) + (self._speech_cost() or 0)


def heartbeat_usage(current: GuideUsageTotals, acknowledged: GuideUsageTotals) -> list[dict]:
    """The heartbeat's `usage` list: one priced delta per model that used anything new."""
    delta = current.minus(acknowledged)
    entries = []
    if delta.answer_input_tokens or delta.answer_output_tokens or delta.unpriced_answer_tokens:
        entries.append(_priced({"model": ANSWER_MODEL, "input_tokens": delta.answer_input_tokens,
                                "cached_input_tokens": delta.answer_cached_input_tokens,
                                "output_tokens": delta.answer_output_tokens}, delta._answer_cost()))
    if delta.transcription_seconds > 0 or delta.transcription_tokens:
        entries.append(_priced({"model": TRANSCRIPTION_MODEL,
                                "audio_milliseconds": math.ceil(max(delta.transcription_seconds, 0) * 1000)},
                               delta._transcription_cost()))
    if delta.speech_input_tokens or delta.speech_output_tokens or delta.speech_characters:
        entries.append(_priced({"model": SPEECH_MODEL, "input_tokens": delta.speech_input_tokens,
                                "output_tokens": delta.speech_output_tokens}, delta._speech_cost()))
    return entries


def _priced(entry: dict, cost: int | None) -> dict:
    return entry if cost is None else {**entry, "cost_microdollars": cost}
