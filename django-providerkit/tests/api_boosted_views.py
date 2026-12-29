"""Admin action that installs public APIs in the django-providerkit test project."""

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.urls import reverse
from django_boosted import admin_boost_global_view

from django_providerkit.sources import ApiSource

from .sample_apis import SAMPLE_APIS, SAMPLE_CODES

_BUTTONS = (
    {"name": "_load", "label": "Install", "class": "default"},
    {"name": "_reload", "label": "Reload", "class": "danger"},
)


class InstallSampleApisForm(forms.Form):
    apis = forms.CharField(
        required=False,
        label="APIs",
        help_text=(
            "Install records or updates these public sources. Reload deletes them first. "
            "A source you added yourself is left alone."
        ),
        widget=forms.Textarea(attrs={"rows": 10}),
    )


def install_sample_apis(*, replace: bool) -> str:
    """Create or refresh the sample sources. ``replace`` deletes them first."""
    if replace:
        ApiSource.objects.filter(code__in=SAMPLE_CODES).delete()
    for data in SAMPLE_APIS:
        ApiSource.load(data)
    verb = "Reloaded" if replace else "Installed"
    return f"{verb} {len(SAMPLE_APIS)} sample APIs."


def _form_payload() -> dict:
    form = InstallSampleApisForm(
        initial={
            "apis": "\n".join(
                f"{item['name']}: {item['display_name']}" for item in SAMPLE_APIS
            )
        }
    )
    return {"form": form, "readonly_fields": ["apis"], "save_buttons": list(_BUTTONS)}


@admin_boost_global_view(
    "adminform",
    "Install sample APIs",
    permission="django_providerkit.add_apisource",
)
def install_sample_apis_view(request, form=None):
    if form is None:
        return _form_payload()
    try:
        summary = install_sample_apis(replace="_reload" in request.POST)
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
        return _form_payload()
    from tests.demo.seed import seed_demo

    seed_demo(base_url=request.build_absolute_uri("/").rstrip("/"))
    messages.success(request, summary)
    return {
        "redirect_url": reverse("admin:django_providerkit_providerkitmodel_changelist"),
    }
