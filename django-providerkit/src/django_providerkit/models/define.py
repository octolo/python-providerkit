from typing import Any

from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop
from django.utils.text import format_lazy
from providerkit.kit import FIELDS_PROVIDER_BASE
from providerkit.kit.config import FIELDS_CONFIG_BASE
from providerkit.kit.package import FIELDS_PACKAGE_BASE
from providerkit.kit.service import FIELDS_SERVICE_BASE
from clicommands.utils import snake_to_camel
from virtualqueryset.models import VirtualModel

from django_providerkit import fields_associations
from django_providerkit.managers import BaseProviderManager

FIELDS_PROVIDERKIT = {
    **FIELDS_PROVIDER_BASE,
    **FIELDS_CONFIG_BASE,
    **FIELDS_PACKAGE_BASE,
    **FIELDS_SERVICE_BASE,
}

#: The labels of ``providerkit``, which does not depend on Django. They are repeated here for
#: ``makemessages``, which only finds texts written out in this package.
PROVIDERKIT_TEXTS = (
    gettext_noop("Name"),
    gettext_noop("Provider name"),
    gettext_noop("Display Name"),
    gettext_noop("Provider display name"),
    gettext_noop("Description"),
    gettext_noop("Provider description"),
    gettext_noop("Priority"),
    gettext_noop("Provider priority"),
    gettext_noop("Config status"),
    gettext_noop("Config prefix"),
    gettext_noop("Config keys"),
    gettext_noop("Missing config keys"),
    gettext_noop("Is config ready"),
    gettext_noop("Config count"),
    gettext_noop("Number of configurations"),
    gettext_noop("Package status"),
    gettext_noop("Required packages"),
    gettext_noop("Missing packages"),
    gettext_noop("Are packages installed"),
    gettext_noop("Service status"),
    gettext_noop("Missing services"),
    gettext_noop("Services"),
    gettext_noop("Are services implemented"),
    gettext_noop("Service name"),
    gettext_noop("Service fields"),
    gettext_noop("Service description"),
)


class ServiceProviderModel(VirtualModel):
    objects = BaseProviderManager()

    class Meta:
        managed = False
        abstract = True


def build_model_field(cfg: dict, *, primary_key: bool = False):
    """Build a Django model field from ProviderKit field metadata."""
    field_format = cfg["format"]
    field_cls = fields_associations[field_format]
    kwargs: dict[str, Any] = {
        "verbose_name": _(cfg["label"]),
        "help_text": _(cfg["description"]),
    }

    if primary_key:
        kwargs["primary_key"] = True

    if field_format == "str":
        kwargs["max_length"] = 255
        if not primary_key:
            kwargs["blank"] = True
            kwargs["default"] = ""
    elif field_format == "text":
        if not primary_key:
            kwargs["blank"] = True
            kwargs["default"] = ""
    elif field_format == "float":
        kwargs["null"] = True
        kwargs["blank"] = True

    return field_cls(**kwargs)


def create_service_provider_model(name, fields, app_label, field_id):
    """Create a service provider model."""
    attrs = {
        "__module__": __name__,
        "Meta": type("Meta", (), {"app_label": app_label, "managed": False}),
    }

    fields_to_add = {
        field: build_model_field(cfg, primary_key=field == field_id)
        for field, cfg in fields.items()
    }

    attrs.update(fields_to_add)
    model_name = snake_to_camel(name) + "ServiceProviderModel"

    return type(model_name, (ServiceProviderModel,), attrs)


def define_provider_fields(primary_key="id", add_fields=None):
    """Decorator to automatically add provider fields to a model."""

    def decorator(cls):
        for field, value in FIELDS_PROVIDERKIT.items():
            if field == primary_key:
                continue
            db_field = build_model_field(value)
            cls.add_to_class(field, db_field)

        @property
        def _provider(self):
            """Get the original provider from the manager."""
            if hasattr(self.__class__.objects, "_providers_by_name"):
                return self.__class__.objects._providers_by_name.get(self.name)
            return None

        cls.add_to_class("_provider", _provider)

        def get_provider(self):
            """Return the concrete provider instance, or ``None`` when unresolved.

            Public counterpart of :attr:`_provider`. Prefer this in application
            code that needs the backend implementation.
            """
            return self._provider

        cls.add_to_class("get_provider", get_provider)

        @property
        def costs_services(self):
            """Get costs for all services."""
            provider = self.get_provider() or self
            if hasattr(provider, "get_costs_services"):
                return provider.get_costs_services()
            return {}

        cls.add_to_class("costs_services", costs_services)

        if add_fields:
            for field, value in add_fields.items():
                db_field = build_model_field(value)
                cls.add_to_class(field, db_field)

        return cls

    return decorator


class ServiceProperty:
    """Property descriptor with admin attributes."""

    def __init__(self, func, short_description: Any, boolean: bool = False):
        self.func = func
        self.short_description = short_description
        self.boolean = boolean

    def __get__(self, obj, _objtype=None):
        if obj is None:
            return self
        return self.func(obj)


def define_service_fields(services: list[str]):
    """Decorator to automatically add service fields to a model."""

    def decorator(cls):
        fields_service = []
        fields_cost = []
        for service in services:

            def make_has_service(svc: str):
                def has_service(self):
                    provider = self.get_provider() or self
                    return hasattr(provider, svc) and callable(getattr(provider, svc))

                return ServiceProperty(
                    has_service, format_lazy(_("Has {}"), svc), boolean=True
                )

            def make_cost_service(svc: str):
                def cost_service(self):
                    provider = self.get_provider() or self
                    if hasattr(provider, "get_cost"):
                        cost = provider.get_cost(svc)
                        if cost in (None, 0, "free"):
                            return "-"
                        try:
                            return f"${float(cost):.5f}"
                        except (TypeError, ValueError):
                            return str(cost)
                    return "-"

                return ServiceProperty(cost_service, format_lazy(_("Cost {}"), svc))

            fields_service.append(f"has_{service}")
            cls.add_to_class(f"has_{service}", make_has_service(service))

            fields_cost.append(f"{service}_cost")
            cls.add_to_class(f"{service}_cost", make_cost_service(service))

        cls.add_to_class("has_service_fields", fields_service)
        cls.add_to_class("cost_service_fields", fields_cost)
        return cls

    return decorator


def define_fields_from_config(fields_config: dict, primary_key: str | None = None):
    """Decorator to automatically add fields to a model from a fields configuration."""

    def decorator(cls):
        for field, value in fields_config.items():
            if field == primary_key:
                continue

            db_field = build_model_field(value)
            cls.add_to_class(field, db_field)

        return cls

    return decorator
