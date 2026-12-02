"""Exercise one live answer using injected browser, owner and provider transports."""
import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from interviews import live_transcription
from interviews.live_transcription import duration_usage, install_streaming, relay_transcription

AUDIO = b"\0\0" * 2400
AUTH = {"text": '{"type":"authorize","token":"opaque"}'}
COMMIT = {"text": '{"type":"commit"}'}


@pytest.fixture
def session_trace(monkeypatch):
    class Trace:
        def __init__(self):
            self.attributes = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def set_attribute(self, name, value):
            self.attributes[name] = value

        def set_attributes(self, attributes):
            self.attributes.update(attributes)

    trace = Trace()
    monkeypatch.setattr(live_transcription.logfire, "span", lambda *args, **kwargs: trace)
    return trace.attributes


class Browser:
    def __init__(self, frames):
        self.frames = list(frames)
        self.events = []
        self.closed = False

    async def receive(self):
        if not self.frames:
            await asyncio.Future()
        return self.frames.pop(0)

    async def send_json(self, value):
        self.events.append(value)

    async def close(self):
        self.closed = True


class Owner:
    def __init__(self, *, deny=False):
        self.calls = []
        self.deny = deny

    async def request(self, action, payload):
        if action == "finish":
            assert not any(event["type"] == "final" for event in self.browser.events)
        self.calls.append((action, payload))
        if self.deny:
            raise ValueError("denied")
        return {"capture_id": "owned", "expires_at": "2099-01-01T00:00:00Z"}


class Provider:
    def __init__(self, *, completion=None, hold=False, deltas=True):
        self.events = asyncio.Queue()
        self.events.put_nowait({"type": "session.updated", "session": {"type": "transcription"}})
        self.sent = []
        self.closed = False
        self.hold = hold
        self.deltas = deltas
        self.completion = completion or {
            "type": "conversation.item.input_audio_transcription.completed", "item_id": "answer",
            "transcript": "My answer", "usage": {"type": "duration", "seconds": 0.1},
        }

    async def send(self, data):
        message = json.loads(data)
        self.sent.append(message)
        if message["type"] == "input_audio_buffer.append" and self.deltas:
            self.events.put_nowait({"type": "conversation.item.input_audio_transcription.delta", "item_id": "answer", "delta": "My"})
        elif message["type"] == "input_audio_buffer.commit" and not self.hold:
            self.events.put_nowait({"type": "input_audio_buffer.committed", "item_id": "answer"})
            self.events.put_nowait(self.completion)

    async def recv(self):
        return json.dumps(await self.events.get())

    async def close(self):
        self.closed = True


def run_relay(frames, *, completion=None, deny=False, hold=False, deltas=True):
    browser, owner = Browser(frames), Owner(deny=deny)
    owner.browser = browser
    provider = None

    async def connect():
        nonlocal provider
        provider = Provider(completion=completion, hold=hold, deltas=deltas)
        return provider

    async def run():
        await asyncio.wait_for(relay_transcription(browser, owner, connect), timeout=0.5)

    asyncio.run(run())
    return browser, owner, provider


def test_live_answer_commits_once_and_saves_before_final():
    browser, owner, provider = run_relay([AUTH, {"bytes": AUDIO}, COMMIT])
    assert browser.events[-1] == {"type": "final", "text": "My answer", "captureId": "owned"}
    # US$0.0045 a minute: 0.1 seconds x 75 microdollars = 7.5, rounded up
    assert owner.calls[-1] == ("finish", {"capture_id": "owned", "transcript": "My answer", "usage": {"audio_milliseconds": 100, "cost_microdollars": 8}})
    assert sum(message["type"] == "input_audio_buffer.commit" for message in provider.sent) == 1
    assert provider.closed and browser.closed


def test_session_uses_the_batch_model_in_english_and_tells_rails_which_model_it_uses():
    _, owner, provider = run_relay([AUTH, {"bytes": AUDIO}, COMMIT])
    transcription = provider.sent[0]["session"]["audio"]["input"]["transcription"]
    assert transcription == {"model": "gpt-transcribe", "language": "en"}
    # Rails records the usage under this model (services/api TranscriptionCaptureService::MODELS).
    assert owner.calls[0] == ("redeem", {"token": "opaque", "model": "gpt-transcribe"})
    assert live_transcription.MICRODOLLARS_PER_MINUTE == 4_500


def test_finished_text_without_any_partial_text_still_saves_the_answer():
    """The batch model may send only the completed transcript, after the commit."""
    browser, owner, _ = run_relay([AUTH, {"bytes": AUDIO}, COMMIT], deltas=False)
    assert [event["type"] for event in browser.events] == ["ready", "final"]
    assert browser.events[-1] == {"type": "final", "text": "My answer", "captureId": "owned"}
    assert [action for action, _ in owner.calls] == ["redeem", "finish"]


def test_session_telemetry_records_safe_outcome_and_usage(session_trace):
    run_relay([AUTH, {"bytes": AUDIO}, COMMIT])
    assert session_trace["outcome"] == "completed"
    assert session_trace["provider_ready"] and session_trace["audio_committed"]
    assert session_trace["transcript_persisted"]
    assert session_trace["audio_milliseconds"] == 100
    assert session_trace["provider_audio_milliseconds"] == 100
    assert session_trace["provider_cost_microdollars"] == 8
    assert session_trace["operation.cost"] == 0.000008
    assert session_trace["provider_ready_seconds"] >= 0
    assert session_trace["commit_to_transcript_seconds"] >= 0
    assert "My answer" not in str(session_trace)
    assert "opaque" not in str(session_trace)


def test_session_telemetry_captures_failure_and_unknown_usage(session_trace):
    run_relay([AUTH, {"bytes": AUDIO}, COMMIT, {"type": "websocket.disconnect"}], hold=True)
    assert session_trace["outcome"] == "browser_disconnected"
    assert session_trace["audio_committed"]
    assert not session_trace["transcript_persisted"]
    assert session_trace["failure_callback"] == "completed"
    assert "provider_cost_microdollars" not in session_trace
    assert "operation.cost" not in session_trace


def test_session_telemetry_captures_redemption_failure(session_trace):
    run_relay([AUTH], deny=True)
    assert session_trace["outcome"] == "internal_error"
    assert session_trace["phase"] == "authorization"
    assert not session_trace["provider_ready"]
    assert "denied" not in str(session_trace)


def test_disconnect_after_commit_cancels_without_accepting_late_text():
    browser, owner, provider = run_relay([AUTH, {"bytes": AUDIO}, COMMIT, {"type": "websocket.disconnect"}], hold=True)
    assert [action for action, _ in owner.calls] == ["redeem", "fail"]
    assert provider.closed and browser.closed


@pytest.mark.parametrize("frames", [
    [AUTH, {"bytes": b"x"}],
    [AUTH, {"bytes": b"x" * 32770}],
    [AUTH, COMMIT],
    [AUTH, {"bytes": AUDIO}, COMMIT, COMMIT],
    [AUTH, {"bytes": AUDIO}, COMMIT, {"bytes": AUDIO}],
    [AUTH, {"text": '{"type":"cancel"}'}],
])
def test_invalid_or_cancelled_capture_keeps_unknown_cost_and_never_finishes(frames):
    browser, owner, provider = run_relay(frames, hold=True)
    assert [action for action, _ in owner.calls] == ["redeem", "fail"]
    assert owner.calls[-1][1]["usage"] is None
    assert browser.events[-1]["type"] == "error"
    assert provider.closed


def test_owner_denial_never_opens_provider_connection():
    browser, owner, provider = run_relay([AUTH], deny=True)
    assert provider is None
    assert len(owner.calls) == 1
    assert browser.events[-1]["type"] == "error"


def test_wrong_committed_item_rejects_text_but_preserves_actual_receipt():
    browser, owner, _ = run_relay([AUTH, {"bytes": AUDIO}, COMMIT], completion={
        "type": "conversation.item.input_audio_transcription.completed", "item_id": "another",
        "transcript": "Other answer", "usage": {"type": "duration", "seconds": 1},
    })
    assert [action for action, _ in owner.calls] == ["redeem", "fail"]
    assert owner.calls[-1][1]["usage"]["cost_microdollars"] == 75
    assert browser.events[-1]["type"] == "error"


@pytest.mark.parametrize("usage", [None, {"type": "tokens"}, {"type": "duration", "seconds": True}, {"type": "duration", "seconds": float("nan")}, {"type": "duration", "seconds": 121}])
def test_missing_or_invalid_duration_is_unknown(usage):
    assert duration_usage(usage) is None


def test_socket_route_rejects_foreign_origin_before_auth_or_provider_work():
    app = FastAPI()
    app.state.capture_owner = Owner()
    install_streaming(app, allowed_origins={"http://allowed"}, api_key="not-sent")
    with (TestClient(app) as client, pytest.raises(WebSocketDisconnect) as error,
          client.websocket_connect("/interview-transcription/stream", headers={"origin": "http://foreign"})):
        pass
    assert error.value.code == 1008
    assert app.state.capture_owner.calls == []
