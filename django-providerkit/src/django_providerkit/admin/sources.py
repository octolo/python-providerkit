from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.urls import reverse
from django_boosted import AdminBoostModel, admin_boost_link, admin_boost_view
from providerkit.api import ApiError, DescriptionError, Problem, ReadError
from virtualqueryset import VirtualQuerySet

from django_providerkit.sources import (
    ApiAccount,
    ApiField,
    ApiParameter,
    ApiRule,
    ApiService,
    ApiServiceArgument,
    ApiServiceField,
    ApiServiceParameter,
    ApiServiceRule,
    ApiSource,
)
from django_providerkit.secrets import SecretError, decrypt

from .fallback import fallback_url

_TRIAL_ERRORS = (ApiError, DescriptionError, ReadError, SecretError)


def _trial_row(pk, **attrs):
    row = ApiSource()
    row.pk = pk
    for name, value in attrs.items():
        setattr(row, name, value)
    return row


def _trial_list(rows, list_display, title):
    return {
        "title": title,
        "queryset": VirtualQuerySet(model=ApiSource, data=rows),
        "list_display": list_display,
        "list_display_links": (),
        "list_per_page": 100,
        "show_full_result_count": False,
    }


def _without_result_links(view):
    """Keep trial rows from linking to an API that does not exist."""

    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        context = getattr(response, "context_data", None)
        changelist = context.get("cl") if isinstance(context, dict) else None
        if changelist is not None:
            changelist.list_display_links = None
        return response

    wrapped._admin_boost_config = view._admin_boost_config
    return wrapped


def _trial_column(name):
    def display(obj):
        value = obj.trial_values.get(name)
        return "—" if value is None else value

    display.short_description = name
    display.__name__ = f"trial_{name}"
    return display


class ApiAccountForm(forms.ModelForm):
    secret = forms.CharField(
        label=_("Key"),
        required=False,
        strip=True,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    forget_secret = forms.BooleanField(label=_("Forget the key"), required=False)

    class Meta:
        model = ApiAccount
        fields = ["name", "auth_kind", "auth_name", "is_default"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "secret" in self.fields:  # Not for someone who can only look.
            self.fields["secret"].help_text = (
                _("A key is recorded. It is never shown: leave this empty to keep it.")
                if self.instance.has_secret
                else _(
                    "Kept encrypted and never shown again. For a user name and a password, "
                    "type name:password."
                )
            )

    def clean(self):
        data = super().clean()
        typed, forgotten = data.get("secret"), data.get("forget_secret")
        if typed and data.get("auth_kind") == ApiSource.Authentication.NONE:
            self.add_error("auth_kind", _("Choose how to send the key."))
        url = self._source_url()
        if self.instance.has_secret and url and not typed and not forgotten:
            try:
                decrypt(self.instance.encrypted_secret, url)
            except SecretError as error:
                self.add_error("secret", str(error))
        return data

    def _source_url(self):
        request = getattr(self, "request", None)
        if request is not None and request.method == "POST" and request.POST.get("url"):
            return request.POST["url"]
        if self.instance.source_id:
            return self.instance.source.url
        return ""

    def save(self, commit=True):
        account = super().save(commit=False)
        if self.cleaned_data.get("secret"):
            account.set_secret(self.cleaned_data["secret"])
        elif self.cleaned_data.get("forget_secret"):
            account.set_secret("")
        if commit:
            account.save()
        return account


class ApiFieldForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        names = getattr(settings, "PROVIDERKIT_API_FIELDS", None)
        if names and "name" in self.fields:
            present = self.instance.name
            others = [(present, present)] if present and present not in names else []
            self.fields["name"] = forms.ChoiceField(
                choices=[("", "---"), *names.items(), *others]
            )


class AccountInline(admin.StackedInline):
    model = ApiAccount
    form = ApiAccountForm
    fields = ["name", "auth_kind", "auth_name", "secret", "forget_secret", "is_default"]
    extra = 0

    def get_formset(self, request, obj=None, **kwargs):
        formset = super().get_formset(request, obj, **kwargs)

        class RequestFormSet(formset):
            def _construct_form(self, index, **form_kwargs):
                form = super()._construct_form(index, **form_kwargs)
                form.request = request
                return form

        return RequestFormSet


class ParameterInline(admin.TabularInline):
    model = ApiParameter
    fields = ["kind", "name", "value"]
    extra = 0


class FieldInline(admin.TabularInline):
    model = ApiField
    form = ApiFieldForm
    fields = [
        "name", "path", "constant", "type", "choices", "date_format", "decimal_mark",
        "multiplier", "decimals", "required",
    ]  # fmt: skip
    extra = 0
    formfield_overrides = {
        ApiField._meta.get_field("choices").__class__: {
            "widget": forms.Textarea(attrs={"rows": 2, "cols": 24})
        }
    }


class RuleInline(admin.TabularInline):
    model = ApiRule
    fields = ["path", "test", "value", "otherwise"]
    extra = 0


class ServiceForm(forms.ModelForm):
    class Meta:
        model = ApiService
        fields = ["name", "url", "result", "value", "hook"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        catalog = getattr(settings, "PROVIDERKIT_API_SERVICES", None)
        if catalog and "name" in self.fields:
            self.fields["name"] = forms.ChoiceField(
                choices=[("", "---"), *((name, name) for name in catalog)]
            )
        hooks = getattr(settings, "PROVIDERKIT_API_HOOKS", None)
        if hooks is not None and "hook" in self.fields:
            self.fields["hook"] = forms.ChoiceField(
                required=False,
                choices=[("", "---"), *((name, name) for name in hooks)],
            )


class ServiceInline(admin.TabularInline):
    model = ApiService
    form = ServiceForm
    fields = ["name", "url", "result", "value", "hook"]
    extra = 0
    show_change_link = True


class ServiceArgumentInline(admin.TabularInline):
    model = ApiServiceArgument
    fields = ["name", "place", "target"]
    extra = 0


class ServiceParameterInline(admin.TabularInline):
    model = ApiServiceParameter
    fields = ["kind", "name", "value"]
    extra = 0


class ServiceFieldInline(admin.TabularInline):
    model = ApiServiceField
    form = ApiFieldForm
    fields = [
        "name", "path", "constant", "type", "choices", "date_format", "decimal_mark",
        "multiplier", "decimals", "required",
    ]  # fmt: skip
    extra = 0


class ServiceRuleInline(admin.TabularInline):
    model = ApiServiceRule
    fields = ["path", "test", "value", "otherwise"]
    extra = 0


class DescriptionForm(forms.Form):
    description = forms.JSONField(
        widget=forms.Textarea(attrs={"rows": 24, "cols": 100}),
        help_text=_(
            "What “Export” gives. A source with the same name is replaced and keeps its accounts."
        ),
    )


class DescriptionAdmin(AdminBoostModel):
    """Show on the form what makes the whole description invalid.

    The description can only be checked once every inline is saved. By then Django no longer
    expects a ``ValidationError``: the transaction is undone, and the form is shown again.
    """

    _description_errors = "_providerkit_description_errors"

    def validate_saved(self, obj):
        """Raise ``ValidationError`` if ``obj`` and its inlines do not fit together."""
        raise NotImplementedError

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        try:
            self.validate_saved(form.instance)
        except ValidationError as error:
            setattr(request, self._description_errors, error.messages)
            raise

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except ValidationError:
            if not hasattr(request, self._description_errors):
                raise
        return super().changeform_view(request, object_id, form_url, extra_context)

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        errors = getattr(request, self._description_errors, None)
        if not errors:
            return form

        class RefusedForm(form):
            def clean(self):
                data = super().clean()
                self.add_error(None, errors)
                return data

        return RefusedForm


@admin.register(ApiSource)
class ApiSourceAdmin(DescriptionAdmin):
    list_display = [
        "display_name",
        "code",
        "publisher",
        "license",
        "format",
        "updated_at",
    ]
    list_filter = ["format", "models"]
    search_fields = ["code", "display_name", "publisher", "url"]
    filter_horizontal = ["models"]
    inlines = [AccountInline, ParameterInline, FieldInline, RuleInline, ServiceInline]
    fieldsets = [
        (None, {"fields": [
            "code", "display_name", "publisher", "license", "license_url", "citation", "site_url",
            "documentation_url", "models", "base",
        ]}),
        (_("Request"), {"fields": ["url", "format", ("delimiter", "encoding"), "records", "pause"]}),
        (_("Pages"), {"fields": [
            "pagination_kind", "pagination_param", "pagination_start",
            ("pagination_size_param", "pagination_size"), "pagination_path", "pagination_total",
        ]}),
    ]  # fmt: skip

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.try_view = _without_result_links(self.try_view)
        self.paths_view = _without_result_links(self.paths_view)

    def has_module_permission(self, request):
        return False

    def validate_saved(self, obj):
        obj.validate_related()

    def get_readonly_fields(self, request, obj=None):
        # What was recorded from the source refers to it by its code.
        return ["code"] if obj else []

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        bases = getattr(settings, "PROVIDERKIT_API_BASES", None)
        if db_field.name == "base" and bases is not None:
            return forms.ChoiceField(
                required=False,
                choices=[("", "---"), *((name, name) for name in bases)],
                label=db_field.verbose_name,
                help_text=db_field.help_text,
            )
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "models":
            from django.contrib.contenttypes.models import ContentType

            kwargs["queryset"] = ContentType.objects.order_by("app_label", "model")
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def export_source(self, source):
        """What “Export” gives. To override with ``load_source`` to add the project's own part."""
        return source.export()

    def load_source(self, data):
        return ApiSource.load(data)

    def explain_trial(self, source, items):
        """What the project makes of the records: one dictionary per item. To override.

        Each entry is a column, except ``problem``, which says why the record cannot be used.
        """
        return [{} for item in items]

    def _trial(self, obj):
        try:
            return obj.get_provider().try_out(), None
        except _TRIAL_ERRORS as error:
            return None, str(error)

    @admin.display(description="#")
    def trial_number(self, obj):
        return obj.number

    @admin.display(description=_("Problem"))
    def trial_problem(self, obj):
        return obj.problem

    @admin_boost_view("list", _("Try"), requires_object=True, permission="change")
    def try_view(self, request, obj):
        """Ask for the first answer and show its records. Nothing is recorded."""
        trial, error = self._trial(obj)
        if error:
            messages.error(request, error)
            return _trial_list([], [self.trial_number], _("Try"))
        columns = list(obj.fields.values_list("name", flat=True))
        extras = self.explain_trial(obj, trial.items)
        more = list(
            dict.fromkeys(
                name for extra in extras for name in extra if name != "problem"
            )
        )
        rows = []
        for item, extra in zip(trial.items, extras, strict=True):
            values = dict(item.values)
            values.update({name: extra.get(name) for name in more})
            rows.append(
                _trial_row(
                    item.number,
                    number=item.number,
                    trial_values=values,
                    problem=item.reason
                    if isinstance(item, Problem)
                    else extra.get("problem") or "",
                )
            )
        found = trial.found
        if obj.pagination_kind == ApiSource.Pagination.NONE:
            text = ngettext(
                "The first answer holds %(found)s record. The rules skip %(skipped)s "
                "of them. Nothing was recorded.",
                "The first answer holds %(found)s records. The rules skip %(skipped)s "
                "of them. Nothing was recorded.",
                found,
            )
        else:
            text = ngettext(
                "The first answer, one page only, holds %(found)s record. The rules "
                "skip %(skipped)s of them. Nothing was recorded.",
                "The first answer, one page only, holds %(found)s records. The rules "
                "skip %(skipped)s of them. Nothing was recorded.",
                found,
            )
        messages.info(request, text % {"found": found, "skipped": trial.skipped})
        display = [
            self.trial_number,
            *(_trial_column(name) for name in columns + more),
            self.trial_problem,
        ]
        return _trial_list(rows, display, _("Try"))

    @admin.display(description=_("Path"))
    def trial_path(self, obj):
        return obj.path

    @admin.display(description=_("Value"))
    def trial_value(self, obj):
        return obj.value

    @admin_boost_view("list", _("Paths"), requires_object=True, permission="change")
    def paths_view(self, request, obj):
        """Show every path of the first record, to copy into the fields."""
        trial, error = self._trial(obj)
        if error:
            messages.error(request, error)
            return _trial_list([], [self.trial_path], _("Paths"))
        rows = [
            _trial_row(index, path=path, value=value)
            for index, (path, value) in enumerate(trial.paths, start=1)
        ]
        return _trial_list(
            rows, [self.trial_path, self.trial_value], _("Paths of the first record")
        )

    @admin_boost_view("json", _("Export"), requires_object=True, dropdown=True)
    def export_view(self, request, obj):
        return JsonResponse(
            self.export_source(obj),
            json_dumps_params={"indent": 2, "ensure_ascii": False},
        )

    @admin_boost_link(_("Fallback"))
    def fallback_link(self, request, obj):
        return fallback_url(self, request, obj.code)

    @admin_boost_view("adminform", _("Add from a description"), permission="add")
    def load_view(self, request, form=None):
        if form is None:
            return {"form": DescriptionForm()}
        data = form.cleaned_data["description"]
        known = (
            isinstance(data, dict)
            and ApiSource.objects.filter(code=data.get("name")).first()
        )
        if known and not self.has_change_permission(request, known):
            form.add_error(None, _("You cannot replace this source."))
            return {"form": form}
        try:
            source = self.load_source(data)
        except (TypeError, ValidationError) as error:
            form.add_error(
                "description", getattr(error, "messages", None) or str(error)
            )
            return {"form": form}
        messages.success(
            request,
            _("%(source)s: recorded. Try it before using it.") % {"source": source},
        )
        name = "admin:django_providerkit_apisource_change"
        return {
            "redirect_url": reverse(
                name, args=[source.pk], current_app=self.admin_site.name
            )
        }


@admin.register(ApiService)
class ApiServiceAdmin(DescriptionAdmin):
    list_display = ["name", "source", "result", "url"]
    inlines = [
        ServiceArgumentInline,
        ServiceParameterInline,
        ServiceFieldInline,
        ServiceRuleInline,
    ]
    fieldsets = [
        (None, {"fields": ["source", "name", "url", "result", "value", "hook"]}),
        (_("Request"), {"fields": ["format", ("delimiter", "encoding"), "records", "pause"]}),
        (_("Pages"), {"fields": [
            "pagination_kind", "pagination_param", "pagination_start",
            ("pagination_size_param", "pagination_size"), "pagination_path", "pagination_total",
        ]}),
    ]  # fmt: skip

    def has_module_permission(self, request):
        return False

    def validate_saved(self, obj):
        obj.validate_description()

    def _trial(self, obj):
        try:
            return obj.source.get_provider().try_out(service=obj.name), None
        except _TRIAL_ERRORS as error:
            return None, str(error)

    @admin.display(description="#")
    def trial_number(self, obj):
        return obj.number

    @admin.display(description=_("Problem"))
    def trial_problem(self, obj):
        return obj.problem

    @admin_boost_view("list", _("Try"), requires_object=True, permission="change")
    def try_view(self, request, obj):
        trial, error = self._trial(obj)
        if error:
            messages.error(request, error)
            return _trial_list([], [self.trial_number], _("Try"))
        columns = list(obj.fields.values_list("name", flat=True))
        rows = [
            _trial_row(
                item.number,
                number=item.number,
                trial_values=dict(item.values),
                problem=item.reason if isinstance(item, Problem) else "",
            )
            for item in trial.items
        ]
        display = [
            self.trial_number,
            *(_trial_column(name) for name in columns),
            self.trial_problem,
        ]
        return _trial_list(rows, display, _("Try %(name)s") % {"name": obj.name})

    @admin.display(description=_("Path"))
    def trial_path(self, obj):
        return obj.path

    @admin.display(description=_("Value"))
    def trial_value(self, obj):
        return obj.value

    @admin_boost_view("list", _("Paths"), requires_object=True, permission="change")
    def paths_view(self, request, obj):
        trial, error = self._trial(obj)
        if error:
            messages.error(request, error)
            return _trial_list([], [self.trial_path], _("Paths"))
        rows = [
            _trial_row(index, path=path, value=value)
            for index, (path, value) in enumerate(trial.paths, start=1)
        ]
        return _trial_list(
            rows,
            [self.trial_path, self.trial_value],
            _("Paths of %(name)s") % {"name": obj.name},
        )
