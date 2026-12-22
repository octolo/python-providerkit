"""Execution, filtering, cache, and config resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from providerkit.kit import ProviderBase
from providerkit.providers.base import ProviderListBase
from providerkit.providers.folder import ProviderListFolder
from providerkit.providers.package import ProviderListPackage

ALPHABET_DIR = Path("tests/test_providers_alphabet")


class _StrictProvider(ProviderBase):
    name = "strict"
    display_name = "Strict Provider"
    _default_services_cfg = {
        "ping": {"label": "Ping", "description": "Ping", "fields": {}},
    }

    def ping(self) -> str:
        return "pong"


def test_filter_providers_matches_substring_and_skips_missing() -> None:
    providers = ProviderListFolder().get_providers(dir_path=ALPHABET_DIR)
    matched = ProviderListBase().filter_providers(providers, {"name": "spain"})
    assert [provider.name for provider in matched] == ["spain_alphabet"]
    missing = ProviderListBase().filter_providers(providers, {"no_such_attr": "x"})
    assert missing == []


def test_provider_query_filters_by_name_or_display_name() -> None:
    package = ProviderListPackage()
    names = [
        provider.name
        for provider in package.get_providers(
            lib_name="providerkit", provider_query="json"
        )
    ]
    assert names == ["json"]


def test_query_does_not_filter_providers() -> None:
    package = ProviderListPackage()
    names = {
        provider.name
        for provider in package.get_providers(lib_name="providerkit", query="json")
    }
    assert {"package", "config", "json", "folder"} <= names


def test_add_fields_does_not_mutate_class_services_cfg() -> None:
    before = set(ProviderListPackage.services_cfg["get_providers"]["fields"])
    ProviderListPackage().get_providers(
        lib_name="providerkit",
        add_fields={
            "geo_data": {
                "label": "Data source",
                "description": "Data source",
                "format": "str",
            }
        },
    )
    after = set(ProviderListPackage.services_cfg["get_providers"]["fields"])
    assert after == before
    assert "geo_data" not in ProviderListBase.services_cfg["get_providers"]["fields"]


def test_execute_providers_honors_dir_path_and_strict_signatures() -> None:
    folder = ProviderListFolder()
    executed, last = folder.execute_providers(
        "get_alphabet",
        dir_path=str(ALPHABET_DIR),
        provider_query="spain",
        format="terminal",
    )
    assert [item["name"] for item in executed] == ["spain_alphabet"]
    assert last == "spain_alphabet"
    assert "error" not in executed[0]
    alphabet = executed[0]["provider"].get_service_result("get_alphabet")
    assert alphabet[0] == "A"


def test_execute_providers_records_method_errors() -> None:
    package = ProviderListPackage()
    executed, _last = package.execute_providers(
        "check_packages", lib_name="providerkit"
    )
    assert executed
    assert all("error" not in item for item in executed)


def test_call_service_ignores_unknown_kwargs_on_strict_methods() -> None:
    provider = _StrictProvider(name="strict", display_name="Strict Provider")
    assert provider.call_service("ping", lib_name="providerkit", query="x") == "pong"


def test_call_service_unauthorized_raises_on_repeat() -> None:
    package = ProviderListPackage()
    with pytest.raises(AttributeError, match="do not appears"):
        package.call_service("not_a_service")
    with pytest.raises(AttributeError, match="do not appears"):
        package.call_service("not_a_service")


def test_call_service_retries_after_authorization_is_restored() -> None:
    provider = _StrictProvider(name="strict", display_name="Strict Provider")
    provider.services_cfg = {}
    with pytest.raises(AttributeError, match="do not appears"):
        provider.call_service("ping")
    provider.services_cfg = {
        "ping": {"label": "Ping", "description": "Ping", "fields": {}},
    }
    assert provider.call_service("ping") == "pong"
    cached = provider.get_service_results_cache()["ping"]
    assert cached.get("failed") is False
    assert "error" not in cached


def test_get_infos_returns_a_stable_public_snapshot() -> None:
    provider = _StrictProvider(name="strict", display_name="Strict Provider")
    listing_infos = ProviderListBase.get_infos(provider)
    assert listing_infos["name"] == "strict"
    assert listing_infos["class_name"] == "_StrictProvider"
    assert listing_infos["hash"] == ProviderListBase.get_infos(provider)["hash"]
    assert "_service_results_cache" not in listing_infos


def test_config_does_not_read_unprefixed_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Demo(ProviderBase):
        name = "demo"
        display_name = "Demo"
        config_keys = ["SECRET_KEY"]
        config_prefix = "DEMO"

    monkeypatch.setenv("SECRET_KEY", "leaked-from-process")
    monkeypatch.delenv("DEMO_DEMO_SECRET_KEY", raising=False)
    monkeypatch.delenv("DEMO_SECRET_KEY", raising=False)
    provider = Demo(name="demo", display_name="Demo")
    assert provider._get_config_or_env("SECRET_KEY") is None

    monkeypatch.setenv("DEMO_SECRET_KEY", "provider-scoped")
    assert provider._get_config_or_env("SECRET_KEY") == "provider-scoped"


def test_calculate_cost_missing_method() -> None:
    provider = _StrictProvider(name="strict", display_name="Strict Provider")
    with pytest.raises(AttributeError, match="not implemented"):
        provider.calculate_cost("ping")


def test_alphabet_call_service_works() -> None:
    providers = ProviderListFolder().get_providers(dir_path=ALPHABET_DIR)
    spain = next(
        provider for provider in providers if provider.name == "spain_alphabet"
    )
    letters = spain.call_service("get_alphabet")
    assert "Ñ" in letters
