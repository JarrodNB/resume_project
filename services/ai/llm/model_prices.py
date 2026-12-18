"""
Description: Per-model token prices and the cost estimate reported with every task result
(Rails sums these to enforce each user's monthly budget).
Index:
    - ModelPrice: USD per 1M tokens for uncached input, cached input, and output (audio rates
      only for realtime speech models, whose plain rates are then their text rates)
    - MODEL_PRICES: price table keyed by the Pydantic AI model name (e.g. "openai:gpt-6-luna")
    - estimate_cost_microdollars: cost of one run's usage, in millionths of a dollar
    - RealtimeUsage / estimate_realtime_cost_microdollars: the same for a realtime speech model's
      separately billed audio and text tokens
    - build_model_usage: the ModelUsage entry a result message reports for one agent run
    - reported_model_name: the priced name to bill (the response's model, or the setting)
    - priced_cache_settings: request settings that keep a model's cache writes at the priced lifetime
"""

import math
import re
from typing import NamedTuple

from pydantic_ai.usage import RunUsage

from schemas.model_usage import ModelUsage


class ModelPrice(NamedTuple):
    """USD per 1M tokens. A realtime speech model also has audio rates; its plain rates are text."""

    input: float
    cached_input: float
    output: float
    cache_write: float | None = None
    audio_input: float | None = None
    cached_audio_input: float | None = None
    audio_output: float | None = None


class RealtimeUsage(NamedTuple):
    """Token counts of a realtime speech model. Cached counts are separate from uncached ones."""

    text_input_tokens: int = 0
    cached_text_input_tokens: int = 0
    audio_input_tokens: int = 0
    cached_audio_input_tokens: int = 0
    text_output_tokens: int = 0
    audio_output_tokens: int = 0


# Standard (non-batch) rates from https://developers.openai.com/api/docs/pricing, checked
# 2026-10-02. Missing or unsupported pricing remains unknown rather than free.
MODEL_PRICES: dict[str, ModelPrice] = {
    "openai:gpt-5-mini": ModelPrice(input=0.25, cached_input=0.025, output=2.00),
    # Standard rates from https://developers.openai.com/api/docs/pricing, checked 2026-10-18.
    "openai:gpt-6-luna": ModelPrice(input=0.10, cached_input=0.01, output=0.50, cache_write=0.125),
    # Standard rates from https://developers.openai.com/api/docs/pricing, checked 2026-11-02.
    "openai:gpt-6.1-terra": ModelPrice(input=1.00, cached_input=0.05, output=5.00, cache_write=1.25),
    # The evals' judge model. Standard rates from https://developers.openai.com/api/docs/pricing, checked 2026-12-11.
    "openai:gpt-6.1-sol": ModelPrice(input=2.00, cached_input=0.10, output=10.00, cache_write=2.50),
    "openai:gpt-5": ModelPrice(input=1.25, cached_input=0.125, output=10.00),
    "openai:gpt-5-nano": ModelPrice(input=0.05, cached_input=0.005, output=0.40),
    # The live interviewer's realtime speech model, billed by OpenAI (not LiveKit Inference).
    # Standard rates from https://developers.openai.com/api/docs/pricing, checked 2026-11-28.
    "openai:gpt-realtime-2.1-mini": ModelPrice(input=0.60, cached_input=0.06, output=2.40, audio_input=10.00,
                                               cached_audio_input=0.30, audio_output=20.00),
    # Text to speech: text input tokens, and output tokens that are generated audio. The same rates
    # the spoken interview's speech adapter uses (interviews/audio_providers.py). No cached rate.
    "openai:gpt-4o-mini-tts": ModelPrice(input=0.60, cached_input=0.60, output=12.00),
    # Embeddings bill input tokens only.
    "openai:text-embedding-3-small": ModelPrice(input=0.02, cached_input=0.02, output=0.0),
    # TypeSafe Jev, https://docs.typesafe.ai/models checked 2026-10-05: $0.042 per 1M input
    # tokens ($42 per billion); output is free ("too cheap to meter"). No cached-input rate is
    # published, so cached input uses the input rate. The worker asks for typesafe:jev-1.13.0.
    # The API may report that id as jev-1.13.0. `jev-latest` stays priced so an old env override
    # is not recorded as free.
    "typesafe:jev-latest": ModelPrice(input=0.042, cached_input=0.042, output=0.0),
    "typesafe:jev-1.13.0": ModelPrice(input=0.042, cached_input=0.042, output=0.0),
    "jev-1.13.0": ModelPrice(input=0.042, cached_input=0.042, output=0.0),
    # The current latest alias reports this version; rates checked 2026-10-27.
    "typesafe:jev-1.14.0": ModelPrice(input=0.042, cached_input=0.042, output=0.0),
    "jev-1.14.0": ModelPrice(input=0.042, cached_input=0.042, output=0.0),
}


# Above 272K input tokens these models bill higher rates, which this table does not hold.
# Their cache_write price is the 30-minute rate, so requests must fix that lifetime.
SHORT_CONTEXT_MODELS = {"openai:gpt-6-luna", "openai:gpt-6.1-terra", "openai:gpt-6.1-sol"}
MAX_SHORT_CONTEXT_INPUT_TOKENS = 272_000


def priced_cache_settings(model: str) -> dict:
    """OpenAI request settings that make every cache write the 30-minute kind priced above.

    The pinned Pydantic AI usage mapper keeps total cache writes but drops their 30-minute
    and 12-hour split, so the lifetime is fixed on the request instead. `model` is the
    priced name (e.g. "openai:gpt-6-luna"); other models get no extra settings.
    """
    if model not in SHORT_CONTEXT_MODELS:
        return {}
    return {"openai_service_tier": "default",
            "openai_prompt_cache_options": {"mode": "implicit", "ttl": "30m"}}


def reported_model_name(response_model_name: str, configured_model: str) -> str:
    """Normalize provider names and dated snapshots without disguising an unknown model."""
    if not response_model_name:
        return configured_model
    if response_model_name in MODEL_PRICES:
        return response_model_name
    provider = configured_model.split(":", 1)[0] if ":" in configured_model else ""
    name = response_model_name
    if ":" not in name and provider:
        name = f"{provider}:{name}"
    if name in MODEL_PRICES:
        return name
    snapshot_base = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", name)
    return snapshot_base if snapshot_base in MODEL_PRICES else name


def estimate_cost_microdollars(model: str, usage: RunUsage) -> int:
    """Returns the cost of the usage in micro-dollars, rounded up. Raises KeyError for a model
    without a price."""
    price = MODEL_PRICES[model]
    cached_input_tokens = usage.cache_read_tokens
    writes = usage.cache_write_tokens
    if min(usage.input_tokens, cached_input_tokens, writes, usage.output_tokens) < 0 or (
        cached_input_tokens + writes > usage.input_tokens
    ):
        raise ValueError("Invalid provider token counts")
    if writes and price.cache_write is None:
        raise ValueError("Cache-write price is unknown")
    if model in SHORT_CONTEXT_MODELS and usage.input_tokens > MAX_SHORT_CONTEXT_INPUT_TOKENS:
        raise ValueError("Long-context pricing is unsupported")
    uncached_input_tokens = usage.input_tokens - cached_input_tokens - writes
    # USD per 1M tokens times tokens is exactly micro-dollars.
    cost = (
        uncached_input_tokens * price.input
        + cached_input_tokens * price.cached_input
        + usage.output_tokens * price.output
        + writes * (price.cache_write or 0)
    )
    return math.ceil(cost)


def build_model_usage(model: str, usage: RunUsage) -> ModelUsage:
    """Retains usage when pricing is unavailable, without failing otherwise valid work."""
    try:
        cost = estimate_cost_microdollars(model, usage)
    except (KeyError, ValueError):
        cost = None
    return ModelUsage(
        model=model,
        input_tokens=usage.input_tokens,
        cached_input_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        output_tokens=usage.output_tokens,
        cost_microdollars=cost,
    )


def estimate_realtime_cost_microdollars(model: str, usage: RealtimeUsage) -> int:
    """Returns the cost of a realtime model's usage in micro-dollars, rounded up. Raises KeyError
    for a model without a price and ValueError for one without audio rates or invalid counts."""
    price = MODEL_PRICES[model]
    if price.audio_input is None or price.cached_audio_input is None or price.audio_output is None:
        raise ValueError("Audio prices are unknown")
    if min(usage) < 0:
        raise ValueError("Invalid provider token counts")
    cost = (
        usage.text_input_tokens * price.input
        + usage.cached_text_input_tokens * price.cached_input
        + usage.audio_input_tokens * price.audio_input
        + usage.cached_audio_input_tokens * price.cached_audio_input
        + usage.text_output_tokens * price.output
        + usage.audio_output_tokens * price.audio_output
    )
    return math.ceil(cost)
