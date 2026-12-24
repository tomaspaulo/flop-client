from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

from .config import (
    MIN_RETRY_AFTER_S,
    RETRY_FACTOR,
    RETRY_INITIAL_S,
    RETRY_MAX_SLEEP_S,
    RETRY_TOTAL_WAIT_S,
)
from .http import HttpError

T = TypeVar("T")

# Capacity / availability failures worth retrying. Do not retry decode-policy
# rejections or client errors — they will not succeed on a later attempt.
_RETRY_NEEDLES = (
    "channel pool is full",
    "no valid miner-signed standing offer",
    "standing offer discovery",
    "timeouterror",
    "the operation was aborted due to timeout",
    "error code: 502",
    "error code: 503",
    "bad gateway",
    "service unavailable",
    "miner capacity fully reserved",
    "info proof refused",
    "overloaded",
)
_NO_RETRY_NEEDLES = (
    "temperature 0 conflicts",
    "pinned decode policy",
    "unsupported_capability",
    "model_not_found",
    "json_mode",
    "verified charge exceeds sponsored ceiling",
)


def is_retryable(exc: BaseException) -> bool:
    if not isinstance(exc, HttpError):
        return False
    if exc.status in {401, 403, 404, 400, 402, 422}:
        # 400/422 are client errors; temperature conflict sometimes arrives as 503
        # so we still inspect the message below for 5xx.
        if exc.status != 400 and exc.status < 500:
            return False
        # 400 is never retried
        if exc.status == 400:
            return False
    msg = str(exc).lower()
    if any(n in msg for n in _NO_RETRY_NEEDLES):
        return False
    if exc.status in {500, 502, 503, 429}:
        # Capacity language varies ("channel pool is full", "miner capacity fully
        # reserved", "info proof refused: HTTP 429"). Retry all of these 5xx/429s
        # unless a no-retry needle already matched.
        return True
    return any(n in msg for n in _RETRY_NEEDLES)


def retry_after_s(headers: dict[str, str] | None, attempt: int) -> float:
    """Backoff with jitter. Ignore too-short Retry-After values (we saw 1s)."""
    base = min(RETRY_MAX_SLEEP_S, RETRY_INITIAL_S * (RETRY_FACTOR ** attempt))
    hinted = 0.0
    if headers:
        raw = headers.get("Retry-After") or headers.get("retry-after")
        if raw:
            try:
                hinted = float(raw)
            except ValueError:
                hinted = 0.0
    if hinted >= MIN_RETRY_AFTER_S:
        delay = min(RETRY_MAX_SLEEP_S, max(base * 0.5, hinted))
    else:
        delay = base
    jitter = random.uniform(0.7, 1.3)
    return max(MIN_RETRY_AFTER_S, delay * jitter)


def with_retry(op: Callable[[], T], *, total_wait_s: float = RETRY_TOTAL_WAIT_S, on_retry=None) -> T:
    started = time.monotonic()
    attempt = 0
    while True:
        try:
            return op()
        except Exception as exc:
            if not is_retryable(exc):
                raise
            elapsed = time.monotonic() - started
            remaining = total_wait_s - elapsed
            if remaining <= 0.5:
                raise
            headers = getattr(exc, "headers", None)
            sleep_s = min(remaining, retry_after_s(headers, attempt))
            if on_retry:
                on_retry(attempt, sleep_s, exc)
            time.sleep(sleep_s)
            attempt += 1
