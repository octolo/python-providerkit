from types import SimpleNamespace
from unittest.mock import patch

import pytest

from providerkit.kit.retry import (
    RateLimitError,
    call_with_rate_limit,
    is_rate_limited,
    retry_after_seconds,
)


def _response(status_code, headers=None):
    return SimpleNamespace(status_code=status_code, headers=headers or {})


def test_retry_after_reads_delay_seconds() -> None:
    assert retry_after_seconds(_response(429, {"Retry-After": "12"})) == 12


def test_retry_after_reads_reset_timestamp() -> None:
    with patch("providerkit.kit.retry.time.time", return_value=1_700_000_000):
        assert (
            retry_after_seconds(_response(429, {"X-RateLimit-Reset": "1700000030"}))
            == 30
        )
        assert (
            retry_after_seconds(_response(429, {"x-rate-limit-reset": "1700000030000"}))
            == 30
        )


def test_rate_limit_waits_then_returns_the_next_response() -> None:
    responses = [_response(429, {"Retry-After": "2"}), _response(200)]

    with patch("providerkit.kit.retry.time.sleep") as sleep:
        result = call_with_rate_limit(lambda: responses.pop(0))

    assert result.status_code == 200
    sleep.assert_called_once_with(2)


def test_rate_limit_uses_default_wait_when_delay_is_missing() -> None:
    responses = [_response(429), _response(200)]

    with patch("providerkit.kit.retry.time.sleep") as sleep:
        result = call_with_rate_limit(lambda: responses.pop(0), default_wait=60)

    assert result.status_code == 200
    sleep.assert_called_once_with(60)


def test_non_429_response_with_retry_after_is_treated_as_a_rate_limit() -> None:
    assert is_rate_limited(_response(503, {"Retry-After": "4"}))
    responses = [_response(503, {"Retry-After": "4"}), _response(200)]

    with patch("providerkit.kit.retry.time.sleep") as sleep:
        result = call_with_rate_limit(lambda: responses.pop(0))

    assert result.status_code == 200
    sleep.assert_called_once_with(4)


def test_provider_rate_limit_error_is_retried() -> None:
    calls = {"count": 0}

    def call():
        calls["count"] += 1
        if calls["count"] == 1:
            raise RateLimitError("Quota exhausted.", retry_after=3)
        return _response(200)

    with patch("providerkit.kit.retry.time.sleep") as sleep:
        result = call_with_rate_limit(call)

    assert result.status_code == 200
    sleep.assert_called_once_with(3)


def test_rate_limit_raises_when_wait_exceeds_the_maximum() -> None:
    limited = _response(429, {"Retry-After": "120"})

    with (
        patch("providerkit.kit.retry.time.sleep") as sleep,
        pytest.raises(RateLimitError, match="Retry in 120"),
    ):
        call_with_rate_limit(lambda: limited, max_wait=60)

    sleep.assert_not_called()


def test_other_status_codes_are_not_retried() -> None:
    missing = _response(404)
    calls = {"count": 0}

    def call():
        calls["count"] += 1
        return missing

    with patch("providerkit.kit.retry.time.sleep") as sleep:
        assert call_with_rate_limit(call) is missing

    assert calls["count"] == 1
    sleep.assert_not_called()


def test_attempts_must_be_positive() -> None:
    with pytest.raises(ValueError, match="attempts"):
        call_with_rate_limit(lambda: _response(200), attempts=0)
