"""Check production cost telemetry without provider or pricing download requests."""

import asyncio
import json
from copy import copy
from unittest.mock import AsyncMock, Mock

import httpx
import logfire
import pytest
from genai_prices import data_snapshot
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.usage import RequestUsage, RunUsage

from interviews.audio_providers import AudioProviders, ProviderError
from interviews.provider_calls import ProviderCalls
from llm.model_prices import estimate_cost_microdollars
from telemetry import trace_prices, tracing
from tests import test_interview_audio_providers as audio_tests
from tests import test_interview_live_transcription as relay_tests
from tests.test_eval_report_costs import ProviderModel, _model

CACHED_USAGE = RequestUsage(input_tokens=10_000, cache_read_tokens=4_000, cache_write_tokens=2_000,
                            output_tokens=500)


def _cached_model(name):
    """An offline OpenAI-identified model reporting uncached, cached-read and cache-write input."""
    # A copy per response: Pydantic AI stores the computed cost on the response's usage.
    return ProviderModel(lambda messages, info: ModelResponse(parts=[TextPart("synthetic")],
                                                              usage=copy(CACHED_USAGE)), model_name=name)


def _traced_model_cost(monkeypatch, name):
    """Runs one model call through production tracing and returns its span's cost."""
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    spans = InMemorySpanExporter()
    tracing.configure_tracing([SimpleSpanProcessor(spans)])
    Agent(_cached_model(name)).run_sync("synthetic")
    logfire.force_flush()
    model = next(s for s in spans.get_finished_spans() if "gen_ai.usage.input_tokens" in s.attributes)
    return model.attributes.get("operation.cost")


def _billed_dollars(model):
    """What Rails bills for CACHED_USAGE, in US dollars."""
    usage = RunUsage(input_tokens=CACHED_USAGE.input_tokens, cache_read_tokens=CACHED_USAGE.cache_read_tokens,
                     cache_write_tokens=CACHED_USAGE.cache_write_tokens, output_tokens=CACHED_USAGE.output_tokens)
    return estimate_cost_microdollars(model, usage) / 1_000_000


def test_production_tracing_records_model_and_parent_costs(monkeypatch):
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    update = Mock()
    monkeypatch.setattr(tracing, "ReviewedPriceUpdater", update)
    spans = InMemorySpanExporter()
    tracing.configure_tracing([SimpleSpanProcessor(spans)])
    with logfire.span("cost test"):
        Agent(_model("gpt-5-mini")).run_sync("synthetic")
    logfire.force_flush()
    finished = spans.get_finished_spans()
    model = next(s for s in finished if "gen_ai.usage.input_tokens" in s.attributes)
    assert model.attributes["operation.cost"] == pytest.approx(0.000056)
    parent = next(s for s in finished if s.name == "cost test")
    assert parent.attributes["operation.cost"] == pytest.approx(model.attributes["operation.cost"])
    metrics = json.loads(parent.attributes["logfire.metrics"])
    assert metrics["operation.cost"]["total"] == pytest.approx(0.000056)
    update.assert_not_called()


def test_native_price_updates_start_once_with_remote_tracing(monkeypatch):
    monkeypatch.setenv("LOGFIRE_TOKEN", "test-token")
    monkeypatch.setattr(tracing, "_price_updater", None)
    update = Mock()
    register = Mock()
    monkeypatch.setattr(tracing, "ReviewedPriceUpdater", update)
    monkeypatch.setattr(tracing.atexit, "register", register)
    monkeypatch.setattr(tracing.logfire, "configure", Mock())
    tracing.configure_tracing()
    tracing.configure_tracing()
    update.assert_called_once_with()
    update.return_value.start.assert_called_once_with()
    register.assert_called_once_with(update.return_value.stop)


def test_terra_trace_cost_matches_billing_without_downloaded_prices(monkeypatch):
    """The bundled catalogue lacks Terra; traces still price reads, 30-minute writes and output."""
    monkeypatch.setattr(data_snapshot, "_custom_snapshot", None)
    with pytest.raises(LookupError):
        data_snapshot.get_snapshot().find_provider_model("gpt-6.1-terra", None, "openai", None)
    cost = _traced_model_cost(monkeypatch, "gpt-6.1-terra")
    # 4,000 uncached x $1 + 4,000 reads x $0.05 + 2,000 writes x $1.25 + 500 output x $5 per 1M.
    assert cost == pytest.approx(0.0092)
    assert cost == pytest.approx(_billed_dollars("openai:gpt-6.1-terra"))


def test_catalogue_priced_models_keep_their_trace_cost(monkeypatch):
    """Luna is already in the catalogue, so its entry is used and nothing is added twice."""
    monkeypatch.setattr(data_snapshot, "_custom_snapshot", None)
    bundled = data_snapshot.get_snapshot()
    expected = float(bundled.calc(CACHED_USAGE, "gpt-6-luna", "openai", None, None).total_price)
    cost = _traced_model_cost(monkeypatch, "gpt-6-luna")
    assert cost == pytest.approx(expected) == pytest.approx(_billed_dollars("openai:gpt-6-luna"))
    openai = next(p for p in data_snapshot.get_snapshot().providers if p.id == "openai")
    assert [m.id for m in openai.models].count("gpt-6-luna") == 1
    assert trace_prices.with_reviewed_prices(data_snapshot.get_snapshot()) is data_snapshot.get_snapshot()


def test_downloaded_prices_keep_their_entries_and_gain_missing_ones(monkeypatch):
    """Each hourly download is filled the same way; a model it already has is left alone."""
    bundled = data_snapshot._bundled_snapshot()
    downloaded = data_snapshot.DataSnapshot(bundled.providers, from_auto_update=True)
    monkeypatch.setattr(trace_prices.UpdatePrices, "fetch", lambda self: downloaded)
    filled = trace_prices.ReviewedPriceUpdater().fetch()
    assert filled.from_auto_update is True
    _, terra = filled.find_provider_model("gpt-6.1-terra-2026-11-01", None, "openai", None)
    assert terra.price_comments.startswith("Careerdrafter")
    _, luna = filled.find_provider_model("gpt-6-luna", None, "openai", None)
    assert luna is bundled.find_provider_model("gpt-6-luna", None, "openai", None)[1]
    assert trace_prices.with_reviewed_prices(filled) is filled


def _traced_under_root(monkeypatch, root_name, work):
    """Runs `work` inside a root span through production tracing; returns the finished spans."""
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    monkeypatch.setattr(tracing, "ReviewedPriceUpdater", Mock())
    spans = InMemorySpanExporter()
    tracing.configure_tracing([SimpleSpanProcessor(spans)])
    with logfire.span(root_name):
        work()
    logfire.force_flush()
    return {span.name: span for span in spans.get_finished_spans()}


def _assert_trace_cost(spans, child_name, root_name, dollars, microdollars):
    """The priced span and the trace root both show the cost, in the attribute and the metric."""
    child, root = spans[child_name], spans[root_name]
    assert child.attributes["provider_cost_microdollars"] == microdollars
    assert child.attributes["operation.cost"] == pytest.approx(dollars)
    assert root.attributes["operation.cost"] == pytest.approx(dollars)
    assert json.loads(root.attributes["logfire.metrics"])["operation.cost"]["total"] == pytest.approx(dollars)


def test_streamed_transcription_cost_reaches_the_socket_trace(monkeypatch):
    spans = _traced_under_root(monkeypatch, "WS /interview-transcription/stream", lambda: relay_tests.run_relay(
        [relay_tests.AUTH, {"bytes": relay_tests.AUDIO}, relay_tests.COMMIT]))
    # 0.1 seconds at US$0.0045 a minute, rounded up to 8 microdollars as Rails records it.
    _assert_trace_cost(spans, "interview.transcription.stream", "WS /interview-transcription/stream",
                       0.000008, 8)


def _audio_call(call, response):
    """Runs one audio provider call against an offline provider response."""
    async def run():
        async with AudioProviders(AsyncMock(), api_key="synthetic",
                                  transport=httpx.MockTransport(lambda _: response)) as provider:
            await call(provider)
    return lambda: asyncio.run(run())


def test_speech_cost_reaches_the_operation_trace(monkeypatch):
    speak = _audio_call(lambda provider: provider.speak(audio_tests.claim(), "Saved reply"),
                        httpx.Response(200, content=audio_tests.speech_stream(audio_tests.audio())))
    spans = _traced_under_root(monkeypatch, "interview.operation", speak)
    # 14 text tokens x $0.60 + 101 audio tokens x $12 per million, rounded up as Rails bills it.
    _assert_trace_cost(spans, "interview.provider_call", "interview.operation", 0.001221, 1221)
    assert spans["interview.provider_call"].attributes["model"] == "gpt-4o-mini-tts"


def test_recorded_answer_transcription_cost_reaches_the_operation_trace(monkeypatch):
    transcribe = _audio_call(lambda provider: provider.transcribe(audio_tests.claim(), audio_tests.audio()),
                             httpx.Response(200, json={"text": "My answer", "languages": [{"code": "en"}],
                                                       "usage": {"type": "duration", "seconds": 1}}))
    spans = _traced_under_root(monkeypatch, "interview.operation", transcribe)
    _assert_trace_cost(spans, "interview.provider_call", "interview.operation", 0.000075, 75)
    assert spans["interview.provider_call"].attributes["stage"] == "transcription"


def test_unknown_audio_usage_adds_no_trace_cost(monkeypatch):
    transcribe = _audio_call(lambda provider: provider.transcribe(audio_tests.claim(), audio_tests.audio()),
                             httpx.Response(200, content=b"{}"))
    def failing_transcription():
        with pytest.raises(ProviderError):
            transcribe()

    spans = _traced_under_root(monkeypatch, "interview.operation", failing_transcription)
    assert "operation.cost" not in spans["interview.provider_call"].attributes
    assert spans["interview.operation"].attributes["operation.cost"] == 0.0


def test_model_calls_leave_their_cost_to_the_model_span(monkeypatch):
    """Pydantic AI already prices model requests, so the accounting adds no second cost span."""
    async def dispatch():
        return "response", [{"input_tokens": 10, "output_tokens": 5, "cost_microdollars": 40}]

    calls = ProviderCalls(AsyncMock(), model_spans_record_cost=True)
    spans = _traced_under_root(monkeypatch, "interview.operation", lambda: asyncio.run(
        calls.run(audio_tests.claim(), "interviewer", "openai", "gpt-6-luna", dispatch)))
    assert set(spans) == {"interview.operation"}
    assert spans["interview.operation"].attributes["operation.cost"] == 0.0
