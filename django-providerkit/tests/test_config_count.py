"""Provider admin exposes the number of configurations."""

from django.test import TestCase

from django_providerkit.admin.provider import BaseProviderAdmin
from django_providerkit.models.provider import ProviderkitModel


class ConfigCountTests(TestCase):
    def test_provider_model_exposes_config_count(self):
        self.assertTrue(hasattr(ProviderkitModel, "config_count"))
        providers = list(ProviderkitModel.objects.all())
        self.assertTrue(providers)
        for provider in providers:
            self.assertGreaterEqual(provider.config_count, 1)

    def test_admin_lists_config_count(self):
        self.assertIn("config_count", BaseProviderAdmin.list_display)
        self.assertIn("provider_origin_display", BaseProviderAdmin.list_display)
        self.assertIn(
            "OriginFilter", [item.__name__ for item in BaseProviderAdmin.list_filter]
        )
