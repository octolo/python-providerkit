"""Django settings for testing django-providerkit."""

import os
from pathlib import Path

try:
    from dotenv import load_dotenv  # type: ignore[import-not-found]

    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)
        print(f"✓ Environment variables loaded from {env_path}")
except ImportError:
    print("⚠️ python-dotenv not installed. Install with: pip install python-dotenv")


def _env(key: str, default: str = "") -> str:
    """Shortcut to fetch environment variables with defaults."""
    return os.getenv(key, default)


BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("SECRET_KEY", "test-secret-key-for-django-providerkit")
DEBUG = True
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_boosted.middleware.CurrentUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(BASE_DIR, "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": "db.sqlite3",
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Django ProviderKit configuration
ROOT_URLCONF = "tests.urls"
INSTALLED_APPS += [
    "django_boosted",
    "django_providerkit",
    "tests.demo",
]

PROVIDERKIT_PROVIDERS = [
    {
        "class": "tests.demo.providers.france.FranceAlphabetProvider",
        "config": {},
    },
    {
        "class": "tests.demo.providers.spain.SpainAlphabetProvider",
        "config": {},
    },
    {
        "class": "tests.demo.providers.japan.JapanAlphabetProvider",
        "config": {},
    },
    {
        "class": "tests.demo.providers.countries.LocalCountriesProvider",
        "config": {},
    },
]

DJANGO_BOOSTED_VIEW_MODULES = [
    "tests.demo.boosted_views",
    "tests.api_boosted_views",
]

PROVIDERKIT_PREFIX = "PROVIDERKIT"
PROVIDERKIT_PROVIDERVIEW = True
PROVIDERKIT_PROVIDERVIEW_AUTH = True
PROVIDERKIT_ADDRESSVIEW = True
PROVIDERKIT_ADDRESSVIEW_AUTH = True

SILENCED_SYSTEM_CHECKS = ["fields.W163"]
PROVIDERKIT_API_TRUSTED_HOSTS = ["127.0.0.1", "localhost"]
PROVIDERKIT_API_SERVICES = {
    "list_countries": {
        "arguments": [],
        "fields": ["code", "name"],
        "result": "records",
    },
    "get_alphabet": {
        "arguments": [],
        "fields": ["letter"],
        "result": "values",
        "value": "letter",
    },
}
PROVIDERKIT_API_HOOKS = {}
PROVIDERKIT_API_BASES = {
    "alphabet": "tests.demo.providers.base.AlphabetProvider",
    "countries": "tests.demo.providers.base.CountriesProvider",
}
PROVIDERKIT_API_FIELDS = {
    "code": "Code",
    "country": "Country",
    "currency": "Currency",
    "day": "Day",
    "letter": "Letter",
    "magnitude": "Magnitude",
    "name": "Name",
    "place": "Place",
    "rate": "Rate",
    "title": "Title",
    "value": "Value",
    "year": "Year",
}
