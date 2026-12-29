import json

import pytest
from providerkit import ProviderBase

from providerkit.api import (
    ApiError,
    ApiProvider,
    Description,
    DescriptionError,
    ForbiddenAddress,
    provider_class,
)

COUNTRIES = {
    "list_countries": {
        "fields": {"code": {"path": "code"}, "name": {"path": "name"}},
        "result": "records",
    }
}
ALPHABET = {
    "get_alphabet": {
        "fields": {"letter": {"path": "letter"}},
        "result": "values",
        "value": "letter",
    }
}


def test_a_service_returns_the_same_records_as_the_mapping(api):
    api.answers["/data"] = json.dumps([{"code": "FR", "name": "France"}])
    provider = api.provider(services=COUNTRIES)
    assert provider.list_countries() == [{"code": "FR", "name": "France"}]
    assert provider.call_service("list_countries") == [{"code": "FR", "name": "France"}]
    assert provider.is_service_implemented("list_countries")


def test_a_service_can_return_the_values_of_one_field(api):
    api.answers["/data"] = json.dumps([{"letter": "A"}, {"letter": "É"}])
    provider = api.provider(services=ALPHABET)
    assert provider.get_alphabet() == ["A", "É"]


def test_a_service_can_return_one_record(api):
    api.answers["/data"] = json.dumps([{"code": "FR", "name": "France"}])
    provider = api.provider(
        services={
            "one_country": {
                "fields": {"code": {"path": "code"}, "name": {"path": "name"}},
                "result": "one",
            }
        }
    )
    assert provider.one_country() == {"code": "FR", "name": "France"}


def test_a_query_argument_becomes_a_parameter(api):
    api.answers["/data"] = lambda request: (
        200,
        {},
        json.dumps(
            [{"code": "ES", "name": "Spain"}]
            if request.query.get("q") == "spain"
            else []
        ),
    )
    provider = api.provider(
        services={
            "search_countries": {
                "arguments": [{"name": "query", "place": "param", "target": "q"}],
                "fields": {"code": {"path": "code"}, "name": {"path": "name"}},
            }
        }
    )
    assert provider.search_countries("spain") == [{"code": "ES", "name": "Spain"}]
    assert api.requests[0].query["q"] == "spain"


def test_a_path_argument_stays_on_the_same_site(api):
    api.answers["/countries/ES"] = json.dumps([{"code": "ES", "name": "Spain"}])
    provider = api.provider(
        "/countries",
        services={
            "country": {
                "url": api.url + "/countries/{code}",
                "arguments": [{"name": "code", "place": "path"}],
                "fields": {"code": {"path": "code"}, "name": {"path": "name"}},
                "result": "one",
            }
        },
    )
    assert provider.country("ES") == {"code": "ES", "name": "Spain"}
    assert api.requests[0].path == "/countries/ES"


def test_a_path_argument_cannot_leave_the_site(api):
    api.answers["/countries/https%3A%2F%2Felsewhere.example%2F"] = json.dumps(
        [{"code": "X"}]
    )
    provider = api.provider(
        services={
            "country": {
                "url": api.url + "/countries/{code}",
                "arguments": [{"name": "code", "place": "path"}],
                "fields": {"code": {"path": "code"}},
            }
        }
    )
    assert provider.country("https://elsewhere.example/") == [{"code": "X"}]
    assert api.requests[0].path == "/countries/https%3A%2F%2Felsewhere.example%2F"


def test_an_unknown_placeholder_is_refused(api):
    with pytest.raises(DescriptionError, match="unknown argument"):
        api.provider(
            services={
                "country": {
                    "url": api.url + "/countries/{code}",
                    "fields": {"code": {"path": "code"}},
                }
            }
        )


def test_the_final_address_is_still_checked(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    provider = ApiProvider(
        name="test",
        display_name="Test",
        config={
            "url": "https://127.0.0.1/countries",
            "services": {
                "country": {
                    "url": "https://127.0.0.1/countries/{code}",
                    "arguments": [{"name": "code", "place": "path"}],
                    "fields": {"code": {"path": "code"}},
                }
            },
        },
    )
    with pytest.raises(ForbiddenAddress):
        provider.country("FR")


def test_a_hook_replaces_the_mapping(api):
    def alphabet(provider, service, **arguments):
        assert service == "get_alphabet"
        assert arguments == {}
        return ["A", "B"]

    provider = ApiProvider(
        name="test",
        display_name="Test",
        config={
            "url": api.url + "/data",
            "services": {
                "get_alphabet": {
                    "hook": "local_alphabet",
                    "result": "values",
                    "value": "letter",
                    "fields": {"letter": {"path": "letter"}},
                }
            },
        },
        hooks={"local_alphabet": alphabet},
        trusted_hosts=frozenset({"127.0.0.1"}),
    )
    assert provider.get_alphabet() == ["A", "B"]
    assert not api.requests


def test_a_missing_hook_is_an_error(api):
    provider = api.provider(services={"get_alphabet": {"hook": "local_alphabet"}})
    with pytest.raises(ApiError, match="not registered"):
        provider.get_alphabet()


def test_a_description_without_services_still_loads():
    api = Description.load({"url": "https://example.org/data"})
    assert api.services == {}


class CountryBase(ProviderBase):
    """Normalizes a country the same way for every source."""

    name = "country_base"
    display_name = "Country base"
    provider_key = "key"
    config_keys = ["API_KEY"]
    _default_services_cfg = {
        "list_countries": {
            "label": "List countries",
            "description": "Countries",
            "fields": {
                "code": {
                    "label": "Code",
                    "description": "Country code",
                    "format": "str",
                },
                "name": {
                    "label": "Name",
                    "description": "Country name",
                    "format": "str",
                },
            },
        },
    }

    def get_normalize_code(self, data):
        return str(data.get("code", "")).upper()


def test_a_configured_provider_can_inherit_a_base_class(api):
    api.answers["/data"] = json.dumps([{"code": "fr", "name": "France"}])
    provider = provider_class(CountryBase)(
        name="test",
        display_name="Test",
        config={"url": api.url + "/data", "services": COUNTRIES},
        trusted_hosts=frozenset({"127.0.0.1"}),
    )
    assert isinstance(provider, CountryBase)
    assert isinstance(provider, ApiProvider)
    assert provider.list_countries() == [{"code": "fr", "name": "France"}]
    assert "sample" in provider.services_cfg
    assert provider.services_cfg["list_countries"]["fields"]["code"]["label"] == "Code"
    normalized = provider.normalize(
        provider.list_countries()[0], provider.services_cfg["list_countries"]
    )
    assert normalized["code"] == "FR"
    assert normalized["name"] == "France"


def test_a_base_that_is_not_a_provider_is_refused():
    with pytest.raises(TypeError, match="ProviderKit provider"):
        provider_class(dict)


def test_a_service_cannot_replace_a_provider_method():
    with pytest.raises(DescriptionError, match="already a method"):
        ApiProvider(
            config={
                "url": "https://example.org/data",
                "services": {"run_service": {"result": "records"}},
            }
        )


def test_source_parameters_stay_when_a_service_is_bound(api):
    api.answers["/data"] = lambda request: (
        200,
        {},
        json.dumps([{"code": "FR", "name": "France"}])
        if request.query.get("format") == "json"
        else "not json",
    )
    provider = api.provider(params={"format": "json"}, services=COUNTRIES)
    assert provider.list_countries() == [{"code": "FR", "name": "France"}]
    assert api.requests[0].query["format"] == "json"


def test_an_empty_answer_is_an_empty_result(api):
    api.answers["/data"] = "[]"
    provider = api.provider(
        services={
            "list_countries": {
                "fields": {"code": {"path": "code"}, "name": {"path": "name"}},
            },
            "one_country": {
                "fields": {"code": {"path": "code"}},
                "result": "one",
            },
        }
    )
    assert provider.list_countries() == []
    assert provider.one_country() is None


def test_a_url_only_provider_is_ready():
    provider = ApiProvider(config={"url": "https://example.org/data"})
    assert provider.is_config_ready()


def test_configure_forgets_the_previous_result(api):
    api.answers["/data"] = json.dumps([{"code": "FR", "name": "France"}])
    api.answers["/other"] = json.dumps([{"code": "DE", "name": "Germany"}])
    provider = api.provider(services=COUNTRIES)
    assert provider.call_service("list_countries")[0]["code"] == "FR"
    provider.configure({"url": api.url + "/other"})
    assert provider.call_service("list_countries")[0]["code"] == "DE"


def test_loader_options_are_not_service_arguments(api):
    api.answers["/data"] = json.dumps([{"code": "FR", "name": "France"}])
    provider = api.provider(services=COUNTRIES)
    assert provider.call_service("list_countries", config={"url": "ignored"}) == [
        {"code": "FR", "name": "France"}
    ]


def test_an_unknown_service_argument_is_refused(api):
    api.answers["/data"] = json.dumps([{"code": "FR", "name": "France"}])
    provider = api.provider(services=COUNTRIES)
    with pytest.raises(DescriptionError, match="unknown argument"):
        provider.list_countries(qurey="spain")
