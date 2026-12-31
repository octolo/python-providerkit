"""The screen that shows what replaces the source of a provider."""

from __future__ import annotations

import logging
from pathlib import PurePath
from typing import Any

from django import forms
from django.contrib import messages
from django.contrib.admin.widgets import AdminDateWidget, AdminTextInputWidget
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpRequest
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django_boosted import admin_boost_link, admin_boost_view
from providerkit import FileMeans

from django_providerkit.fallbacks import FallbackFile, deposit_file

logger = logging.getLogger(__name__)


def can_deposit(request: HttpRequest) -> bool:
    return request.user.has_perm("django_providerkit.change_fallbackfile")


def can_see(request: HttpRequest) -> bool:
    return can_deposit(request) or request.user.has_perm(
        "django_providerkit.view_fallbackfile"
    )


def fallback_url(model_admin: Any, request: HttpRequest, name: str) -> str | None:
    """The screen of a provider of the catalog, if it has a fallback to show."""
    from django_providerkit.models import ProviderkitModel

    if not can_see(request):
        return None
    row = ProviderkitModel.objects.filter(name=name).first()
    if row is None or not _means_of(_provider_of(row)):
        return None
    try:
        return reverse(
            "admin:django_providerkit_providerkitmodel_fallback_view",
            args=[name],
            current_app=model_admin.admin_site.name,
        )
    except NoReverseMatch:
        return None


def _provider_of(obj: Any) -> Any:
    """The provider behind a row of the catalog."""
    return getattr(obj, "_provider", None) or obj


def _means_of(provider: Any) -> tuple:
    return tuple(getattr(provider, "fallback_means", ()))


def deposit_form(provider: Any) -> type[forms.Form]:
    """Build the form from the files that the provider accepts."""
    accepted = {m.name: m for m in _means_of(provider) if isinstance(m, FileMeans)}
    extensions = {e for means in accepted.values() for e in means.extensions}
    if any(not means.extensions for means in accepted.values()):
        extensions = set()

    class DepositForm(forms.Form):
        means = forms.ChoiceField(
            label=_("Means"),
            choices=[(name, means.label) for name, means in accepted.items()],
            initial=next(iter(accepted), None),
            widget=forms.HiddenInput if len(accepted) == 1 else forms.Select,
        )
        file = forms.FileField(
            label=_("File"),
            help_text=" ".join(sorted(extensions)),
            widget=forms.FileInput(attrs={"accept": ",".join(sorted(extensions))}),
        )
        day = forms.DateField(
            label=_("Day of the data"),
            initial=timezone.localdate,
            widget=AdminDateWidget,
            help_text=_("The day when the source said so."),
        )
        origin = forms.CharField(
            label=_("Origin"),
            required=False,
            max_length=300,
            widget=AdminTextInputWidget,
            help_text=_("Where the file comes from. Its name if this is empty."),
        )

        def clean(self):
            data = super().clean()
            means, file = accepted.get(data.get("means")), data.get("file")
            if means is None or file is None:
                return data
            if not means.accepts(file.name):
                self.add_error(
                    "file",
                    _("Expected: %(extensions)s.")
                    % {"extensions": ", ".join(means.extensions)},
                )
                return data
            try:
                provider.check_fallback_file(means.name, file)
            except ValueError as error:
                self.add_error(
                    "file",
                    _("The provider cannot use this file: %(error)s")
                    % {"error": error},
                )
            # The check may have read or closed it.
            file.open()
            return data

    return DepositForm


class FallbackAdminMixin:
    """Add a **Fallback** button to the providers that declare one."""

    admin_site: Any
    model: Any

    @admin_boost_link(_("Fallback"))
    def fallback_link(self, request: HttpRequest, obj: Any) -> str | None:
        provider = _provider_of(obj)
        if not _means_of(provider) or not can_see(request):
            return None
        return self._fallback_url(obj)

    def _fallback_url(self, obj: Any) -> str:
        opts = self.model._meta
        return reverse(
            f"admin:{opts.app_label}_{opts.model_name}_fallback_view",
            args=[obj.pk],
            current_app=self.admin_site.name,
        )

    # The provider admin is read-only: the file has permissions of its own.
    @admin_boost_view(
        "adminform",
        _("Fallback"),
        requires_object=True,
        permission=can_see,
        hidden=True,
        template_name="admin/django_providerkit/fallback.html",
    )
    def fallback_view(self, request: HttpRequest, obj: Any, form: Any = None) -> Any:
        if not self.has_view_permission(request, obj):  # type: ignore[attr-defined]
            raise PermissionDenied
        provider = _provider_of(obj)
        if not _means_of(provider):
            raise Http404
        if "download" in request.GET:
            return self._download_fallback(provider, request.GET["download"])
        deposit = can_deposit(request) and any(
            isinstance(means, FileMeans) for means in _means_of(provider)
        )
        if request.method == "POST" and not deposit:
            raise PermissionDenied
        if form is not None:
            data = form.cleaned_data
            deposit_file(
                provider,
                data["means"],
                data["file"],
                (data["origin"] or data["file"].name)[:300],
                data["day"],
            )
            messages.success(request, _("The file is deposited."))
            return {"redirect_url": self._fallback_url(obj)}
        return {
            "form": deposit_form(provider)() if deposit else forms.Form(),
            "means": [self._describe_means(provider, m) for m in _means_of(provider)],
            "has_file_field": True,
            "has_change_permission": deposit,
            "show_save": deposit,
            "save_label": _("Deposit") if deposit else "",
        }

    def _describe_means(self, provider: Any, means: Any) -> dict[str, Any]:
        row = {"means": means, "held": None, "error": "", "deposited": None}
        try:
            row["held"] = provider.describe_fallback(means)
        except Exception as error:
            # A mirror that is down must not hide the other means.
            logger.warning(
                "Fallback %s of %s", means.name, provider.name, exc_info=True
            )
            row["error"] = str(error) or type(error).__name__
        if isinstance(means, FileMeans):
            row["deposited"] = FallbackFile.objects.filter(
                provider=provider.name, means=means.name
            ).first()
        return row

    def _download_fallback(self, provider: Any, name: str) -> FileResponse:
        row = FallbackFile.objects.filter(provider=provider.name, means=name).first()
        if row is None:
            raise Http404
        try:
            file = row.file.storage.open(row.file.name)
        except FileNotFoundError as error:
            raise Http404 from error
        return FileResponse(
            file, as_attachment=True, filename=PurePath(row.file.name).name
        )
