"""Custom fields for django-providerkit."""

from __future__ import annotations

import logging

from django.db import models
from django.forms import Select
from django.utils.translation import gettext_lazy as _

from providerkit.helpers import get_providerkit

logger = logging.getLogger(__name__)


def _provider_config_indexes(provider) -> list[int]:
    getter = getattr(provider, "get_config_indexes", None)
    if callable(getter):
        indexes = getter()
        if indexes:
            return list(indexes)
    return [1]


def _split_provider_choice(value: str) -> tuple[str, int | None]:
    base, separator, suffix = str(value).rpartition("_")
    if separator and base and suffix.isdigit() and int(suffix) >= 2:
        return base, int(suffix)
    return str(value), None


def _bind_provider_config(provider, index: int):
    binder = getattr(provider, "use_config_index", None)
    if callable(binder):
        binder(index)
    return provider


def _resolve_provider(providers, value: str):
    providers = list(providers)
    for provider in providers:
        if value in [provider.name, provider.display_name]:
            return _bind_provider_config(provider, 1)

    base, index = _split_provider_choice(value)
    if index is None:
        return None
    for provider in providers:
        if base not in [provider.name, provider.display_name]:
            continue
        if index in _provider_config_indexes(provider):
            return _bind_provider_config(provider, index)
    return None


class ProviderValue:
    """Wrapper around provider name string that adds _provider attribute."""

    def __init__(self, value: str, package_name: str | None, model=None):
        self._value = value
        self._package_name = package_name
        self._model = model
        self._provider_instance = None

    def __str__(self) -> str:
        return str(self._value)

    def __repr__(self) -> str:
        return repr(self._value)

    def __eq__(self, other) -> bool:
        if isinstance(other, ProviderValue):
            return self._value == other._value
        return self._value == other

    def __hash__(self) -> int:
        return hash(self._value)

    @property
    def _provider(self):
        """Get the provider instance."""
        if self._provider_instance is None:
            try:
                pvk = get_providerkit()
                providers = pvk.get_providers(lib_name=self._package_name)
                if isinstance(providers, dict):
                    providers = list(providers.values())
                else:
                    providers = list(providers)
                from django_providerkit.api import merge_api_providers

                providers = merge_api_providers(
                    providers, self._package_name, model=self._model
                )
                self._provider_instance = _resolve_provider(providers, self._value)
            except Exception:
                logger.exception(
                    "Unable to resolve provider %s for package %s",
                    self._value,
                    self._package_name,
                )
        return self._provider_instance

    def get_provider(self):
        """Return the concrete provider instance, or ``None`` when unresolved.

        Public counterpart of :attr:`_provider`. Prefer this in application
        code that needs the backend implementation.
        """
        return self._provider

    def call_service(self, service_name: str, **kwargs):
        """Call a service on the provider."""
        provider = self.get_provider()
        if provider is None:
            raise LookupError(f"Provider '{self._value}' is not available")
        return provider.call_service_formatted(service_name, **kwargs)


class ProviderDescriptor:
    """Descriptor that wraps field value with ProviderValue."""

    def __init__(self, field, package_name: str | None):
        self.field = field
        self.package_name = package_name

    def __get__(self, instance, _owner=None):
        if instance is None:
            return self
        value = instance.__dict__.get(self.field.attname, None)
        if not value:
            return value
        return ProviderValue(value, self.package_name, self.field.model)

    def __set__(self, instance, value):
        if hasattr(value, "_value"):
            value = value._value
        instance.__dict__[self.field.attname] = value


class ProviderField(models.CharField):
    """
    CharField storing a provider name, with dynamic choices
    loaded from providerkit at form rendering time.
    """

    def __init__(self, package_name: str | None = None, *args, **kwargs):
        self.package_name = package_name

        kwargs.setdefault("max_length", 100)
        kwargs.setdefault("blank", True)
        kwargs.setdefault("verbose_name", _("Provider"))
        kwargs.setdefault("help_text", _("Select a provider"))

        super().__init__(*args, **kwargs)

    def contribute_to_class(self, cls, name, **kwargs):
        """Add custom descriptor to provide _provider access."""
        super().contribute_to_class(cls, name, **kwargs)
        setattr(cls, name, ProviderDescriptor(self, self.package_name))

    def formfield(self, **kwargs):
        """
        Return a form field with dynamically injected choices.
        """
        formfield = super().formfield(**kwargs)

        # Inject dynamic choices at form level (NOT field init)
        choices = self.get_provider_choices()
        formfield.choices = choices
        formfield.widget = Select(choices=choices)

        return formfield

    def get_provider_choices(self):
        """
        Return provider choices as (value, label) tuples.
        Always returns at least the empty choice.
        """
        choices = [("", _("---------"))]

        try:
            pvk = get_providerkit()
            providers = pvk.get_providers(lib_name=self.package_name)

            if isinstance(providers, dict):
                providers = list(providers.values())
            else:
                providers = list(providers)

            from django_providerkit.api import merge_api_providers

            providers = merge_api_providers(
                providers, self.package_name, model=getattr(self, "model", None)
            )

            for provider in providers:
                display_name = getattr(provider, "display_name", None) or provider.name
                choices.append((provider.name, display_name))
                for index in _provider_config_indexes(provider):
                    if index == 1:
                        continue
                    choices.append(
                        (f"{provider.name}_{index}", f"{display_name} {index}")
                    )
        except Exception:
            logger.exception(
                "Unable to load provider choices for package %s",
                self.package_name,
            )

        return choices
