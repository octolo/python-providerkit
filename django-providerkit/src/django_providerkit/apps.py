"""Django ProviderKit application configuration."""

from __future__ import annotations

from typing import Any

from django.apps import AppConfig


def _django_settings_resolver(provider_name: str, key: str) -> Any:
    """Resolve provider config values from Django settings.

    Looks up PROVIDERKIT_PROVIDERS_CONFIG[provider_name][key] in settings.
    """
    from django.conf import settings

    config = getattr(settings, "PROVIDERKIT_PROVIDERS_CONFIG", None)
    if config is None:
        return None
    return config.get(provider_name, {}).get(key)


def _deposited_file(provider: Any, name: str) -> Any:
    """Find the file deposited in the admin for a means of fallback."""
    from django_providerkit.fallbacks import deposited_file

    return deposited_file(provider, name)


class DjangoProviderkitConfig(AppConfig):
    name = "django_providerkit"
    default_auto_field = "django.db.models.BigAutoField"
    verbose_name = "Django ProviderKit"

    def ready(self) -> None:
        from django.db.models.signals import post_migrate
        from providerkit.kit.config import ConfigMixin
        from providerkit.kit.fallback import FallbackMixin

        from django_providerkit.api import attach_api_admin_menu, extend_provider_model

        ConfigMixin.register_config_resolver(_django_settings_resolver)
        FallbackMixin.register_fallback_file_finder(_deposited_file)
        extend_provider_model()
        attach_api_admin_menu()
        post_migrate.connect(
            _create_provider_permissions,
            sender=self,
            dispatch_uid="django_providerkit_permissions",
        )


def _create_provider_permissions(using: str, **kwargs: Any) -> None:
    """Create permissions for the virtual provider models.

    Migrate builds permissions from the migration state. Those models are
    unmanaged and are not in that state, so they are created from the live app.
    """
    from django.apps import apps
    from django.contrib.auth.management import create_permissions

    create_permissions(
        apps.get_app_config("django_providerkit"),
        verbosity=0,
        using=using,
        apps=apps,
    )
