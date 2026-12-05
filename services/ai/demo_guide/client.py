"""Call Rails for the voice demo guide over the private internal HTTP boundary.

Four calls under /internal/demo_guide/connections/:id/ (claim, heartbeat, tour_stop, finish), on
the same fixed-origin, bearer-authenticated and size-bounded transport as the live interview
client (RailsCallbackTransport). Requests carry only the room name, counts, priced usage, a tour
stop name and a finish reason, never anything the visitor or the guide said. Every call is
idempotent on the Rails side (a heartbeat through its sequence), so the transport resends an
identical request once after a lost connection. A refusal with the code `connection_ended`, or a
404 (the connection is gone), raises GuideConnectionEnded so the agent can tell "this tour is over,
leave" from any other refusal.
"""

from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from execution.rails_client import RailsCallbackTransport
from execution.rails_client import (
    RailsClientError as RailsClientError,  # noqa: PLC0414 - one import point for callers
)
from execution.rails_client import (
    RailsTransportError as RailsTransportError,  # noqa: PLC0414 - one import point for callers
)


class GuideConnectionEnded(RailsClientError):
    """Rails refused a call because the guide connection is over (code `connection_ended`, or 404):
    the visitor pressed End, the quiet-connection job ended it, or the demo expired. The agent leaves."""


class GuideClaim(BaseModel):
    """Rails' answer to a claim: counted seconds left on this connection's clock, and the last heartbeat
    sequence Rails applied (an agent taking over a running connection continues after it)."""

    model_config = ConfigDict(frozen=True, extra="ignore")
    seconds_left: int = Field(ge=0)
    heartbeat_sequence: int = Field(default=0, ge=0)


class GuideHeartbeatReply(BaseModel):
    """Rails' answer to a heartbeat: carry on, or wrap up now (and, optionally, why)."""

    model_config = ConfigDict(frozen=True, extra="ignore")
    action: str = Field(pattern="^(continue|wrap_up)$")
    reason: str | None = None


class RailsDemoGuideClient(RailsCallbackTransport):
    """The demo guide's Rails callbacks. Same transport as the other internal clients, none of their calls."""

    def __init__(self, origin: str, secret: str, *, transport=None):
        super().__init__(origin, secret, transport=transport, max_body_bytes=16_000, namespace="demo_guide")

    async def _request(self, *args, retry_busy=False, **kwargs):
        try:
            return await super()._request(*args, retry_busy=retry_busy, **kwargs)
        except RailsClientError as error:
            if (error.status_code == 409 and error.code == "connection_ended") or error.status_code == 404:
                raise GuideConnectionEnded(error.status_code, error.code) from None
            raise

    @staticmethod
    def _path(connection_id, action):
        return "connections/" + quote(str(connection_id), safe="") + "/" + action

    async def claim(self, connection_id: str, *, room_name: str) -> GuideClaim:
        """Take the dispatched connection for this room; refusals raise RailsClientError."""
        result = await self._request("POST", self._path(connection_id, "claim"), {"room_name": room_name},
                                     retry_busy=True)
        try:
            return GuideClaim.model_validate(result)
        except ValidationError:
            raise RailsTransportError("Invalid demo guide claim receipt") from None

    async def heartbeat(self, connection_id: str, *, sequence: int, billed_seconds_delta: int,
                        usage: list[dict]) -> GuideHeartbeatReply:
        """Report counted seconds and priced usage since the last heartbeat; a repeated sequence replays."""
        result = await self._request("POST", self._path(connection_id, "heartbeat"),
                                     {"sequence": sequence, "billed_seconds_delta": billed_seconds_delta,
                                      "usage": usage})
        try:
            return GuideHeartbeatReply.model_validate(result)
        except ValidationError:
            raise RailsTransportError("Invalid demo guide heartbeat receipt") from None

    async def tour_stop(self, connection_id: str, *, stop: str) -> dict:
        """Record that the tour reached `stop`."""
        return await self._request("POST", self._path(connection_id, "tour_stop"), {"stop": stop})

    async def finish(self, connection_id: str, *, reason: str, final_sequence: int | None = None) -> dict:
        """End the connection. `final_sequence` names the final heartbeat sent just before, so Rails
        can tell whether the bill is complete (it is only when that heartbeat was the last one applied)."""
        body = {"reason": reason} if final_sequence is None else {"reason": reason, "final_sequence": final_sequence}
        return await self._request("POST", self._path(connection_id, "finish"), body)
