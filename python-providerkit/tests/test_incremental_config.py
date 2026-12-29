"""Incremental configuration slots and call-loop fallback."""

from __future__ import annotations

import pytest

from providerkit.helpers import call_providers
from providerkit.kit import ProviderBase
from providerkit.providers.base import ProviderListBase


class DemoProvider(ProviderBase):
    name = "demo"
    display_name = "Demo"
    config_keys = ["USERNAME", "PASSWORD", "URL_BASE"]
    config_prefix = "DEMO"
    _default_services_cfg = {
        "login": {"label": "Login", "description": "Login", "fields": {}},
    }

    def login(self) -> str:
        username = self._get_config_or_env("USERNAME")
        password = self._get_config_or_env("PASSWORD")
        url_base = self._get_config_or_env("URL_BASE")
        if username != "user2" or password != "pass2":
            raise RuntimeError("authentication failed")
        return f"{username}@{url_base}"


class _DemoList(ProviderListBase):
    def get_providers(self, *_args, **_kwargs):
        return [DemoProvider(name="demo", display_name="Demo")]


def test_slot_two_falls_back_to_unsuffixed_shared_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_DEMO_USERNAME", "user1")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD", "pass1")
    monkeypatch.setenv("DEMO_DEMO_URL_BASE", "https://shared.example")
    monkeypatch.setenv("DEMO_DEMO_USERNAME_2", "user2")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD_2", "pass2")
    monkeypatch.delenv("DEMO_DEMO_URL_BASE_2", raising=False)

    provider = DemoProvider(name="demo", display_name="Demo")
    assert provider.get_config_indexes() == [1, 2]
    assert provider.config_count == 2

    provider.use_config_index(2)
    assert provider._get_config_or_env("USERNAME") == "user2"
    assert provider._get_config_or_env("PASSWORD") == "pass2"
    assert provider._get_config_or_env("URL_BASE") == "https://shared.example"


def test_any_configured_incremental_key_creates_a_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_URL_BASE_2", "https://second.example")
    provider = DemoProvider(name="demo", display_name="Demo")
    assert provider.get_config_indexes() == [1, 2]
    provider.use_config_index(2)
    assert provider._get_config_or_env("URL_BASE") == "https://second.example"


def test_incomplete_slot_fails_auth_and_first_tries_the_next_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_DEMO_USERNAME", "user1")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD", "pass1")
    monkeypatch.setenv("DEMO_DEMO_URL_BASE", "https://shared.example")
    monkeypatch.setenv("DEMO_DEMO_USERNAME_2", "user2")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD_2", "pass2")

    results = call_providers(
        config=[
            {
                "class": "tests.test_incremental_config.DemoProvider",
                "config": {},
            }
        ],
        command="login",
        first=True,
    )
    assert results[0]["config_index"] == 2
    assert results[0]["result"] == "user2@https://shared.example"
    assert "error" not in results[0]


def test_all_returns_one_result_per_config_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_DEMO_USERNAME", "user1")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD", "pass1")
    monkeypatch.setenv("DEMO_DEMO_URL_BASE", "https://shared.example")
    monkeypatch.setenv("DEMO_DEMO_USERNAME_2", "user2")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD_2", "pass2")

    results = call_providers(
        config=[
            {
                "class": "tests.test_incremental_config.DemoProvider",
                "config": {},
            }
        ],
        command="login",
    )
    assert [item["config_index"] for item in results] == [1, 2]
    assert results[0]["error"] == "authentication failed"
    assert results[1]["result"] == "user2@https://shared.example"


def test_execute_providers_keeps_later_slots_when_first_is_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_DEMO_USERNAME", "user2")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD", "pass2")
    monkeypatch.setenv("DEMO_DEMO_URL_BASE", "https://shared.example")
    monkeypatch.setenv("DEMO_DEMO_USERNAME_2", "user2")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD_2", "pass2")

    executed, last = _DemoList().execute_providers("login", first=False)
    assert last == "demo"
    assert [item["config_index"] for item in executed] == [1, 2]
    assert all("error" not in item for item in executed)


def test_execute_providers_first_stops_on_the_first_successful_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_DEMO_USERNAME", "user1")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD", "pass1")
    monkeypatch.setenv("DEMO_DEMO_URL_BASE", "https://shared.example")
    monkeypatch.setenv("DEMO_DEMO_USERNAME_2", "user2")
    monkeypatch.setenv("DEMO_DEMO_PASSWORD_2", "pass2")

    executed, last = _DemoList().execute_providers("login", first=True)
    assert last == "demo"
    assert [item["config_index"] for item in executed] == [1, 2]
    assert "error" in executed[0]
    assert "error" not in executed[1]


def test_env_keys_create_slots_without_declared_config_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BareProvider(ProviderBase):
        name = "bare"
        display_name = "Bare"
        config_prefix = "LIST"

    monkeypatch.setenv("LIST_BARE_TOKEN", "one")
    monkeypatch.setenv("LIST_BARE_TOKEN_2", "two")
    provider = BareProvider(name="bare", display_name="Bare")
    assert provider.get_config_indexes() == [1, 2]
    assert provider.config_count == 2


def test_filter_config_keeps_incremental_keys() -> None:
    provider = DemoProvider(
        name="demo",
        display_name="Demo",
        config={
            "USERNAME": "user1",
            "USERNAME_2": "user2",
            "IGNORED": "nope",
        },
    )
    assert provider.config["USERNAME"] == "user1"
    assert provider.config["USERNAME_2"] == "user2"
    assert "IGNORED" not in provider.config
    assert provider.config_count == 2
