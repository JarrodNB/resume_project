"""Turn LiveKit's running live-session usage into priced heartbeat deltas (no LiveKit session)."""

from livekit.agents.metrics import LLMModelUsage, STTModelUsage
from pydantic_ai.usage import RunUsage

from live_interviews.usage import LiveUsageTotals, heartbeat_usage

REALTIME = "gpt-realtime-2.1-mini"
TRANSCRIBE = "gpt-transcribe"


def totals(*model_usage):
    return LiveUsageTotals.from_model_usage(list(model_usage), realtime_model=REALTIME, transcription_model=TRANSCRIBE)


def realtime(**counts):
    return LLMModelUsage(provider="api.openai.com", model=REALTIME, **counts)


def test_realtime_audio_and_text_tokens_are_priced_by_kind_with_cached_reads_split_out():
    usage = totals(realtime(input_tokens=3_000, input_cached_tokens=1_000, input_text_tokens=1_000, input_cached_text_tokens=600,
                            input_audio_tokens=2_000, input_cached_audio_tokens=400, output_tokens=700, output_text_tokens=200,
                            output_audio_tokens=500))
    assert heartbeat_usage(usage, LiveUsageTotals()) == [{
        "model": REALTIME, "input_tokens": 3_000, "cached_input_tokens": 1_000, "output_tokens": 700,
        # 400 text x $0.60 + 600 cached text x $0.06 + 1,600 audio x $10 + 400 cached audio x $0.30
        # + 200 text out x $2.40 + 500 audio out x $20, per million tokens
        "cost_microdollars": 26_876,
    }]


def test_deltas_report_only_what_is_new_since_the_last_acknowledged_totals():
    first = totals(realtime(input_tokens=1_000, input_audio_tokens=1_000, output_tokens=100, output_audio_tokens=100))
    second = totals(realtime(input_tokens=1_500, input_audio_tokens=1_500, output_tokens=100, output_audio_tokens=100),
                    STTModelUsage(provider="api.openai.com", model=TRANSCRIBE, audio_duration=12.5))
    assert heartbeat_usage(second, first) == [
        {"model": REALTIME, "input_tokens": 500, "cached_input_tokens": 0, "output_tokens": 0, "cost_microdollars": 5_000},
        # $0.0045 a minute of audio: 12.5 seconds x 75 microdollars = 937.5, rounded up
        {"model": TRANSCRIBE, "audio_milliseconds": 12_500, "cost_microdollars": 938},
    ]
    assert heartbeat_usage(second, second) == []


def test_usage_without_a_known_price_keeps_its_tokens_but_no_cost():
    image = totals(realtime(input_tokens=50, input_image_tokens=50))
    assert heartbeat_usage(image, LiveUsageTotals()) == [
        {"model": REALTIME, "input_tokens": 50, "cached_input_tokens": 0, "output_tokens": 0}]
    other_model = totals(LLMModelUsage(provider="api.openai.com", model="gpt-realtime-9", input_tokens=10))
    assert heartbeat_usage(other_model, LiveUsageTotals()) == [
        {"model": REALTIME, "input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 0}]
    token_transcription = totals(STTModelUsage(provider="api.openai.com", model=TRANSCRIBE, input_tokens=30, output_tokens=5))
    assert heartbeat_usage(token_transcription, LiveUsageTotals()) == [{"model": TRANSCRIBE, "input_tokens": 30, "output_tokens": 5}]


def test_totals_add_up_and_a_cost_is_reported_for_the_trace():
    usage = totals(realtime(input_tokens=1_000, input_audio_tokens=1_000))
    assert usage.cost_microdollars() == 10_000
    assert LiveUsageTotals().cost_microdollars() == 0


def test_the_turn_deciders_runs_are_a_third_priced_entry():
    from pydantic_ai.usage import RunUsage

    from live_interviews.usage import LiveDeciderUsage

    decider = LiveDeciderUsage("gpt-6-luna")
    decider.add(RunUsage(input_tokens=2_000, cache_read_tokens=1_000, output_tokens=60))
    usage = LiveUsageTotals.from_model_usage([], realtime_model=REALTIME, transcription_model=TRANSCRIBE, decider=decider)
    # 1,000 uncached x $0.10 + 1,000 cached x $0.01 + 60 out x $0.50, per million tokens
    assert heartbeat_usage(usage, LiveUsageTotals()) == [
        {"model": "gpt-6-luna", "input_tokens": 2_000, "cached_input_tokens": 1_000, "output_tokens": 60,
         "cost_microdollars": 140}]
    assert usage.cost_microdollars() == 0  # the decider's own spans already carry its cost in the trace
    later = LiveUsageTotals.from_model_usage([], realtime_model=REALTIME, transcription_model=TRANSCRIBE,
                                             decider=decider)
    assert heartbeat_usage(later, usage) == []


def test_a_failed_decider_run_is_priced_as_a_costly_run_never_free_or_unknown():
    """An unknown decider cost made Rails count the whole session at its per-second rate, so one
    timed-out decision (a fraction of a cent) used most of the day's live limit."""
    from live_interviews.usage import LiveDeciderUsage

    decider = LiveDeciderUsage("gpt-6-luna")
    decider.add_failed()  # 8,000 input tokens at US$0.10/M and 400 output at US$0.50/M
    usage = LiveUsageTotals.from_model_usage([], realtime_model=REALTIME, transcription_model=TRANSCRIBE, decider=decider)
    assert heartbeat_usage(usage, LiveUsageTotals()) == [
        {"model": "gpt-6-luna", "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0,
         "cost_microdollars": 1_000}]
    decider.add(RunUsage(input_tokens=20_000, output_tokens=400))  # a pricier run than the floor
    decider.add_failed()
    assert decider.cost_microdollars == 1_000 + 2_200 + 2_200
    assert decider.unpriced_runs == 0
