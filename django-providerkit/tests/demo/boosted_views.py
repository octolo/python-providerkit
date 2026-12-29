from django import forms
from django.contrib import messages
from django.urls import reverse
from django_boosted import admin_boost_global_view

from .seed import seed_demo


class InstallDemoForm(forms.Form):
    ready = forms.BooleanField(required=False, widget=forms.HiddenInput, initial=True)


@admin_boost_global_view("adminform", "Install demo", permission="demo.add_country")
def install_demo_view(request, form=None):
    if form is None:
        return {
            "form": InstallDemoForm(),
            "save_buttons": [{"name": "_save", "label": "Install"}],
        }
    summary = seed_demo(base_url=request.build_absolute_uri("/").rstrip("/"))
    messages.success(request, summary)
    return {"redirect_url": reverse("admin:demo_country_changelist")}
