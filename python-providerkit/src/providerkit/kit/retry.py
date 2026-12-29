"""Wait and retry when a provider response asks for a later attempt."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

_TOO_MANY_REQUESTS = 429


class RateLimitError(RuntimeError):
    """Raised when a provider asks the caller to retry later."""

    def __init__(
        self, message: str = "Rate limit reached.", *, retry_after: float | None = None
    ):
        self.retry_after = retry_after
        super().__init__(message)


def retry_after_seconds(response: Any) -> float | None:
    """Return how long to wait before retrying, when the response says so."""
    wait = _retry_after_header(_header(response, "Retry-After"))
    if wait is not None:
        return wait
    for name in ("X-RateLimit-Reset", "X-Rate-Limit-Reset"):
        wait = _reset_header(_header(response, name))
        if wait is not None:
            return wait
    return None


def is_rate_limited(response: Any) -> bool:
    """Return whether the response is a rate-limit refusal."""
    status = getattr(response, "status_code", None)
    if status == _TOO_MANY_REQUESTS:
        return True
    return (
        isinstance(status, int)
        and status >= 400
        and retry_after_seconds(response) is not None
    )


def call_with_rate_limit(
    call: Callable[[], Any],
    *,
    max_wait: float = 60,
    attempts: int = 3,
    default_wait: float | None = None,
    limited: Callable[[Any], bool] | None = None,
) -> Any:
    """Call ``call`` and retry a rate-limit refusal while the wait stays within ``max_wait``."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    is_limited = limited or is_rate_limited
    for attempt in range(attempts):
        try:
            response = call()
        except RateLimitError as exc:
            retry_after = exc.retry_after
            if (
                attempt == attempts - 1
                or retry_after is None
                or not _can_wait(retry_after, max_wait)
            ):
                raise
            time.sleep(retry_after)
            continue
        if not is_limited(response):
            return response
        wait = retry_after_seconds(response)
        if wait is None:
            wait = default_wait
        if attempt == attempts - 1 or wait is None or not _can_wait(wait, max_wait):
            raise _rate_limit_error(wait)
        time.sleep(wait)
    raise _rate_limit_error(None)


def _can_wait(wait: float | None, max_wait: float) -> bool:
    return wait is not None and 0 <= wait <= max_wait


def _rate_limit_error(wait: float | None) -> RateLimitError:
    if wait is None:
        return RateLimitError()
    return RateLimitError(
        f"Rate limit reached. Retry in {wait:g} seconds.", retry_after=wait
    )


def _header(response: Any, name: str) -> str:
    headers = getattr(response, "headers", None)
    if not isinstance(headers, Mapping):
        return ""
    value = headers.get(name)
    if value in (None, ""):
        value = headers.get(name.lower())
    return str(value).strip() if value not in (None, "") else ""


def _retry_after_header(value: str) -> float | None:
    if not value:
        return None
    if value.isdigit():
        return float(value)
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0.0, (moment - datetime.now(timezone.utc)).total_seconds())


def _reset_header(value: str) -> float | None:
    if not value:
        return None
    try:
        reset = float(value)
    except ValueError:
        return None
    if reset >= 1_000_000_000_000:
        reset /= 1000
    elif reset < 1_000_000_000:
        return None
    return max(0.0, reset - time.time())
