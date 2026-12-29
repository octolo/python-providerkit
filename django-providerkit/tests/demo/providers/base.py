from providerkit import ProviderBase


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

    def get_normalize_code(self, data: dict) -> str:
        return str(data.get("code", "")).upper()
