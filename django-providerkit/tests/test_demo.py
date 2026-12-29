from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.test import LiveServerTestCase, TestCase
from django.urls import reverse

from django_providerkit.models.provider import ProviderkitModel
from tests.demo.models import Country, Language
from tests.demo.records import (
    alphabet_letters,
    country_providers,
    country_records,
    fill_countries,
    fill_language,
    language_providers,
    provider_for,
    search_countries,
    search_letters,
    use_country,
)
from tests.demo.seed import seed_demo
from tests.demo.sources import DEMO_ALPHABETS, DEMO_COUNTRIES


class DemoCatalogTests(TestCase):
    def test_local_providers_join_the_catalog(self):
        names = {provider.name for provider in ProviderkitModel.objects.all()}
        self.assertTrue(
            {
                "package",
                "config",
                "json",
                "folder",
                "france_alphabet",
                "spain_alphabet",
                "japan_alphabet",
                "local_countries",
            }
            <= names
        )

    def test_seeded_language_reads_a_local_alphabet(self):
        seed_demo(attach_apis=False)
        language = Language.objects.get(name="French")
        self.assertEqual(language.provider, "france_alphabet")
        letters = language.letters()
        self.assertIn("A", letters)
        self.assertIn("É", letters)

    def test_seeded_country_reads_the_local_country_list(self):
        seed_demo(attach_apis=False)
        country = Country.objects.get(code="FR")
        codes = {item["code"] for item in country.records()}
        self.assertEqual(codes, {"FR", "ES", "JP"})

    def test_country_search_reads_the_local_provider(self):
        found = search_countries("local_countries", "fra")
        self.assertEqual(
            found, [{"code": "FR", "name": "France", "provider": "local_countries"}]
        )
        self.assertEqual(search_countries("local_countries"), [])

    def test_language_search_reads_the_local_provider(self):
        found = search_letters("france_alphabet", "é")
        self.assertEqual(found, [{"letter": "É", "provider": "france_alphabet"}])
        self.assertEqual(search_letters("france_alphabet"), [])


class DemoModelProviderTests(TestCase):
    def setUp(self):
        from django_providerkit.sources import ApiSource

        self.ApiSource = ApiSource
        self.source = ApiSource.load(
            {
                "name": "world-bank-population",
                "display_name": "World Bank, population",
                "publisher": "World Bank",
                "license": "CC BY 4.0",
                "citation": "World Bank, population.",
                "config": {
                    "url": "https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL",
                    "params": {"format": "json"},
                    "records": "1",
                },
            }
        )
        seed_demo()

    def test_one_api_can_serve_several_models(self):
        country_type = ContentType.objects.get_for_model(Country)
        language_type = ContentType.objects.get_for_model(Language)
        self.source.models.add(country_type, language_type)

        self.assertEqual(
            set(self.source.models.values_list("model", flat=True)),
            {"country", "language"},
        )
        country_choices = {
            value
            for value, _label in Country._meta.get_field(
                "provider"
            ).get_provider_choices()
        }
        language_choices = {
            value
            for value, _label in Language._meta.get_field(
                "provider"
            ).get_provider_choices()
        }
        self.assertIn("world-bank-population", country_choices)
        self.assertIn("world-bank-population", language_choices)
        self.assertIn(country_type, self.source.models.all())

    def test_a_model_only_sees_the_apis_attached_to_it(self):
        country_choices = {
            value
            for value, _label in Country._meta.get_field(
                "provider"
            ).get_provider_choices()
        }
        language_choices = {
            value
            for value, _label in Language._meta.get_field(
                "provider"
            ).get_provider_choices()
        }
        self.assertIn("local_countries", country_choices)
        self.assertIn(DEMO_COUNTRIES, country_choices)
        self.assertIn("france_alphabet", language_choices)
        self.assertIn(DEMO_ALPHABETS["French"], language_choices)
        self.assertNotIn(DEMO_COUNTRIES, language_choices)
        self.assertNotIn(DEMO_ALPHABETS["French"], country_choices)

        country = Country.objects.get(code="FR")
        country.provider = DEMO_COUNTRIES
        self.assertEqual(country.provider.get_provider().name, DEMO_COUNTRIES)

        language = Language.objects.get(name="French")
        language.provider = DEMO_COUNTRIES
        self.assertIsNone(language.provider.get_provider())

    def test_demo_app_is_independent_of_the_providerkit_admin_menu(self):
        user = User.objects.create_superuser("admin", "admin@example.com", "admin")
        self.client.force_login(user)

        index = self.client.get(reverse("admin:index"))
        self.assertContains(index, reverse("admin:demo_country_changelist"))
        self.assertContains(index, reverse("admin:demo_language_changelist"))
        self.assertContains(index, "Demo")
        self.assertContains(index, "Django ProviderKit")
        self.assertNotContains(index, "Applications")

        providerkit = self.client.get(
            reverse("admin:app_list", kwargs={"app_label": "django_providerkit"})
        )
        self.assertEqual(providerkit.status_code, 200)
        self.assertContains(providerkit, "Providers")
        self.assertNotContains(providerkit, "Applications")
        self.assertNotContains(providerkit, reverse("admin:demo_country_changelist"))
        self.assertNotContains(providerkit, reverse("admin:demo_language_changelist"))

        countries = self.client.get(reverse("admin:demo_country_changelist"))
        self.assertEqual(countries.status_code, 200)
        self.assertContains(countries, "France")

        country = Country.objects.get(code="FR")
        form = self.client.get(reverse("admin:demo_country_change", args=[country.pk]))
        self.assertEqual(form.status_code, 200)
        self.assertContains(form, "local_countries")
        self.assertContains(form, DEMO_COUNTRIES)
        self.assertNotContains(form, 'value="json"')
        self.assertNotContains(form, "france_alphabet")

        language = Language.objects.get(name="French")
        language_form = self.client.get(
            reverse("admin:demo_language_change", args=[language.pk])
        )
        self.assertEqual(language_form.status_code, 200)
        self.assertContains(language_form, "france_alphabet")
        self.assertContains(language_form, DEMO_ALPHABETS["French"])
        self.assertNotContains(language_form, "local_countries")
        self.assertNotContains(language_form, 'value="json"')


class DemoFillTests(LiveServerTestCase):
    def setUp(self):
        seed_demo(base_url=self.live_server_url)

    def test_local_and_configured_providers_return_the_same_countries(self):
        local_provider = provider_for(Country, "local_countries")
        configured_provider = provider_for(Country, DEMO_COUNTRIES)
        self.assertEqual(
            local_provider.list_countries(), configured_provider.list_countries()
        )
        self.assertEqual(
            configured_provider.normalize(
                {"code": "fr", "name": "France"},
                configured_provider.services_cfg["list_countries"],
            )["code"],
            "FR",
        )
        self.assertEqual(
            type(configured_provider).__mro__[1].__name__, "CountriesProvider"
        )
        local = country_records(local_provider)
        configured = country_records(configured_provider)
        self.assertEqual(local, configured)
        self.assertEqual({item["code"] for item in local}, {"FR", "ES", "JP"})
        names = {value for value, _label in country_providers()}
        self.assertIn("local_countries", names)
        self.assertIn(DEMO_COUNTRIES, names)
        self.assertIn(f"{DEMO_COUNTRIES}_2", names)
        self.assertEqual(
            ProviderkitModel.objects.get(name=DEMO_COUNTRIES).config_count, 2
        )
        second = country_records(provider_for(Country, f"{DEMO_COUNTRIES}_2"))
        self.assertEqual(second, local)

    def test_local_and_configured_providers_return_the_same_alphabet(self):
        local_provider = provider_for(Language, "france_alphabet")
        configured_provider = provider_for(Language, DEMO_ALPHABETS["French"])
        self.assertEqual(
            local_provider.get_alphabet(), configured_provider.get_alphabet()
        )
        self.assertEqual(
            configured_provider.normalize(
                {"letter": "é"},
                configured_provider.services_cfg["get_alphabet"],
            )["letter"],
            "É",
        )
        local = alphabet_letters(local_provider)
        configured = alphabet_letters(configured_provider)
        self.assertEqual(local, configured)
        self.assertIn("É", local)
        names = {value for value, _label in language_providers()}
        self.assertIn("france_alphabet", names)
        self.assertIn(DEMO_ALPHABETS["French"], names)

    def test_fill_writes_countries_from_either_provider(self):
        Country.objects.all().delete()
        created, updated = fill_countries("local_countries")
        self.assertEqual((created, updated), (3, 0))
        Country.objects.filter(code="FR").update(name="Old")
        created, updated = fill_countries(DEMO_COUNTRIES)
        self.assertEqual((created, updated), (0, 3))
        self.assertEqual(Country.objects.get(code="FR").name, "France")
        self.assertEqual(Country.objects.get(code="FR").provider, DEMO_COUNTRIES)

    def test_fill_reads_the_language_alphabet_from_either_provider(self):
        language = Language.objects.get(name="French")
        letters = fill_language(language)
        language.provider = DEMO_ALPHABETS["French"]
        language.save(update_fields=["provider"])
        self.assertEqual(fill_language(language), letters)
        self.assertIn("É", letters)

    def test_country_fill_form_writes_from_the_configured_provider(self):
        user = User.objects.create_superuser("fill-admin", "fill@example.com", "admin")
        self.client.force_login(user)
        Country.objects.filter(code="FR").update(name="Old", provider="local_countries")

        response = self.client.post(
            reverse("admin:demo_country_fill_view"),
            {"provider": DEMO_COUNTRIES, "_save": "Fill"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Country.objects.get(code="FR").name, "France")
        self.assertEqual(Country.objects.get(code="FR").provider, DEMO_COUNTRIES)

    def test_search_finds_the_same_country_on_a_local_or_configured_provider(self):
        local = search_countries("local_countries", "spain")
        configured = search_countries(DEMO_COUNTRIES, "spain")
        self.assertEqual(local[0]["code"], "ES")
        self.assertEqual(configured[0]["code"], "ES")
        self.assertEqual(local[0]["name"], configured[0]["name"])

        user = User.objects.create_superuser(
            "search-admin", "search@example.com", "admin"
        )
        self.client.force_login(user)
        empty = self.client.get(reverse("admin:demo_country_search_view"))
        self.assertEqual(empty.status_code, 200)
        self.assertNotContains(empty, "Spain")

        page = self.client.get(
            reverse("admin:demo_country_search_view"),
            {"provider": DEMO_COUNTRIES, "q": "spain"},
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Spain")
        self.assertContains(page, DEMO_COUNTRIES)
        self.assertContains(page, "local_countries")
        self.assertContains(page, 'formmethod="post"')
        self.assertContains(page, "code=ES")

        Country.objects.filter(code="ES").delete()
        ignored = self.client.get(
            reverse("admin:demo_country_use_view"),
            {"code": "ES", "provider": DEMO_COUNTRIES},
        )
        self.assertEqual(ignored.status_code, 302)
        self.assertFalse(Country.objects.filter(code="ES").exists())
        created = self.client.post(
            reverse("admin:demo_country_use_view"),
            {"code": "ES", "provider": DEMO_COUNTRIES},
        )
        self.assertEqual(created.status_code, 302)
        country = Country.objects.get(code="ES")
        self.assertEqual(country.name, "Spain")
        self.assertEqual(country.provider, DEMO_COUNTRIES)
        self.assertEqual(
            use_country("ES", "local_countries").provider, "local_countries"
        )
        with self.assertRaises(ValueError):
            use_country("ES", "france_alphabet")

    def test_language_search_finds_the_same_letter_on_either_provider(self):
        local = search_letters("france_alphabet", "é")
        configured = search_letters(DEMO_ALPHABETS["French"], "é")
        self.assertEqual(local, [{"letter": "É", "provider": "france_alphabet"}])
        self.assertEqual(
            configured, [{"letter": "É", "provider": DEMO_ALPHABETS["French"]}]
        )

        user = User.objects.create_superuser(
            "letter-admin", "letter@example.com", "admin"
        )
        self.client.force_login(user)
        page = self.client.get(
            reverse("admin:demo_language_search_view"),
            {"provider": DEMO_ALPHABETS["French"], "q": "É"},
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "É")
        self.assertContains(page, "france_alphabet")
        self.assertContains(page, DEMO_ALPHABETS["French"])

    def test_search_all_reports_a_provider_that_fails(self):
        from django_providerkit.sources import ApiSource

        source = ApiSource.objects.get(code=DEMO_COUNTRIES)
        source.url = "http://127.0.0.1:1/missing"
        source.save(update_fields=["url"])
        errors = []
        found = search_countries("", "spain", errors)
        self.assertEqual(
            found, [{"code": "ES", "name": "Spain", "provider": "local_countries"}]
        )
        self.assertTrue(any(DEMO_COUNTRIES in error for error in errors))

        user = User.objects.create_superuser(
            "error-admin", "error@example.com", "admin"
        )
        self.client.force_login(user)
        page = self.client.get(
            reverse("admin:demo_country_search_view"), {"q": "spain"}
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Spain")
        self.assertContains(page, DEMO_COUNTRIES)

    def test_language_fill_keeps_the_provider_when_the_read_fails(self):
        from django_providerkit.sources import ApiSource

        language = Language.objects.get(name="French")
        previous = str(language.provider)
        source = ApiSource.objects.get(code=DEMO_ALPHABETS["French"])
        source.url = "http://127.0.0.1:1/missing"
        source.save(update_fields=["url"])
        user = User.objects.create_superuser(
            "fill-language", "letters@example.com", "admin"
        )
        self.client.force_login(user)
        response = self.client.post(
            reverse("admin:demo_language_fill_view", args=[language.pk]),
            {"provider": DEMO_ALPHABETS["French"], "_save": "Fill"},
        )
        self.assertEqual(response.status_code, 200)
        language.refresh_from_db()
        self.assertEqual(str(language.provider), previous)
