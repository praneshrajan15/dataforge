"""Shared HTTP retry, Retry-After, and OpenAI-style usage helpers for sync/async clients."""

from __future__ import annotations

import httpx

RETRYABLE_HTTP_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


def is_rate_limit_error(exc: BaseException) -> bool:
    """Return whether an exception is an HTTP 429 response."""
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429


def is_retryable_http_error(exc: BaseException, *, include_timeouts: bool = True) -> bool:
    """Return whether a provider HTTP failure is transient and safe to retry."""
    if include_timeouts and isinstance(exc, httpx.TimeoutException):
        return True
    return (
        isinstance(exc, httpx.HTTPStatusError)
        and exc.response.status_code in RETRYABLE_HTTP_STATUS_CODES
    )


def parse_retry_after_seconds(
    exc: httpx.HTTPStatusError,
    *,
    fallback_s: float,
    max_s: float | None = None,
) -> float:
    """Return a bounded provider Retry-After delay when present and numeric."""
    raw_retry_after = exc.response.headers.get("retry-after")
    if raw_retry_after is None:
        return fallback_s
    try:
        delay = max(float(raw_retry_after), fallback_s)
    except ValueError:
        return fallback_s
    if max_s is not None:
        return min(delay, max_s)
    return delay


def extract_openai_reasoning_tokens(usage: object) -> int:
    """Return hidden reasoning tokens from an OpenAI-style usage payload."""
    if not isinstance(usage, dict):
        return 0
    details = usage.get("completion_tokens_details")
    if not isinstance(details, dict):
        return 0
    value = details.get("reasoning_tokens", 0)
    return int(value) if isinstance(value, int | float) else 0
