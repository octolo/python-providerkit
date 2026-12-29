"""Read and store the same records from a local provider or a configured API."""

from __future__ import annotations

from django_providerkit.fields import ProviderValue

from .models import Country, Language


def provider_for(model, name):
    if not name:
        return None
    return ProviderValue(name, "providerkit", model).get_provider()


def country_records(provider):
    if provider is None or not callable(getattr(provider, "list_countries", None)):
        return []
    return list(provider.list_countries())


def alphabet_letters(provider):
    if provider is None or not callable(getattr(provider, "get_alphabet", None)):
        return []
    return list(provider.get_alphabet())


def country_providers():
    return _providers(Country, offers_countries)


def language_providers():
    return _providers(Language, offers_alphabet)


def offers_countries(provider):
    return callable(getattr(provider, "list_countries", None))


def offers_alphabet(provider):
    return callable(getattr(provider, "get_alphabet", None))


def _providers(model, offered):
    choices = []
    field = model._meta.get_field("provider")
    for value, label in field.get_provider_choices():
        if not value:
            continue
        provider = provider_for(model, value)
        if provider is not None and offered(provider):
            choices.append((value, label))
    return choices


def search_countries(provider_name="", query="", errors=None):
    """Country records from one provider, or from every country provider."""
    return _search(
        Country,
        country_providers(),
        provider_name,
        query,
        country_records,
        _country_matches,
        errors,
    )


def search_letters(provider_name="", query="", errors=None):
    """Letters from one provider, or from every alphabet provider."""
    return _search(
        Language,
        language_providers(),
        provider_name,
        query,
        _letter_rows,
        _letter_matches,
        errors,
    )


def use_country(code, provider_name):
    """Create or update the country returned by this provider."""
    allowed = {value for value, _label in country_providers()}
    if provider_name not in allowed:
        raise ValueError("Choose a country provider.")
    provider = provider_for(Country, provider_name)
    item = next((row for row in country_records(provider) if row["code"] == code), None)
    if item is None:
        raise ValueError("This provider does not list that country.")
    country, _created = Country.objects.update_or_create(
        code=item["code"],
        defaults={"name": item["name"], "provider": provider_name},
    )
    return country


def _letter_rows(provider):
    return [{"letter": letter} for letter in alphabet_letters(provider)]


def _country_matches(item, query):
    return query in item["name"].lower() or query in item["code"].lower()


def _letter_matches(item, query):
    return query in item["letter"].lower()


def _search(model, choices, provider_name, query, reader, matches, errors=None):
    needle = query.strip().lower()
    if not needle:
        return []
    names = [provider_name] if provider_name else [value for value, _label in choices]
    rows = []
    for name in names:
        provider = provider_for(model, name)
        try:
            records = reader(provider)
        except Exception as error:
            if provider_name:
                raise
            if errors is not None:
                errors.append(f"{name}: {error}")
            continue
        for item in records:
            if needle and not matches(item, needle):
                continue
            rows.append({**item, "provider": name})
    return rows


def fill_countries(provider_name):
    provider = provider_for(Country, provider_name)
    records = country_records(provider)
    if not records:
        raise ValueError("This provider does not list countries.")
    created = updated = 0
    for item in records:
        _country, was_created = Country.objects.update_or_create(
            code=item["code"],
            defaults={"name": item["name"], "provider": provider_name},
        )
        if was_created:
            created += 1
        else:
            updated += 1
    return created, updated


def fill_language(language):
    provider = language.provider.get_provider() if language.provider else None
    letters = alphabet_letters(provider)
    if not letters:
        raise ValueError("This provider does not list an alphabet.")
    return letters
