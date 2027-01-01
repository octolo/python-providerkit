# django-providerkit

Django integration for ProviderKit. Provides Django admin integration and utilities for managing providers in Django applications.

## Purpose

Integrate ProviderKit providers into Django applications with Django admin interface and virtual models.

## Installation

```bash
pip install django-providerkit
```

## Quick Start

```python
INSTALLED_APPS = [
    ...
    "django_boosted",
    "django_providerkit",
]
```

## Features

- **Django admin integration**: Display and manage providers in Django admin
- **Virtual models**: Represent providers without database tables using VirtualQuerySet
- **ProviderKit integration**: Use ProviderKit's provider discovery and management
- **Field mapping**: Automatic mapping of ProviderKit fields to Django model fields
- **Configured APIs**: a web API described in the admin appears in **Providers**. A local provider opens read-only. **Add**, or a configured API, opens the editable form.
- **Local providers**: `PROVIDERKIT_PROVIDERS` adds the project's own providers to that same catalog

## Development

```bash
pip install -e ".[test]"
python -m pytest
python manage.py migrate
python manage.py runserver
```

The test project has a demo app with countries and languages. It is a separate Django app, installed next to `django_providerkit`, and it has its own admin section. Local providers (`france_alphabet`, `local_countries`, …) sit in **Providers** next to the builtin loaders. **Install demo** creates the sample rows.

**Install demo** also records configured APIs that return the same countries and alphabets as the local providers. Those APIs declare `list_countries` or `get_alphabet`, so the demo calls the same method on a local provider and on a configured API. Each configured demo API also inherits the same base class as the local provider, including its normalization. Demo countries has two accounts: the second is `demo-countries_2`. **Search** lists those records once a query is given, and can keep the provider filter on a local provider or on a configured API. **Create** writes the chosen country. **Fill** writes every country from the chosen provider.

**Install sample APIs** records public sources. An API can be attached to several models. A model field then offers the APIs attached to that model.

## Configuring an API

The admin describes the address, the accounts, the parameters, the pages, the format, the fields and the license. An API can have several accounts. Each account keeps its own encrypted key. **Try** shows the first answer. **Export** gives the description as JSON, without any key. `python manage.py load_api_source source.json` records it again.

```python
from django_providerkit.sources import ApiSource

source = ApiSource.objects.get(code="my-source")
provider = source.get_provider()
```

`PROVIDERKIT_API_FIELDS`, `PROVIDERKIT_API_SERVICES`, `PROVIDERKIT_API_HOOKS` and `PROVIDERKIT_API_BASES` are chosen by the project. The admin offers those names. A hook or a base class is a registered Python path, not code typed in the admin.

## Files that replace a source

A provider can declare what replaces its source when it cannot be reached (see `fallback_means` in ProviderKit). It then has a **Fallback** button in the admin. The screen shows each means with its origin and its day. It also deposits or replaces the files that the provider accepts, and the provider checks each file first. Its `find_fallback()` gets the file with `self.fallback_file("export")`.

- `python manage.py migrate` creates the table of these files.
- Seeing the screen needs the `view_fallbackfile` or `change_fallbackfile` permission. Depositing a file needs `change_fallbackfile`.
- The files go to the default storage of the project. If the media files are public and these must not be, declare a private storage named `providerkit_fallbacks` in `STORAGES`.

## Translations

The admin texts are in English, with a French translation. Django chooses the language as usual, from `LANGUAGE_CODE` or `LocaleMiddleware`.

After changing a text, update the translation with gettext installed, fill in the new entries of `django.po`, then compile it:

```bash
cd src/django_providerkit
django-admin makemessages -l fr --add-location file --no-wrap --no-obsolete
django-admin compilemessages
```

The labels that come from `providerkit` are listed in `models/define.py`, because that package does not depend on Django. The errors it raises about a description stay in English.

## License

MIT
