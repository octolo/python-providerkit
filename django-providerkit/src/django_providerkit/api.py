"""Configured APIs in the Django ProviderKit catalog."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop

_configured_codes: ContextVar[frozenset[str] | None] = ContextVar(
    "django_providerkit_configured_codes", default=None
)

API_PROVIDER_FIELDS = {
    "publisher": {
        "label": gettext_noop("Publisher"),
        "description": gettext_noop("Who publishes the API"),
        "format": "str",
    },
    "license": {
        "label": gettext_noop("License"),
        "description": gettext_noop("Conditions for using the data"),
        "format": "str",
    },
    "license_url": {
        "label": gettext_noop("License URL"),
        "description": gettext_noop("Address of the license"),
        "format": "str",
    },
    "citation": {
        "label": gettext_noop("Citation"),
        "description": gettext_noop("Credit to show with the data"),
        "format": "str",
    },
    "site_url": {
        "label": gettext_noop("Site URL"),
        "description": gettext_noop("Where to find the data again"),
        "format": "str",
    },
    "documentation_url": {
        "label": gettext_noop("Documentation URL"),
        "description": gettext_noop("Address of the API documentation"),
        "format": "str",
    },
}


def _load_configured_api_codes() -> frozenset[str]:
    from django.db.utils import OperationalError, ProgrammingError

    from django_providerkit.sources import ApiSource

    try:
        return frozenset(ApiSource.objects.values_list("code", flat=True))
    except (OperationalError, ProgrammingError):
        return frozenset()


def configured_api_codes() -> frozenset[str]:
    """Codes of the configured APIs. A changelist can load them once."""
    cached = _configured_codes.get()
    if cached is not None:
        return cached
    return _load_configured_api_codes()


@contextmanager
def remember_configured_api_codes() -> Iterator[None]:
    token = _configured_codes.set(_load_configured_api_codes())
    try:
        yield
    finally:
        _configured_codes.reset(token)


def api_source_for_provider(name: str) -> Any | None:
    """Return the configured API whose code is ``name``, if any."""
    if not name:
        return None
    from django.db.utils import OperationalError, ProgrammingError

    from django_providerkit.sources import ApiSource

    try:
        return ApiSource.objects.filter(code=name).first()
    except (OperationalError, ProgrammingError):
        return None


def can_add_api_provider(request: Any) -> bool:
    """Return whether the request can add a configured API."""
    from django.contrib import admin

    from django_providerkit.sources import ApiSource

    model_admin = admin.site._registry.get(ApiSource)
    return bool(model_admin and model_admin.has_add_permission(request))


def attach_api_admin_menu() -> None:
    """Open configured APIs from Providers, and keep their own list out of the menu."""
    from django.contrib import admin
    from django.shortcuts import redirect

    from django_providerkit.sources import ApiSource

    ApiSource._meta.verbose_name = _("Provider")
    ApiSource._meta.verbose_name_plural = _("Providers")
    model_admin = admin.site._registry.get(ApiSource)
    if model_admin is None or getattr(model_admin, "_providerkit_changelist", False):
        return

    def changelist_view(request, extra_context=None):
        return redirect("admin:django_providerkit_providerkitmodel_changelist")

    model_admin.changelist_view = changelist_view  # type: ignore[method-assign]
    model_admin._providerkit_changelist = True  # type: ignore[attr-defined]


def extend_provider_model() -> None:
    """Add the API description fields to the provider model."""
    from django_providerkit.models.define import build_model_field
    from django_providerkit.models.provider import ProviderkitModel

    for name, cfg in API_PROVIDER_FIELDS.items():
        if not hasattr(ProviderkitModel, name):
            ProviderkitModel.add_to_class(name, build_model_field(cfg))


def api_providers(
    package_name: str | None = None,
    model: Any | None = None,
) -> list[Any]:
    """Return configured APIs as providers.

    A model receives the APIs attached to it. The providerkit catalog keeps
    every configured API. Another app catalog keeps its package providers.
    """
    from django.db.utils import OperationalError, ProgrammingError

    from django_providerkit.secrets import SecretError
    from django_providerkit.sources import ApiSource

    try:
        sources = ApiSource.objects.all()
        if model is not None:
            from django.contrib.contenttypes.models import ContentType

            sources = sources.filter(models=ContentType.objects.get_for_model(model))
        elif package_name not in (None, "providerkit"):
            return []
        sources = list(sources)
    except (OperationalError, ProgrammingError):
        return []

    providers = []
    for source in sources:
        provider = _provider_from_source(source, SecretError)
        if provider is not None:
            providers.append(provider)
    return providers


def local_providers() -> list[Any]:
    """Return the local providers declared by the Django project."""
    from django.conf import settings
    from providerkit.helpers.load import load_providers_from_config

    config = getattr(settings, "PROVIDERKIT_PROVIDERS", None)
    if not config:
        return []
    return list(load_providers_from_config(config).values())


def merge_local_providers(providers: list[Any], package_name: str | None) -> list[Any]:
    """Append the project's local providers to the providerkit catalog."""
    if package_name not in (None, "providerkit"):
        return providers
    known = {provider.name for provider in providers}
    providers.extend(
        provider for provider in local_providers() if provider.name not in known
    )
    return providers


def merge_api_providers(
    providers: list[Any],
    package_name: str | None,
    model: Any | None = None,
) -> list[Any]:
    """Append local providers and the APIs that belong to this catalog or model."""
    providers = merge_local_providers(providers, package_name)
    known = {provider.name for provider in providers}
    providers.extend(
        provider
        for provider in api_providers(package_name, model=model)
        if provider.name not in known
    )
    return providers


def _provider_from_source(source: Any, secret_error: type[Exception]) -> Any | None:
    try:
        return source.get_provider()
    except secret_error:
        from django.conf import settings

        from django_providerkit.sources import ABOUT, _hooks

        return source.provider_type()(
            name=source.code,
            config=source.get_config(),
            secret="",
            trusted_hosts=frozenset(
                getattr(settings, "PROVIDERKIT_API_TRUSTED_HOSTS", ())
            ),
            hooks=_hooks(),
            **{name: getattr(source, name) for name in ABOUT},
        )
    except Exception:
        return None
