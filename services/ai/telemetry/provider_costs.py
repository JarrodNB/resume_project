"""Put the cost of a provider call we price ourselves onto its Logfire span.

Pydantic AI prices its own model-call spans. Interview audio calls (speech, recorded
and streamed transcription) and live interview sessions are priced by our code instead,
in microdollars for Rails. This writes the same cost in US dollars as `operation.cost`,
the attribute Logfire and our trace-root total use, and records it in Logfire's in-span
cost metric so every open ancestor span shows it too.

Call it only for costs no Pydantic AI span already carries, or the trace counts them twice.
Call it before the span ends; a `logfire.span` must also still be the current span.
"""

import logfire
from opentelemetry import trace

PROVIDER_COST_ATTRIBUTE = "provider_cost_microdollars"

_cost_metric = logfire.metric_histogram("operation.cost", unit="{USD}", description="Monetary cost")


def record_provider_cost(span, cost_microdollars: int, *, provider: str, model: str) -> None:
    """Record one priced provider call's cost on `span`, in microdollars and in dollars."""
    dollars = cost_microdollars / 1_000_000
    span.set_attributes({PROVIDER_COST_ATTRIBUTE: cost_microdollars, "operation.cost": dollars})
    # An OpenTelemetry span names its own context; a logfire.span is the current one.
    context = trace.set_span_in_context(span) if isinstance(span, trace.Span) else None
    _cost_metric.record(dollars, {"gen_ai.provider.name": provider, "gen_ai.request.model": model}, context)
