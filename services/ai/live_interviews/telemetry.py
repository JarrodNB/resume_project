"""Trace live interviews and the demo guide in Logfire, with everything that was said.

The ai-live and demo guide workers use the shared Logfire setup (telemetry.tracing) and send
LiveKit Agents' own OpenTelemetry spans to the same tracer provider, so a session's agent, model,
tool and RPC spans join its root span (`live_interview.session` or `demo_guide.session`) as one
trace. LiveKit's PII switch is on (`allow_pii=True`), so its spans keep transcripts, instructions,
the model's replies, tool arguments and output, and RPC payloads: a trace shows the whole
conversation. The shared processors in telemetry.tracing still run (contact details are masked).
"""

from opentelemetry import trace

from telemetry.tracing import configure_tracing

_configured = False


def configure_live_tracing(additional_span_processors=()) -> None:
    """Set up Logfire for this worker process once and route LiveKit's spans to it, content included."""
    global _configured
    if _configured:
        return
    configure_tracing(list(additional_span_processors))
    from livekit.agents.telemetry import set_tracer_provider

    set_tracer_provider(trace.get_tracer_provider(), allow_pii=True)
    _configured = True
