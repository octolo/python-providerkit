from urllib.parse import urlencode

from django import forms
from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html
from django_boosted import AdminBoostModel, admin_boost_view
from virtualqueryset import VirtualQuerySet

from .models import Country, Language
from .records import (
    country_providers,
    fill_countries,
    fill_language,
    language_providers,
    search_countries,
    search_letters,
    use_country,
)


def _row(model, pk, **attrs):
    row = model()
    row.pk = pk
    for name, value in attrs.items():
        setattr(row, name, value)
    return row


def _without_result_links(view):
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        context = getattr(response, "context_data", None)
        changelist = context.get("cl") if isinstance(context, dict) else None
        if changelist is not None:
            changelist.list_display_links = None
        return response

    wrapped._admin_boost_config = view._admin_boost_config
    return wrapped


def provider_filter(choices):
    class ProviderFilter(admin.SimpleListFilter):
        title = "provider"
        parameter_name = "provider"

        def lookups(self, request, model_admin):
            return choices()

        def queryset(self, request, queryset):
            return queryset

    return ProviderFilter


def fill_form(choices, initial=None):
    class FillForm(forms.Form):
        provider = forms.ChoiceField(label="Provider", choices=list(choices))

    if initial is not None:
        return FillForm(initial=initial)
    return FillForm()


@admin.register(Country)
class CountryAdmin(AdminBoostModel):
    list_display = ["name", "code", "provider"]
    search_fields = ["name", "code"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records_view = _without_result_links(self.records_view)
        self.search_view = _without_result_links(self.search_view)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "provider" and formfield is not None:
            choices = [("", "---------"), *country_providers()]
            formfield.choices = choices
            formfield.widget.choices = choices
        return formfield

    @admin.display(description="Code")
    def record_code(self, obj):
        return obj.record_code

    @admin.display(description="Name")
    def record_name(self, obj):
        return obj.record_name

    @admin_boost_view("list", "Records", requires_object=True)
    def records_view(self, request, obj):
        rows = [
            _row(Country, index, record_code=item["code"], record_name=item["name"])
            for index, item in enumerate(obj.records(), start=1)
        ]
        return {
            "title": "Records",
            "queryset": VirtualQuerySet(model=Country, data=rows),
            "list_display": [self.record_code, self.record_name],
            "list_display_links": (),
            "list_per_page": 100,
            "show_full_result_count": False,
        }

    @admin.display(description="Provider")
    def record_provider(self, obj):
        return obj.record_provider

    @admin.display(description="Create")
    def record_create(self, obj):
        query = urlencode({"code": obj.record_code, "provider": obj.record_provider})
        return format_html(
            '<button type="submit" class="button" formmethod="post" formaction="{}?{}">Create</button>',
            reverse("admin:demo_country_use_view"),
            query,
        )

    @admin_boost_view("list", "Search", requires_object=False)
    def search_view(self, request):
        errors = []
        try:
            found = search_countries(
                request.GET.get("provider", ""),
                request.GET.get("q", ""),
                errors,
            )
        except Exception as error:
            messages.error(request, str(error))
            found = []
        for error in errors:
            messages.error(request, error)
        rows = [
            _row(
                Country,
                index,
                code=item["code"],
                name=item["name"],
                record_code=item["code"],
                record_name=item["name"],
                record_provider=item["provider"],
            )
            for index, item in enumerate(found, start=1)
        ]
        return {
            "title": "Search countries",
            "queryset": VirtualQuerySet(model=Country, data=rows),
            "list_display": [
                self.record_code,
                self.record_name,
                self.record_provider,
                self.record_create,
            ],
            "list_display_links": (),
            "list_filter": [provider_filter(country_providers)],
            "search_fields": ["code", "name"],
            "list_per_page": 100,
            "show_full_result_count": False,
        }

    @admin_boost_view(
        "redirect", "Create", requires_object=False, permission="change", hidden=True
    )
    def use_view(self, request):
        if request.method != "POST":
            return reverse("admin:demo_country_search_view")
        try:
            country = use_country(
                request.POST.get("code") or request.GET.get("code", ""),
                request.POST.get("provider") or request.GET.get("provider", ""),
            )
        except Exception as error:
            messages.error(request, str(error))
            return reverse("admin:demo_country_search_view")
        messages.success(request, f"{country.name} is ready.")
        return reverse("admin:demo_country_change", args=[country.pk])

    @admin_boost_view("adminform", "Fill", requires_object=False, permission="change")
    def fill_view(self, request, form=None):
        choices = country_providers()
        if form is None:
            return {
                "form": fill_form(choices),
                "save_buttons": [{"name": "_save", "label": "Fill"}],
            }
        try:
            created, updated = fill_countries(form.cleaned_data["provider"])
        except Exception as error:
            messages.error(request, str(error))
            return {
                "form": form,
                "save_buttons": [{"name": "_save", "label": "Fill"}],
            }
        messages.success(
            request, f"Filled countries: {created} created, {updated} updated."
        )
        return {"redirect_url": reverse("admin:demo_country_changelist")}


@admin.register(Language)
class LanguageAdmin(AdminBoostModel):
    list_display = ["name", "country", "provider"]
    search_fields = ["name", "country__name"]
    autocomplete_fields = ["country"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.alphabet_view = _without_result_links(self.alphabet_view)
        self.search_view = _without_result_links(self.search_view)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "provider" and formfield is not None:
            choices = [("", "---------"), *language_providers()]
            formfield.choices = choices
            formfield.widget.choices = choices
        return formfield

    @admin.display(description="Letter")
    def letter(self, obj):
        return obj.letter

    @admin_boost_view("list", "Alphabet", requires_object=True)
    def alphabet_view(self, request, obj):
        rows = [
            _row(Language, index, letter=letter)
            for index, letter in enumerate(obj.letters(), start=1)
        ]
        return {
            "title": "Alphabet",
            "queryset": VirtualQuerySet(model=Language, data=rows),
            "list_display": [self.letter],
            "list_display_links": (),
            "list_per_page": 100,
            "show_full_result_count": False,
        }

    @admin.display(description="Provider")
    def letter_provider(self, obj):
        return obj.letter_provider

    @admin_boost_view("list", "Search", requires_object=False)
    def search_view(self, request):
        errors = []
        try:
            found = search_letters(
                request.GET.get("provider", ""),
                request.GET.get("q", ""),
                errors,
            )
        except Exception as error:
            messages.error(request, str(error))
            found = []
        for error in errors:
            messages.error(request, error)
        rows = [
            _row(
                Language, index, letter=item["letter"], letter_provider=item["provider"]
            )
            for index, item in enumerate(found, start=1)
        ]
        return {
            "title": "Search alphabets",
            "queryset": VirtualQuerySet(model=Language, data=rows),
            "list_display": [self.letter, self.letter_provider],
            "list_display_links": (),
            "list_filter": [provider_filter(language_providers)],
            "search_fields": ["letter"],
            "list_per_page": 100,
            "show_full_result_count": False,
        }

    @admin_boost_view("adminform", "Fill", requires_object=True, permission="change")
    def fill_view(self, request, obj, form=None):
        choices = language_providers()
        current = str(obj.provider) if obj.provider else ""
        if form is None:
            return {
                "form": fill_form(choices, initial={"provider": current}),
                "save_buttons": [{"name": "_save", "label": "Fill"}],
            }
        previous = obj.provider
        obj.provider = form.cleaned_data["provider"]
        try:
            letters = fill_language(obj)
        except Exception as error:
            obj.provider = previous
            messages.error(request, str(error))
            return {
                "form": form,
                "save_buttons": [{"name": "_save", "label": "Fill"}],
            }
        obj.save(update_fields=["provider"])
        messages.success(request, f"Filled {len(letters)} letters.")
        return {
            "redirect_url": reverse("admin:demo_language_alphabet_view", args=[obj.pk])
        }
