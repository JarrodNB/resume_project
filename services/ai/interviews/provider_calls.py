"""Register every interview dispatch with Rails before potentially spending money.

A new identity means one actual request, including a validation retry or safety
classifier request. Provider libraries must disable their own retries. Unknown
usage stays reserved after timeout, cancellation, invalid output or a lost receipt.

Calls that no Pydantic AI model span prices (interview speech and recorded-answer
transcription) also get an `interview.provider_call` span carrying their known cost,
so the Logfire trace totals what Rails is billed.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import logfire

from telemetry.provider_costs import record_provider_cost


class ProviderCalls:
    """A feature-scoped accounting boundary shared by audio and future agent stages."""

    def __init__(self, rails, *, model_spans_record_cost: bool = False):
        """`model_spans_record_cost` is for Pydantic AI model calls, whose own spans carry
        the cost; anything else gets a span here so its cost is not missing from the trace."""
        self._rails = rails
        self._model_spans_record_cost = model_spans_record_cost

    @asynccontextmanager
    async def _accounted(self, claim, stage: str, provider: str, model: str):
        """Register one request, bound it by the execution deadline and always send its receipt.

        The caller stores priced usage entries in the yielded dict; none means unknown usage.
        """
        identity = str(uuid4())
        if self._model_spans_record_cost:
            async with self._registered(claim, identity, stage, provider, model) as receipt:
                yield receipt
            return
        with logfire.span("interview.provider_call", stage=stage, provider=provider, model=model,
                          observation_id=identity) as span:
            async with self._registered(claim, identity, stage, provider, model) as receipt:
                try:
                    yield receipt
                finally:
                    # Known cost only: unknown usage stays reserved and unpriced in Rails too.
                    cost = sum(entry["cost_microdollars"] for entry in receipt["entries"])
                    if receipt["entries"]:
                        record_provider_cost(span, cost, provider=provider, model=model)

    @asynccontextmanager
    async def _registered(self, claim, identity: str, stage: str, provider: str, model: str):
        """Admit one dispatch with Rails, bound it by the deadline and always send its receipt."""
        # A lost admission receipt cannot start a dispatch. The durable reservation
        # may remain unused, which is conservative and recoverable by reconciliation.
        await self._rails.start_provider(claim, identity, stage, provider, model)
        receipt = {"entries": []}
        try:
            remaining = (claim.execution_deadline - datetime.now(UTC)).total_seconds()
            if remaining <= 0:
                raise TimeoutError("Interview execution deadline exceeded")
            async with asyncio.timeout(remaining):
                yield receipt
        finally:
            # CancelledError also passes here. If this callback is interrupted or
            # fails, Rails' preregistered marker and full reservation remain intact.
            entries = receipt["entries"]
            await self._rails.usage(
                claim, entries, incomplete=not bool(entries), observation_id=identity
            )

    async def run(
        self,
        claim,
        stage: str,
        provider: str,
        model: str,
        dispatch: Callable[[], Awaitable[tuple[Any, list[dict[str, int]]]]],
    ):
        async with self._accounted(claim, stage, provider, model) as receipt:
            result, receipt["entries"] = await dispatch()
        return result

    @asynccontextmanager
    async def stream(self, claim, stage: str, provider: str, model: str, open_stream, finished):
        """Register, bound and receipt one streamed request exactly like `run`.

        `finished(response)` prices the final streamed response and returns usage entries.
        """
        async with self._accounted(claim, stage, provider, model) as receipt, open_stream() as response:
            try:
                yield response
            finally:
                # Validation or cancellation after the last chunk keeps a received bill.
                receipt["entries"] = finished(response.get())
