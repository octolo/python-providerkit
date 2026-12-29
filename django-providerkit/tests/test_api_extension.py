"""Configured APIs are providers of the Django ProviderKit catalog."""

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from django_providerkit.fields import ProviderField, ProviderValue
from django_providerkit.models.provider import ProviderkitModel


class ApiCatalogTests(TestCase):
    def test_builtin_providers_remain_without_an_api_source(self):
        names = {provider.name for provider in ProviderkitModel.objects.all()}
        self.assertTrue({"package", "config", "json", "folder"} <= names)


class ApiProviderTests(TestCase):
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

    def test_configured_apis_add_fields_and_providers(self):
        self.assertTrue(hasattr(ProviderkitModel, "publisher"))
        self.assertTrue(hasattr(ProviderkitModel, "license"))

        provider = ProviderkitModel.objects.get(name="world-bank-population")
        self.assertEqual(provider.display_name, "World Bank, population")
        self.assertEqual(provider.publisher, "World Bank")
        self.assertEqual(provider.license, "CC BY 4.0")
        self.assertEqual(provider.get_provider().name, "world-bank-population")

        names = {item.name for item in ProviderkitModel.objects.all()}
        self.assertTrue({"package", "config", "json", "folder"} <= names)

    def test_provider_choices_and_lookup_include_the_api_source(self):
        field = ProviderField(package_name="providerkit")
        values = {value for value, _label in field.get_provider_choices()}
        self.assertIn("world-bank-population", values)

        resolved = ProviderValue("world-bank-population", "providerkit").get_provider()
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.name, "world-bank-population")

    def test_admin_lists_the_api_source_as_a_provider(self):
        user = User.objects.create_superuser("admin", "admin@example.com", "admin")
        self.client.force_login(user)
        response = self.client.get(
            reverse("admin:django_providerkit_providerkitmodel_changelist")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "World Bank, population")
        self.assertContains(response, "Configured API")
        self.assertContains(response, "Local")
        self.assertContains(response, "Origin")
        self.assertContains(response, 'class="boost-label info small"')
        self.assertContains(response, 'class="boost-label secondary small"')

        with CaptureQueriesContext(connection) as queries:
            listed = self.client.get(
                reverse("admin:django_providerkit_providerkitmodel_changelist")
            )
        self.assertEqual(listed.status_code, 200)
        code_queries = [
            query["sql"]
            for query in queries.captured_queries
            if 'SELECT "django_providerkit_apisource"."code"' in query["sql"]
        ]
        self.assertLessEqual(len(code_queries), 2)

        api_only = self.client.get(
            reverse("admin:django_providerkit_providerkitmodel_changelist"),
            {"origin": "api"},
        )
        self.assertEqual(api_only.status_code, 200)
        self.assertContains(api_only, "World Bank, population")
        self.assertNotContains(api_only, "France alphabet")

        local_only = self.client.get(
            reverse("admin:django_providerkit_providerkitmodel_changelist"),
            {"origin": "local"},
        )
        self.assertEqual(local_only.status_code, 200)
        self.assertContains(local_only, "France alphabet")
        self.assertNotContains(local_only, "World Bank, population")

        detail = self.client.get(
            reverse(
                "admin:django_providerkit_providerkitmodel_change",
                args=["world-bank-population"],
            ),
            follow=True,
        )
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "World Bank")
        self.assertContains(detail, "CC BY 4.0")
        self.assertContains(detail, "api.worldbank.org")

        local = self.client.get(
            reverse(
                "admin:django_providerkit_providerkitmodel_change",
                args=["france_alphabet"],
            )
        )
        self.assertEqual(local.status_code, 200)
        self.assertContains(local, "France alphabet")
        self.assertNotContains(local, 'name="_save"')

        add = self.client.get(reverse("admin:django_providerkit_providerkitmodel_add"))
        self.assertRedirects(add, reverse("admin:django_providerkit_apisource_add"))

        api_list = self.client.get(
            reverse("admin:django_providerkit_apisource_changelist")
        )
        self.assertRedirects(
            api_list,
            reverse("admin:django_providerkit_providerkitmodel_changelist"),
        )

    def test_admin_index_lists_apis_under_django_providerkit(self):
        user = User.objects.create_superuser("admin", "admin@example.com", "admin")
        self.client.force_login(user)
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Django ProviderKit")
        self.assertContains(response, "Providers")
        self.assertNotContains(response, "Applications")
        self.assertContains(response, reverse("admin:demo_country_changelist"))
        self.assertNotContains(
            response, reverse("admin:django_providerkit_apisource_changelist")
        )
        self.assertNotContains(response, "Configured APIs")

        app_index = self.client.get(
            reverse("admin:app_list", kwargs={"app_label": "django_providerkit"})
        )
        self.assertEqual(app_index.status_code, 200)
        self.assertContains(app_index, "Providers")
        self.assertNotContains(app_index, "Applications")
        self.assertNotContains(app_index, reverse("admin:demo_country_changelist"))
        self.assertNotContains(
            app_index, reverse("admin:django_providerkit_apisource_changelist")
        )

    def test_sample_install_adds_the_sources_to_the_provider_catalog(self):
        from tests.api_boosted_views import install_sample_apis
        from tests.sample_apis import SAMPLE_CODES

        install_sample_apis(replace=False)
        names = {provider.name for provider in ProviderkitModel.objects.all()}
        self.assertTrue(set(SAMPLE_CODES) <= names)

    def test_a_model_catalog_only_includes_apis_attached_to_it(self):
        from django.contrib.contenttypes.models import ContentType
        from django_providerkit.api import merge_api_providers
        from tests.demo.models import Country, Language

        other = self.ApiSource.load(
            {
                "name": "usgs-earthquakes",
                "display_name": "USGS earthquakes",
                "publisher": "USGS",
                "license": "Public domain",
                "citation": "USGS.",
                "config": {
                    "url": "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_week.geojson",
                    "records": "features",
                },
            }
        )
        self.source.models.add(ContentType.objects.get_for_model(Country))

        names = {
            provider.name
            for provider in merge_api_providers([], "providerkit", model=Country)
        }
        self.assertIn("world-bank-population", names)
        self.assertNotIn(other.code, names)

        language_names = {
            provider.name
            for provider in merge_api_providers([], "providerkit", model=Language)
        }
        self.assertNotIn("world-bank-population", language_names)

        catalog = {provider.name for provider in ProviderkitModel.objects.all()}
        self.assertIn("world-bank-population", catalog)
        self.assertIn("usgs-earthquakes", catalog)
        self.assertIn("france_alphabet", catalog)
