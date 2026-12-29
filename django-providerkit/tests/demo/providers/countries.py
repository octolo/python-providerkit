from .base import CountriesProvider

COUNTRIES = (
    {"code": "FR", "name": "France"},
    {"code": "ES", "name": "Spain"},
    {"code": "JP", "name": "Japan"},
)


class LocalCountriesProvider(CountriesProvider):
    """Local provider that lists countries without calling a remote API."""

    name = "local_countries"
    display_name = "Local countries"
    description = "Countries kept in the test app"

    _default_services_cfg = {
        "list_countries": {
            "label": "List countries",
            "description": "Countries known locally",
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
        return [dict(country) for country in COUNTRIES]
