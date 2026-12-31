"""What a provider has takes the place of a source that cannot be reached."""

from __future__ import annotations

import io
import json
from datetime import date

import pytest
import providerkit.api
import providerkit_api
import requests

from providerkit import (
    DepositedFile,
    Fallback,
    FallbackMeans,
    FallbackMixin,
    FileMeans,
    ProviderBase,
    call_with_fallback,
)
from providerkit.api import ApiError, ApiProvider, UnreachableApi, provider_class

DAY = date(2026, 12, 1)


class _RatesProvider(ProviderBase):
    name = "rates"
    display_name = "Rates"
    _default_services_cfg = {"rates": {"label": "Rates", "fields": {}}}
    failure: Exception | None = None
    kept: Fallback | None = Fallback({"EUR": 1}, "rates.json", DAY)

    def rates(self, currency: str = "") -> dict[str, int]:
        if self.failure:
            raise self.failure
        return {"EUR": 2}

    def find_fallback(self, service_name, *args, **kwargs):
        self.asked = (service_name, args, kwargs)
        return self.kept


def test_the_source_comes_first() -> None:
    provider = _RatesProvider()
    outcome = provider.call_service_with_fallback("rates")
    assert outcome.value == {"EUR": 2}
    assert not outcome.is_fallback
    assert (outcome.fallback, outcome.error) == (None, None)
    assert not hasattr(provider, "asked")


@pytest.mark.parametrize(
    "failure",
    [requests.ConnectionError("closed"), requests.HTTPError("503"), TimeoutError()],
)
def test_a_fallback_replaces_a_source_that_cannot_be_reached(failure) -> None:
    provider = _RatesProvider()
    provider.failure = failure
    outcome = provider.call_service_with_fallback("rates", currency="EUR")
    assert outcome.value == {"EUR": 1}
    assert outcome.is_fallback
    assert (outcome.fallback.origin, outcome.fallback.day) == ("rates.json", DAY)
    assert outcome.error is failure
    assert provider.asked == ("rates", (), {"currency": "EUR"})
    # The source is asked again as soon as it is back.
    provider.failure = None
    assert provider.call_service_with_fallback("rates", currency="EUR").value == {
        "EUR": 2
    }


def test_an_empty_fallback_is_still_one() -> None:
    provider = _RatesProvider()
    provider.failure, provider.kept = OSError(), Fallback(None)
    outcome = provider.call_service_with_fallback("rates")
    assert outcome.is_fallback
    assert (outcome.value, outcome.fallback.day) == (None, None)


def test_without_a_fallback_the_error_is_raised() -> None:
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


def test_call_service_never_uses_a_fallback() -> None:
    provider = _RatesProvider()
    provider.failure = requests.ConnectionError("closed")
    with pytest.raises(requests.ConnectionError):
        provider.call_service("rates")


@pytest.mark.parametrize("status", [503, 429, 401, 404])
def test_a_configured_api_only_hides_what_may_not_last(
    api, monkeypatch, status
) -> None:
    api.answers["/data"] = lambda request: (status, {}, "")
    monkeypatch.setattr(
        ApiProvider, "find_fallback", lambda *args, **kwargs: Fallback([])
    )
    provider = api.provider(fields={"id": {"path": "id"}})
    if status in (503, 429):
        outcome = provider.call_service_with_fallback("sample")
        assert outcome.is_fallback
        assert isinstance(outcome.error, UnreachableApi)
    else:  # A wrong key or address.
        with pytest.raises(ApiError, match=str(status)):
            provider.call_service_with_fallback("sample")


def test_an_api_with_a_custom_base_uses_the_fallback_of_the_base(api) -> None:
    api.answers["/data"] = lambda request: (503, {}, "")
    provider = provider_class(_RatesProvider)(config={"url": f"{api.url}/data"})
    provider.trusted_hosts = frozenset({"127.0.0.1"})
    outcome = provider.call_service_with_fallback("sample")
    assert (outcome.value, outcome.fallback.day) == ({"EUR": 1}, DAY)
    assert isinstance(outcome.error, UnreachableApi)


def test_the_former_import_path_has_the_same_names() -> None:
    assert set(providerkit_api.__all__) == set(providerkit.api.__all__) - {"client"}


def test_a_provider_can_try_several_means(tmp_path) -> None:
    class Provider(_RatesProvider):
        failure = requests.ConnectionError("closed")

        def find_fallback(self, service_name, *args, **kwargs):
            for path in (tmp_path / "missing.json", tmp_path / "rates.json"):
                if path.exists():
                    return Fallback(json.loads(path.read_text()), path.name)
            return None

    (tmp_path / "rates.json").write_text('{"EUR": 3}')
    outcome = Provider().call_service_with_fallback("rates")
    assert (outcome.value, outcome.fallback.origin) == ({"EUR": 3}, "rates.json")


def test_two_functions_are_enough() -> None:
    outcome = call_with_fallback(
        lambda: _fail(ValueError("closed")), lambda: Fallback(3), (ValueError,)
    )
    assert (outcome.value, str(outcome.error)) == (3, "closed")


def _fail(error):
    raise error


def test_a_provider_reads_the_file_deposited_for_it(monkeypatch) -> None:
    class Provider(_RatesProvider):
        failure = requests.ConnectionError("closed")
        fallback_means = (
            FileMeans("export", "Export", extensions=(".json",)),
            FallbackMeans("mirror", "Mirror"),
        )

        def find_fallback(self, service_name, *args, **kwargs):
            file = self.fallback_file("export")
            with file.open() as opened:
                return Fallback(json.load(opened), file.origin, file.day)

    monkeypatch.setattr(FallbackMixin, "_fallback_file_finders", [])
    provider = Provider()
    export, mirror = provider.fallback_means
    assert provider.fallback_file("export") is None
    assert provider.describe_fallback(export) is None

    file = DepositedFile(lambda: io.BytesIO(b'{"EUR": 4}'), "rates.json", DAY)
    FallbackMixin.register_fallback_file_finder(
        lambda found, name: file if (found, name) == (provider, "export") else None
    )
    outcome = provider.call_service_with_fallback("rates")
    assert outcome.value == {"EUR": 4}
    held = provider.describe_fallback(export)
    assert (held.origin, held.day) == ("rates.json", DAY)
    assert provider.describe_fallback(mirror) is None


def test_a_file_means_says_what_it_accepts() -> None:
    assert FileMeans("export", "Export", extensions=(".CSV",)).accepts("a.csv")
    assert not FileMeans("export", "Export", extensions=(".csv",)).accepts("a.json")
    assert FileMeans("export", "Export").accepts("a.json")
