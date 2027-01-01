from typing import Any

from django.contrib import admin
from django.http import HttpRequest, HttpResponseBase
from django.shortcuts import redirect
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django_boosted import AdminBoostModel, admin_boost_link, admin_boost_view
from providerkit.kit import FIELDS_PROVIDER_BASE
from providerkit.kit.config import FIELDS_CONFIG_BASE
from providerkit.kit.package import FIELDS_PACKAGE_BASE
from providerkit.kit.service import FIELDS_SERVICE_BASE

from django_providerkit.models.service import ProviderServiceModel

from .fallback import FallbackAdminMixin

FIELDS_PROVIDERKIT = {
    **FIELDS_PROVIDER_BASE,
    **FIELDS_CONFIG_BASE,
    **FIELDS_PACKAGE_BASE,
    **FIELDS_SERVICE_BASE,
}


class BaseProviderAdminFilters(admin.SimpleListFilter):
    """Filter for base provider model."""

    title = _("Base provider")
    parameter_name = "base_provider"
    field: str | None = None

    def lookups(self, request, model_admin):  # noqa: ARG002
        return (
            ("1", _("Yes")),
            ("0", _("No")),
        )

    def queryset(self, request, queryset):  # noqa: ARG002
        if self.field and self.value():
            filter_value = self.value() == "1"
            return queryset.filter(**{self.field: filter_value})
        return queryset


class PackagesInstalledFilter(BaseProviderAdminFilters):
    """Filter for packages installed status using pkg alias."""

    title = _("Packages installed")
    parameter_name = "pkg"
    field = "are_packages_installed"


class ServicesImplementedFilter(BaseProviderAdminFilters):
    """Filter for services implemented status using svc alias."""

    title = _("Services implemented")
    parameter_name = "svc"
    field = "are_services_implemented"


class ConfigReadyFilter(BaseProviderAdminFilters):
    """Filter for config ready status using cfg alias."""

    title = _("Config ready")
    parameter_name = "cfg"
    field = "is_config_ready"


class OriginFilter(admin.SimpleListFilter):
    """Filter providers by configured API or local origin."""

    title = _("Origin")
    parameter_name = "origin"

    def lookups(self, request, model_admin):  # noqa: ARG002
        return (
            ("api", _("Configured API")),
            ("local", _("Local")),
        )

    def queryset(self, request, queryset):  # noqa: ARG002
        from django_providerkit.api import api_providers

        if self.value() not in {"api", "local"}:
            return queryset
        codes = [provider.name for provider in api_providers()]
        if self.value() == "api":
            return queryset.filter(name__in=codes)
        return queryset.exclude(name__in=codes)


class BaseProviderAdmin(FallbackAdminMixin, AdminBoostModel):
    """Admin for provider model."""

    list_display = [
        "admin_display_name",
        "provider_origin_display",
        "config_status_display",
        "config_count",
        "package_status_display",
        "service_status_display",
    ]
    search_fields = tuple(FIELDS_PROVIDER_BASE.keys())
    readonly_fields = tuple(FIELDS_PROVIDERKIT.keys())
    fieldsets = [
        (None, {"fields": tuple(FIELDS_PROVIDER_BASE.keys())}),
    ]
    list_filter = [
        OriginFilter,
        PackagesInstalledFilter,
        ServicesImplementedFilter,
        ConfigReadyFilter,
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.generate_fields_costs_and_services()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def _make_cost_and_service_display(self, service_name: str):
        """Create an admin method to display the cost of a service."""
        cost_field = f"{service_name}_cost"

        def cost_and_service_display(self, obj):
            has = getattr(obj, f"has_{service_name}", False)
            cost = getattr(obj, cost_field, _("N/A or Free"))
            icon_html = self.boolean_icon_html(has)
            return self.format_with_help_text(icon_html, cost)

        cost_and_service_display.short_description = service_name  # type: ignore[attr-defined]
        return cost_and_service_display

    def generate_fields_costs_and_services(self):
        services_fields = getattr(self.model, "has_service_fields", [])
        for field in services_fields:
            service_name = field.replace("has_", "")
            field_name = f"status_{service_name}"
            setattr(
                self.__class__,
                field_name,
                self._make_cost_and_service_display(service_name),
            )

    def get_fields_costs_and_services(self):
        services_fields = getattr(self.model, "has_service_fields", [])
        return [f"status_{f.replace('has_', '')}" for f in services_fields]

    def boolean_icon_html(self, value):
        """Return the HTML image (admin icon) for a boolean value."""
        is_ok = value == "✓" if isinstance(value, str) else bool(value)
        icon = "icon-yes.svg" if is_ok else "icon-no.svg"
        return format_html(
            '<img src="{}" alt="{}">',
            static(f"admin/img/{icon}"),
            _("Yes") if is_ok else _("No"),
        )

    def _status_display(self, obj, attr_name: str):
        """Display the boolean icon + label when status is not OK."""
        provider = getattr(obj, "_provider", None) or obj
        status_str = getattr(provider, attr_name)
        status_ok = status_str == "✓"
        icon_html = self.boolean_icon_html(status_ok)
        if status_ok:
            return icon_html
        label_html = self.format_label(status_str, size="small", label_type="secondary")
        return format_html("{} {}", icon_html, label_html)

    def config_status_display(self, obj):
        return self._status_display(obj, "config_status_str")

    config_status_display.short_description = _("Config status")  # type: ignore[attr-defined]

    def package_status_display(self, obj):
        return self._status_display(obj, "package_status_str")

    package_status_display.short_description = _("Package status")  # type: ignore[attr-defined]

    def service_status_display(self, obj):
        return self._status_display(obj, "service_status_str")

    service_status_display.short_description = _("Service status")  # type: ignore[attr-defined]

    def admin_display_name(self, obj):
        return self.format_with_help_text(obj.display_name, obj.description)

    def changelist_view(
        self,
        request: HttpRequest,
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponseBase:
        from django_providerkit.api import remember_configured_api_codes

        with remember_configured_api_codes():
            response = super().changelist_view(request, extra_context)
            # TemplateResponse renders after the view returns.
            if hasattr(response, "render") and not response.is_rendered:
                response.render()
            return response

    def provider_origin_display(self, obj):
        from django_providerkit.api import configured_api_codes

        if obj.name in configured_api_codes():
            return self.format_label(_("Configured API"), "info", size="small")
        return self.format_label(_("Local"), "secondary", size="small")

    provider_origin_display.short_description = _("Origin")  # type: ignore[attr-defined]

    def change_fieldsets(self):
        self.add_to_fieldset(_("Config"), list(FIELDS_CONFIG_BASE.keys()))
        self.add_to_fieldset(_("Packages"), list(FIELDS_PACKAGE_BASE.keys()))
        self.add_to_fieldset(_("Services"), list(FIELDS_SERVICE_BASE.keys()))

    def get_fieldsets(self, request, obj=None):
        from django_providerkit.api import API_PROVIDER_FIELDS

        fieldsets = list(super().get_fieldsets(request, obj))
        fieldsets.append((_("API"), {"fields": tuple(API_PROVIDER_FIELDS)}))
        return fieldsets

    def get_readonly_fields(self, request, obj=None):
        from django_providerkit.api import API_PROVIDER_FIELDS

        fields = list(super().get_readonly_fields(request, obj))
        fields.extend(API_PROVIDER_FIELDS)
        return fields

    @admin_boost_view("list", _("Costs"))
    def costs_list(self, request):
        return {
            "title": _("Costs"),
            "queryset": self.get_queryset(request),
            "list_display": [
                "admin_display_name",
                *self.get_fields_costs_and_services(),
            ],
            "search_fields": ["name", "display_name", "description"],
        }


def _without_result_links(view):
    """Keep rows from linking to the parent provider change page.

    A boosted list builds its ChangeList on the host model. Service rows would
    otherwise open a provider that does not exist.
    """

    def wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        response = view(request, *args, **kwargs)
        context = getattr(response, "context_data", None)
        changelist = context.get("cl") if isinstance(context, dict) else None
        if changelist is not None:
            changelist.list_display_links = None
        return response

    wrapped._admin_boost_config = view._admin_boost_config  # type: ignore[attr-defined]
    return wrapped


class ProviderkitAdmin(BaseProviderAdmin):
    """Providers admin, with the provider services catalog as a list subview."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.services_list = _without_result_links(self.services_list)

    def has_add_permission(self, request: HttpRequest) -> bool:
        from django_providerkit.api import can_add_api_provider

        return can_add_api_provider(request)

    def add_view(
        self,
        request: HttpRequest,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponseBase:
        if self.has_add_permission(request):
            return redirect("admin:django_providerkit_apisource_add")
        return super().add_view(request, form_url, extra_context)

    def change_view(
        self,
        request: HttpRequest,
        object_id: str,
        form_url: str = "",
        extra_context: dict[str, Any] | None = None,
    ) -> HttpResponseBase:
        from django_providerkit.api import api_source_for_provider

        source = api_source_for_provider(object_id)
        if source is not None:
            return redirect(
                "admin:django_providerkit_apisource_change",
                source.pk,
            )
        return super().change_view(request, object_id, form_url, extra_context)

    @admin_boost_link(
        _("Add from a description"), permission="add", requires_object=False
    )
    def add_from_description_link(self, request: HttpRequest) -> str | None:
        from django_providerkit.api import can_add_api_provider

        if not can_add_api_provider(request):
            return None
        return reverse("admin:django_providerkit_apisource_load_view")

    def service_name_display(self, obj: ProviderServiceModel) -> str:
        url = reverse(
            "admin:django_providerkit_providerservicemodel_change",
            args=[obj.pk],
            current_app=self.admin_site.name,
        )
        return format_html('<a href="{}">{}</a>', url, obj.name)

    service_name_display.short_description = _("Name")  # type: ignore[attr-defined]

    def fields_count_display(self, obj: ProviderServiceModel) -> int | str:
        return (
            len(obj.fields) if isinstance(getattr(obj, "fields", None), dict) else "-"
        )

    fields_count_display.short_description = _("Fields")  # type: ignore[attr-defined]

    @admin_boost_view("list", _("Services"))
    def services_list(self, request: HttpRequest) -> dict[str, Any]:
        """List provider services from the providers admin."""
        queryset = ProviderServiceModel.objects.all().order_by("name")
        query = request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(name__icontains=query)
        return {
            "title": _("Provider Services"),
            "queryset": queryset,
            "list_display": [
                "service_name_display",
                "description",
                "fields_count_display",
            ],
            "search_fields": ["name"],
        }
