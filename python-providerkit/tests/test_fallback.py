"""A local copy takes the place of a source that cannot be reached."""

from __future__ import annotations

from datetime import date

import pytest
import requests

from providerkit import LocalCopy, ProviderBase, call_with_fallback
from providerkit.api import ApiProvider

DAY = date(2026, 12, 1)


class _RatesProvider(ProviderBase):
    name = "rates"
    display_name = "Rates"
    _default_services_cfg = {"rates": {"label": "Rates", "fields": {}}}
    failure: Exception | None = None
    kept: LocalCopy | None = LocalCopy({"EUR": 1}, DAY)

    def rates(self, currency: str = "") -> dict[str, int]:
        if self.failure:
            raise self.failure
        return {"EUR": 2}

    def find_copy(self, service_name, *args, **kwargs):
        self.asked = (service_name, args, kwargs)
        return self.kept


def test_the_source_comes_first() -> None:
    provider = _RatesProvider()
    outcome = provider.call_service_with_fallback("rates")
    assert outcome.value == {"EUR": 2}
    assert not outcome.is_copy
    assert (outcome.copied_on, outcome.error) == (None, None)
    assert not hasattr(provider, "asked")


@pytest.mark.parametrize(
    "failure",
    [requests.ConnectionError("closed"), requests.HTTPError("503"), TimeoutError()],
)
def test_a_copy_replaces_a_source_that_cannot_be_reached(failure) -> None:
    provider = _RatesProvider()
    provider.failure = failure
    outcome = provider.call_service_with_fallback("rates", currency="EUR")
    assert outcome.value == {"EUR": 1}
    assert outcome.is_copy
    assert (outcome.copied_on, outcome.error) == (DAY, failure)
    assert provider.asked == ("rates", (), {"currency": "EUR"})
    # The source is asked again as soon as it is back.
    provider.failure = None
    assert provider.call_service_with_fallback("rates", currency="EUR").value == {
        "EUR": 2
    }


def test_an_empty_copy_is_still_a_copy() -> None:
    provider = _RatesProvider()
    provider.failure, provider.kept = OSError(), LocalCopy(None)
    outcome = provider.call_service_with_fallback("rates")
    assert outcome.is_copy
    assert (outcome.value, outcome.copied_on) == (None, None)


def test_without_a_copy_the_error_is_raised() -> None:
    provider = _RatesProvider()
    provider.failure, provider.kept = requests.ConnectionError("closed"), None
    with pytest.raises(requests.ConnectionError, match="closed"):
        provider.call_service_with_fallback("rates")


def test_a_mistake_is_never_hidden() -> None:
    provider = _RatesProvider()
    provider.failure = KeyError("EUR")
    with pytest.raises(KeyError):
        provider.call_service_with_fallback("rates")
    with pytest.raises(AttributeError):
        provider.call_service_with_fallback("unknown")
    assert not hasattr(provider, "asked")


def test_call_service_never_uses_a_copy() -> None:
    provider = _RatesProvider()
    provider.failure = requests.ConnectionError("closed")
    with pytest.raises(requests.ConnectionError):
        provider.call_service("rates")


def test_a_configured_api_can_have_copies_too() -> None:
    class Provider(ApiProvider):
        def find_copy(self, service_name, *args, **kwargs):
            return LocalCopy([], DAY)

    error = Provider.unreachable_errors[0]("closed")
    provider = Provider(config={"url": "https://example.org/rates"})
    provider.call_service = lambda *args, **kwargs: _fail(error)
    assert provider.call_service_with_fallback("records").error is error


def test_two_functions_are_enough() -> None:
    outcome = call_with_fallback(
        lambda: _fail(ValueError("closed")), lambda: LocalCopy(3), (ValueError,)
    )
    assert (outcome.value, str(outcome.error)) == (3, "closed")


def _fail(error):
    raise error
