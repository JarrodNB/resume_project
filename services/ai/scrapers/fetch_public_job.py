"""Fetch one public job page without credentials, rebinding or unchecked redirects.

The injected client's normal transport/proxy routing stays active. Requests use
validated literal IPs with the original Host and TLS SNI, so neither a local nor
proxy-side second DNS lookup can switch the destination to a private address.
No cookies, authorization headers or client defaults are copied into requests.
Decode the bounded body using its HTTP charset, or HTML declarations and byte markers.
Each request (one per redirect hop) gets a `job_page.fetch` trace span with the
host, stage, status, size and timings, so a failed attempt shows where it stopped.
"""

from contextlib import closing
from time import monotonic
from urllib.parse import urljoin

import httpx
import logfire
from bs4 import UnicodeDammit

from scrapers.job_page import JobPageUnreadableError, JobPostingNotFoundError
from scrapers.public_job_url import public_job_url, resolve_public_job_host

MAX_JOB_PAGE_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
FETCH_BUDGET_SECONDS = 20
# Many job sites render pages on the server and take several seconds to send headers.
READ_TIMEOUT_SECONDS = 10
CONNECT_TIMEOUT_SECONDS = 5


def fetch_public_job_html(url: str, client: httpx.Client) -> str:
    """Validate and pin every hop; bound streamed bytes and elapsed fetch time."""
    deadline = monotonic() + FETCH_BUDGET_SECONDS
    current = public_job_url(url)
    for hop in range(MAX_REDIRECTS + 1):
        target = httpx.URL(current)
        with logfire.span("job_page.fetch", host=target.host, hop=hop) as span:
            html, redirect = _fetch_job_page_hop(url, target, hop, deadline, client, span)
        if html is not None:
            return html
        current = redirect
    raise JobPageUnreadableError("The job website could not be read")


def _fetch_job_page_hop(url, target, hop, deadline, client, span) -> tuple[str | None, str | None]:
    """Fetch one hop and return (decoded HTML, None) or (None, the next validated URL).

    Span attributes are set as each stage finishes, so a timeout or error leaves
    the last stage reached plus whatever was known at that point. Elapsed times
    count from the start of the hop. Timeouts are fixed when the request starts,
    so a stalled body can run past the fetch budget by up to one read timeout;
    that surfaces as a retryable httpx.ReadTimeout.
    """
    started = monotonic()
    span.set_attribute("stage", "resolving_dns")
    try:
        address = resolve_public_job_host(target.host, target.port or (443 if target.scheme == "https" else 80), deadline)
    finally:
        span.set_attribute("dns_seconds", round(monotonic() - started, 3))
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise JobPageUnreadableError("The job website took too long")
    read_timeout = min(READ_TIMEOUT_SECONDS, remaining)
    span.set_attribute("read_timeout_seconds", round(read_timeout, 3))
    span.set_attribute("budget_remaining_seconds", round(remaining, 3))
    # Covers connecting, TLS and waiting for the response headers.
    span.set_attribute("stage", "sending_request")
    # A new Request bypasses client cookies/default headers and send(auth=None)
    # bypasses client authentication. Environment proxy/CA settings stay intact.
    request = httpx.Request(
        "GET", target.copy_with(host=address),
        headers={"Host": target.netloc.decode("ascii"), "Accept-Encoding": "identity",
                 "Accept": "text/html,application/xhtml+xml", "User-Agent": "Careerdrafter job import"},
        extensions={"sni_hostname": target.host, "job_origin_hostname": target.host,
                    "timeout": httpx.Timeout(read_timeout, connect=min(CONNECT_TIMEOUT_SECONDS, remaining)).as_dict()},
    )
    with closing(client.send(request, stream=True, follow_redirects=False, auth=None)) as response:
        span.set_attribute("elapsed_at_headers_seconds", round(monotonic() - started, 3))
        span.set_attribute("status_code", response.status_code)
        if response.status_code in (301, 302, 303, 307, 308):
            span.set_attribute("stage", "redirect")
            if hop == MAX_REDIRECTS or not response.headers.get("location"):
                raise JobPageUnreadableError("The job website redirected too many times")
            next_url = public_job_url(urljoin(str(target), response.headers["location"]))
            if target.scheme == "https" and httpx.URL(next_url).scheme != "https":
                raise JobPageUnreadableError("The job website redirected to an insecure page")
            span.set_attribute("redirect_host", httpx.URL(next_url).host)
            return None, next_url
        if response.status_code in (404, 410):
            raise JobPostingNotFoundError(url)
        if response.status_code in (401, 403):
            raise JobPageUnreadableError("The job website requires login or blocks access; paste the ad instead")
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise JobPageUnreadableError("Compressed job pages are not supported; paste the ad instead")
        media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        span.set_attribute("content_type", media_type)
        if media_type not in ("text/html", "application/xhtml+xml"):
            raise JobPageUnreadableError("The job URL did not return a web page")
        length = response.headers.get("content-length")
        if length and (not length.isascii() or not length.isdigit() or int(length) > MAX_JOB_PAGE_BYTES):
            raise JobPageUnreadableError("The job page is too large to read")
        span.set_attribute("stage", "reading_body")
        content = bytearray()
        try:
            # Do not coalesce chunks: slow responses must reach the deadline check
            # for each network chunk, rather than waiting for a large buffer to fill.
            for chunk in response.iter_raw():
                if monotonic() >= deadline:
                    raise JobPageUnreadableError("The job website took too long")
                if len(content) + len(chunk) > MAX_JOB_PAGE_BYTES:
                    raise JobPageUnreadableError("The job page is too large to read")
                content.extend(chunk)
        finally:
            span.set_attribute("body_bytes", len(content))
            span.set_attribute("elapsed_seconds", round(monotonic() - started, 3))
        if monotonic() >= deadline:
            raise JobPageUnreadableError("The job website took too long")
        span.set_attribute("stage", "done")
        if response.charset_encoding:
            try:
                return content.decode(response.charset_encoding, errors="replace"), None
            except LookupError:
                # An unknown HTTP charset cannot override a usable HTML declaration.
                pass
        return UnicodeDammit(bytes(content), is_html=True).unicode_markup or "", None
