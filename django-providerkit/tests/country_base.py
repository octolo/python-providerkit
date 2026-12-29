from providerkit import ProviderBase


class CountryBase(ProviderBase):
    name = "country_base"
    display_name = "Country base"
    provider_key = "key"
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
            },
        },
    }

    def get_normalize_code(self, data):
        return str(data.get("code", "")).upper()
