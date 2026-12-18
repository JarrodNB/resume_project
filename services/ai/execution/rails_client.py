"""Send fixed-origin Rails execution callbacks with bounded requests and retries.

Chat and interview adapters own their claim and acceptance contracts. This module
owns credentials, byte limits, deadlines (RailsCallbackTransport) and the shared
lease/accounting callbacks for claimed operations (RailsExecutionClient).
"""
import asyncio
import json
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

_ERROR_CODE = re.compile(r"[a-z_]{1,64}")


class RailsClientError(RuntimeError):
    """Rails rejected a request; response bodies may contain private data.

    Only the body's machine-readable `code` (a short snake_case word, or None) is kept."""

    def __init__(self, status_code: int, code: str | None = None):
        self.status_code, self.code = status_code, code
        super().__init__(f"Rails interview request failed ({status_code})")


def _refusal_code(body: bytes) -> str | None:
    try:
        code = json.loads(body).get("code")
    except (ValueError, UnicodeError, AttributeError):
        return None
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else None


class RailsTransportError(RuntimeError):
    """No trustworthy receipt arrived; reconcile status before further work."""


class RailsCallbackTransport:
    """Send bounded, bearer-authenticated callbacks to one fixed Rails origin.

    Holds only the transport (origin, secret, size limits, deadline, retries), so a client
    that is not for claimed operations, such as the live interview agent's, exposes only its own calls."""

    def __init__(self, origin: str, secret: str, *, transport=None, max_body_bytes=512_000,
                 namespace="interviews"):
        if namespace not in {"interviews", "chat", "demo_guide"}:
            raise ValueError("Unknown execution namespace")
        self._namespace = namespace
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Rails origin must be an HTTP origin")
        if not secret or any(c in secret for c in "\r\n"):
            raise ValueError("Service secret is required")
        if not 1024 <= max_body_bytes <= 1_048_576:
            raise ValueError("Invalid response size limit")
        self._origin = origin.rstrip("/")
        self._limit = max_body_bytes
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(10, connect=3),
            follow_redirects=False,
            trust_env=False,
            headers={"Authorization": f"Bearer {secret}", "Accept": "application/json"},
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.aclose()

    async def aclose(self):
        await self._client.aclose()

    async def _request(self, method, path, payload=None, *, retry=True, retry_busy=True,
                       allow_boolean=False):
        """Send one callback. `retry` resends it once after a lost connection and, unless
        `retry_busy` is False (a caller that retries Rails' 503 itself), once after a 503."""
        # A total deadline also bounds a server that trickles bytes indefinitely.
        try:
            async with asyncio.timeout(25):
                return await self._bounded_request(
                    method, path, payload, retry=retry, retry_busy=retry_busy,
                    allow_boolean=allow_boolean,
                )
        except TimeoutError:
            raise RailsTransportError("Rails request deadline exceeded") from None

    async def _bounded_request(
        self, method, path, payload=None, *, retry=True, retry_busy=True, allow_boolean=False
    ):
        body = (
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
            if payload is not None
            else None
        )
        if body and len(body) > self._limit:
            raise RailsTransportError("Rails request exceeds size limit")
        for attempt in range(2 if retry else 1):
            try:
                async with self._client.stream(
                    method,
                    self._origin + "/internal/" + self._namespace + "/" + path,
                    content=body,
                    headers={"Content-Type": "application/json"},
                ) as response:
                    chunks = bytearray()
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > self._limit:
                            raise RailsTransportError("Rails response exceeds size limit")
                    if response.status_code == 503 and retry and retry_busy and attempt == 0:
                        continue
                    if response.status_code != 200:
                        raise RailsClientError(response.status_code, _refusal_code(chunks))
                    result = json.loads(chunks)
                    if not isinstance(result, dict) and not (
                        allow_boolean and isinstance(result, bool)
                    ):
                        raise RailsTransportError("Invalid Rails receipt")
                    return result
            except httpx.TransportError:
                if not retry or attempt:
                    raise RailsTransportError("Rails receipt unavailable") from None
            except (ValueError, UnicodeError):
                raise RailsTransportError("Invalid Rails receipt") from None
        raise RailsTransportError("Rails receipt unavailable")

class RailsExecutionClient(RailsCallbackTransport):
    """Share transport and execution callbacks without domain-specific operations."""

    @staticmethod
    def _path(operation_id, action=""):
        return "operations/" + quote(str(operation_id), safe="") + ("/" + action if action else "")

    async def _callback(self, claim, action, **values):
        return await self._request(
            "POST",
            self._path(claim.operation_id, action),
            {**claim.identity(), **values},
            allow_boolean=action == "usage",
        )

    async def heartbeat(self, claim, checkpoint: str | None = None):
        return await self._callback(claim, "heartbeat", checkpoint=checkpoint)

    async def fail(self, claim, code: str, retryable: bool):
        return await self._callback(claim, "fail", code=code, retryable=retryable)

    async def start_provider(
        self, claim, observation_id: str, stage: str, provider: str, model: str
    ):
        result = await self._callback(
            claim,
            "start_provider",
            observation_id=observation_id,
            stage=stage,
            provider=provider,
            model=model,
        )
        if result.get("observation_id") != observation_id:
            raise RailsTransportError("Invalid provider admission receipt")
        return result

    async def usage(
        self,
        claim,
        usage: list[dict[str, Any]],
        *,
        incomplete=False,
        observation_id: str | None = None,
    ):
        return await self._callback(
            claim, "usage", usage=usage, incomplete=incomplete, observation_id=observation_id
        )
