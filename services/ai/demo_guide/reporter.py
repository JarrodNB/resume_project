"""Deliver one demo guide connection's heartbeats, tour stops and finish to Rails, in order.

Knows nothing about LiveKit. One task sends everything queued, oldest first, so the final heartbeat
always goes before the finish. Heartbeats carry counted seconds and priced usage since the totals
Rails last acknowledged, priced with the live interview usage code (live_interviews/usage.py: same
realtime and transcription models, same entry shape). A heartbeat whose answer was lost stays
pending and is resent unchanged (same sequence, so Rails replays it) before the next one; a refused
one gives its seconds to the next. A Rails server error is retried twice after a short wait. A tour
stop that keeps failing is dropped (it is progress information only). When Rails says the connection
is over (GuideConnectionEnded), nothing more is sent and `on_ended()` is called once. Only counts,
stop names and reasons are sent, and nothing anyone said is ever logged.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass

from demo_guide.client import (
    GuideConnectionEnded,
    GuideHeartbeatReply,
    RailsClientError,
    RailsTransportError,
)
from live_interviews.usage import LiveUsageTotals, heartbeat_usage

logger = logging.getLogger(__name__)

SERVER_ERROR_DELAYS = (0.5, 2.0)  # seconds before each retry of a call Rails answered with a 5xx
DELIVERY_WAIT_SECONDS = 20.0  # longest wait for queued deliveries when the tour ends
_LOST = object()  # sent without a trustworthy answer


@dataclass(frozen=True)
class SendHeartbeat:
    """Counted seconds since the last heartbeat (usage is added when it is sent)."""

    sequence: int
    billed_seconds_delta: int
    final: bool = False


@dataclass(frozen=True)
class RecordStop:
    stop: str


@dataclass(frozen=True)
class Finish:
    """End the connection. `final_sequence` is the sequence of the final heartbeat queued just before."""

    reason: str
    final_sequence: int | None = None


@dataclass(frozen=True)
class _PendingHeartbeat:
    sequence: int
    billed_seconds_delta: int
    usage: list
    totals: LiveUsageTotals


class GuideReporter:
    """Send one connection's heartbeats, stops and finish to Rails through one ordered queue.

    `usage_totals()` returns the session's running provider usage. `on_heartbeat(reply)` hears each
    non-final heartbeat answer; `on_ended()` hears that Rails ended the connection."""

    def __init__(self, rails, connection_id: str, *, usage_totals: Callable[[], LiveUsageTotals],
                 on_heartbeat: Callable[[GuideHeartbeatReply], None], on_ended: Callable[[], None],
                 server_error_delays: tuple[float, ...] = SERVER_ERROR_DELAYS,
                 delivery_wait_seconds: float = DELIVERY_WAIT_SECONDS):
        self._rails, self._connection_id = rails, connection_id
        self._usage_totals, self._on_heartbeat, self._on_ended = usage_totals, on_heartbeat, on_ended
        self._server_error_delays, self._delivery_wait_seconds = server_error_delays, delivery_wait_seconds
        self.ended = False  # Rails said the connection is over
        self.finished = False  # Rails accepted the finish
        self._acknowledged = LiveUsageTotals()
        self._unsent_seconds = 0
        self._pending: _PendingHeartbeat | None = None
        self._queue: asyncio.Queue = asyncio.Queue()
        self._task: asyncio.Task | None = None

    def deliver(self, action: SendHeartbeat | RecordStop | Finish) -> None:
        """Queue an action behind the ones before it; never waits."""
        self._queue.put_nowait(action)
        if self._task is None:
            self._task = asyncio.create_task(self._deliver_forever())

    async def delivered(self, wait_seconds: float | None = None) -> None:
        """Wait (bounded; `wait_seconds` shortens it) until everything queued so far is delivered or given up."""
        limit = self._delivery_wait_seconds if wait_seconds is None else min(wait_seconds, self._delivery_wait_seconds)
        try:
            await asyncio.wait_for(self._queue.join(), limit)
        except TimeoutError:
            logger.warning("Demo guide deliveries were still on their way to Rails when the wait ended")

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()

    async def _deliver_forever(self) -> None:
        while True:
            action = await self._queue.get()
            try:
                if not self.ended:
                    await self._deliver_one(action)
            except Exception as error:  # noqa: BLE001 - one failed delivery must not stop the rest
                logger.warning("Demo guide delivery failed: %s", type(error).__name__)
            finally:
                self._queue.task_done()

    async def _deliver_one(self, action) -> None:
        if isinstance(action, SendHeartbeat):
            reply = await self._heartbeat(action)
            if reply is not None and not action.final and not self.ended:
                self._on_heartbeat(reply)
        elif isinstance(action, RecordStop):
            for _ in range(2):  # one resend after a lost answer, then dropped
                if await self._call(self._rails.tour_stop, stop=action.stop) is not _LOST:
                    return
            logger.warning("Demo guide tour stop %s was not recorded", action.stop)
        else:
            result = await self._call(self._rails.finish, reason=action.reason, final_sequence=action.final_sequence)
            self.finished = isinstance(result, dict)

    async def _heartbeat(self, action: SendHeartbeat) -> GuideHeartbeatReply | None:
        if self._pending is not None and await self._post_heartbeat(self._pending) is _LOST:
            self._unsent_seconds += action.billed_seconds_delta
            return None
        if self.ended:
            return None
        totals = self._usage_totals()
        self._pending = _PendingHeartbeat(action.sequence, action.billed_seconds_delta + self._unsent_seconds,
                                          heartbeat_usage(totals, self._acknowledged), totals)
        self._unsent_seconds = 0
        reply = await self._post_heartbeat(self._pending)
        return reply if isinstance(reply, GuideHeartbeatReply) else None

    async def _post_heartbeat(self, heartbeat: _PendingHeartbeat):
        """Send one heartbeat: Rails' reply once applied, `_LOST` (kept pending, resent unchanged) or
        None when refused (its seconds wait for the next heartbeat; its usage is counted again)."""
        reply = await self._call(self._rails.heartbeat, sequence=heartbeat.sequence,
                                 billed_seconds_delta=heartbeat.billed_seconds_delta, usage=heartbeat.usage)
        if reply is _LOST:
            return _LOST
        self._pending = None
        if reply is None:
            self._unsent_seconds += heartbeat.billed_seconds_delta
            return None
        self._acknowledged = heartbeat.totals
        return reply

    async def _call(self, call, **values):
        """Rails' answer, None for a refusal (or a server error that kept failing), `_LOST` when no
        trustworthy answer came (a lost connection, or Rails' 503 "rolled back" after the retries)."""
        for delay in (*self._server_error_delays, None):
            try:
                return await call(self._connection_id, **values)
            except GuideConnectionEnded:
                logger.info("Demo guide connection ended by Rails during %s; leaving", call.__name__)
                if not self.ended:
                    self.ended = True
                    self._on_ended()
                return None
            except RailsClientError as error:
                if error.status_code < 500:
                    logger.warning("Demo guide %s was refused: %s", call.__name__, error.code or error.status_code)
                    return None
                if delay is None:
                    logger.error("Demo guide %s failed in Rails (%s)", call.__name__, error.status_code)
                    return _LOST if error.status_code == 503 else None
            except RailsTransportError as error:
                logger.warning("Demo guide %s got no answer: %s", call.__name__, type(error).__name__)
                return _LOST
            await asyncio.sleep(delay)
        return _LOST  # not reached


async def finish_failed_start(rails, connection_id: str) -> None:
    """Tell Rails a claimed connection could not start. If even this fails, Rails' quiet-connection
    job ends it."""
    reporter = GuideReporter(rails, connection_id, usage_totals=LiveUsageTotals,
                             on_heartbeat=lambda _reply: None, on_ended=lambda: None)
    reporter.deliver(Finish("failed"))
    await reporter.delivered()
    reporter.stop()
    if not reporter.finished and not reporter.ended:
        logger.warning("Demo guide failed start was not recorded")


# The reasons the guide finishes with (the `finish` body's `reason`).
FINISH_REASONS = ("completed", "ended_by_visitor", "visitor_left", "idle", "time_limit", "allowance", "failed")
