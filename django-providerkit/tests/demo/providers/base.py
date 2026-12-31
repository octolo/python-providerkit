import json
from datetime import date

from providerkit import Fallback, FallbackMeans, FileMeans, ProviderBase


class AlphabetProvider(ProviderBase):
    """Local provider that returns the alphabet of one language."""

    abstract = True
    provider_key = "key"
    _default_services_cfg = {
        "get_alphabet": {
            "label": "Get alphabet",
            "description": "Letters of the language",
            "fields": {
                "letter": {"label": "Letter", "description": "Letter", "format": "str"},
            },
        },
    }

    def get_alphabet(self) -> list[str]:
        raise NotImplementedError

    def get_normalize_letter(self, data: dict) -> str:
        return str(data.get("letter", "")).upper()


class CountriesProvider(ProviderBase):
    """Shared country service. A local provider or a configured API can inherit it."""

    abstract = True
    provider_key = "key"
    fallback_means = (
        FileMeans(
            "export",
            "Countries export",
            "A list of countries, each with its code and its name.",
            extensions=(".json",),
        ),
        FallbackMeans("sample", "Sample", "The countries kept in the test app."),
    )
    _default_services_cfg = {
        "list_countries": {
            "label": "List countries",
            "description": "Countries known to the provider",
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

    def list_countries(self) -> list[dict[str, str]]:
        raise NotImplementedError

    def check_fallback_file(self, name, file) -> None:
        for country in json.load(file):
            if not isinstance(country, dict) or not {"code", "name"} <= set(country):
                raise ValueError("each country needs a code and a name.")

    def describe_fallback(self, means):
        if means.name == "sample":
            return Fallback(None, "The test app", date(2026, 1, 1))
        return super().describe_fallback(means)

    def find_fallback(self, service_name, *args, **kwargs):
        deposited = self.fallback_file("export")
        if deposited is not None:
            with deposited.open() as file:
                return Fallback(json.load(file), deposited.origin, deposited.day)
        return Fallback([{"code": "FR", "name": "France"}], "The test app")

    def get_normalize_code(self, data: dict) -> str:
        return str(data.get("code", "")).upper()
