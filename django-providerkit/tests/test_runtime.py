"""Runtime checks for virtual models, managers, fields, and the providers view."""

from django.contrib.auth.models import AnonymousUser, User
from django.test import RequestFactory, TestCase, override_settings
from virtualqueryset.models import VirtualModel
from virtualqueryset.queryset import VirtualQuerySet

from django_providerkit.admin.filters import (
    BackendServiceAdminFilter,
    FirstServiceAdminFilter,
)
from django_providerkit.fields import ProviderValue
from django_providerkit.managers.service import ProviderServiceManager
from django_providerkit.models import (
    GetProvidersServiceProviderModel,
    ProviderkitModel,
    ProviderServiceModel,
)
from django_providerkit.models.define import ServiceProviderModel
from django_providerkit.views.provider import list_providers


class DynamicModelTests(TestCase):
    def test_generated_models_are_unmanaged_virtual_models(self):
        self.assertTrue(issubclass(ServiceProviderModel, VirtualModel))
        for model in (
            ProviderkitModel,
            ProviderServiceModel,
            GetProvidersServiceProviderModel,
        ):
            self.assertFalse(model._meta.managed, model.__name__)

        with self.assertRaises(NotImplementedError):
            GetProvidersServiceProviderModel(name="get_providers").save()


class ServiceManagerTests(TestCase):
    def test_missing_package_returns_empty_catalog(self):
        manager = ProviderServiceManager()
        manager.model = ProviderServiceModel
        manager.package_name = "definitely-missing-package-xyz"
        self.assertEqual(manager.get_data(), [])

    def test_default_catalog_lists_providerkit_services(self):
        names = {service.name for service in ProviderServiceModel.objects.all()}
        self.assertIn("get_providers", names)


class ProviderValueTests(TestCase):
    def test_call_service_without_provider_raises(self):
        value = ProviderValue("missing-provider", "providerkit")
        with self.assertRaises(LookupError):
            value.call_service("get_providers")

    def test_get_provider_is_the_public_backend_accessor(self):
        value = ProviderValue("missing-provider", "providerkit")
        self.assertIsNone(value.get_provider())
        self.assertIs(value.get_provider(), value._provider)


class ProviderViewTests(TestCase):
    def test_anonymous_request_is_forbidden(self):
        response = self.client.get("/django_providerkit/providers/")
        self.assertEqual(response.status_code, 403)

    def test_authenticated_request_returns_catalog(self):
        user = User.objects.create_user("viewer", password="secret")
        self.client.force_login(user)
        response = self.client.get("/django_providerkit/providers/")
        self.assertEqual(response.status_code, 200)
        names = {item["name"] for item in response.json()}
        self.assertTrue({"package", "config", "json", "folder"} <= names)

    @override_settings(PROVIDERKIT_PROVIDERVIEW=False)
    def test_disabled_view_is_forbidden(self):
        user = User.objects.create_user("viewer", password="secret")
        self.client.force_login(user)
        response = self.client.get("/django_providerkit/providers/")
        self.assertEqual(response.status_code, 403)

    def test_request_without_user_is_forbidden(self):
        request = RequestFactory().get("/django_providerkit/providers/")
        response = list_providers(request)
        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_object_is_forbidden(self):
        request = RequestFactory().get("/django_providerkit/providers/")
        request.user = AnonymousUser()
        response = list_providers(request)
        self.assertEqual(response.status_code, 403)


class AdminFilterTests(TestCase):
    def test_first_filter_sets_first_service_without_overwriting_first(self):
        queryset = VirtualQuerySet(model=ProviderkitModel, data=[])
        request = RequestFactory().get("/", {"first": "1"})
        filtered = FirstServiceAdminFilter(
            request, {"first": ["1"]}, ProviderkitModel, None
        ).queryset(request, queryset)
        self.assertTrue(filtered.first_service)
        self.assertTrue(callable(filtered.first))

        request = RequestFactory().get("/", {"first": "0"})
        filtered = FirstServiceAdminFilter(
            request, {"first": ["0"]}, ProviderkitModel, None
        ).queryset(request, queryset)
        self.assertFalse(filtered.first_service)

    def test_backend_filter_still_sets_queryset_backend(self):
        queryset = VirtualQuerySet(model=ProviderkitModel, data=[])
        request = RequestFactory().get("/", {"bck": "json"})
        filtered = BackendServiceAdminFilter(
            request, {"bck": ["json"]}, ProviderkitModel, None
        ).queryset(request, queryset)
        self.assertEqual(filtered.backend, "json")
