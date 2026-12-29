"""Create the demo countries, languages, and matching configured APIs."""

from .models import Country, Language
from .sources import DEMO_ALPHABETS, DEMO_COUNTRIES, demo_sources

COUNTRIES = (
    ("FR", "France", "local_countries"),
    ("ES", "Spain", "local_countries"),
    ("JP", "Japan", "local_countries"),
)
LANGUAGES = (
    ("French", "FR", "france_alphabet"),
    ("Spanish", "ES", "spain_alphabet"),
    ("Japanese", "JP", "japan_alphabet"),
)


def seed_demo(
    *, attach_apis: bool = True, base_url: str = "http://127.0.0.1:8000"
) -> str:
    countries = {}
    for code, name, provider in COUNTRIES:
        country, _created = Country.objects.update_or_create(
            code=code, defaults={"name": name, "provider": provider}
        )
        countries[code] = country
    for name, code, provider in LANGUAGES:
        Language.objects.update_or_create(
            name=name,
            country=countries[code],
            defaults={"provider": provider},
        )
    from django.contrib.contenttypes.models import ContentType
    from django_providerkit.sources import ApiSource

    if attach_apis:
        # Django's test client uses the host testserver, which URL fields reject.
        base_url = base_url.replace("://testserver", "://localhost")
        for data in demo_sources(base_url):
            ApiSource.load(data)
        country_type = ContentType.objects.get_for_model(Country)
        language_type = ContentType.objects.get_for_model(Language)
        countries_api = ApiSource.objects.get(code=DEMO_COUNTRIES)
        countries_api.models.add(country_type)
        _account(countries_api, "Default", default=True)
        _account(countries_api, "Second", default=False)
        for code in DEMO_ALPHABETS.values():
            ApiSource.objects.get(code=code).models.add(language_type)
    return "Demo countries, languages, and matching APIs are ready."


def _account(source, name, *, default):
    from django_providerkit.sources import ApiAccount

    ApiAccount.objects.update_or_create(
        source=source,
        name=name,
        defaults={"auth_kind": "none", "auth_name": "", "is_default": default},
    )
