"""The screen that shows what replaces a source, and the files deposited there."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission, User
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import QuerySet
from django.urls import reverse
from providerkit import FallbackMeans

from django_providerkit.fallbacks import FallbackFile, deposit_file, fallback_path
from django_providerkit.models import ProviderkitModel
from tests.demo.providers.base import CountriesProvider

pytestmark = pytest.mark.django_db
DAY = date(2026, 12, 1)
SPAIN = [{"code": "ES", "name": "Spain"}]
NAME = "admin:django_providerkit_providerkitmodel"


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


def screen(name="local_countries"):
    return reverse(f"{NAME}_fallback_view", args=[name])


def provider():
    return ProviderkitModel.objects.get(name="local_countries")._provider


def deposit(client, content=SPAIN, name="countries.json", **data):
    body = content if isinstance(content, bytes) else json.dumps(content).encode()
    return client.post(
        screen(),
        {
            "means": "export",
            "file": SimpleUploadedFile(name, body),
            "day": "2026-12-01",
            "origin": "",
            **data,
        },
    )


def errors(response):
    return response.context["adminform"].form.errors


def login(client, *codenames):
    user = User.objects.create_user("editor", password="editor", is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
    client.force_login(user)


def stored(folder):
    return [path for path in folder.rglob("*") if path.is_file()]


def test_the_button_is_only_on_the_providers_with_a_fallback(admin_client) -> None:
    page = admin_client.get(reverse(f"{NAME}_change", args=["local_countries"]))
    assert screen() in page.content.decode()
    page = admin_client.get(reverse(f"{NAME}_change", args=["france_alphabet"]))
    assert page.status_code == 200
    assert "Fallback" not in page.content.decode()
    assert admin_client.get(screen("france_alphabet")).status_code == 404


def test_the_screen_shows_each_means(admin_client) -> None:
    page = admin_client.get(screen())
    html = page.content.decode()
    assert "Countries export" in html
    assert "Nothing yet" in html
    assert "The test app" in html
    assert 'accept=".json"' in html
    assert 'enctype="multipart/form-data"' in html


def test_the_provider_uses_the_deposited_file(admin_client) -> None:
    response = deposit(admin_client)
    assert response.status_code == 302
    assert response["Location"] == screen()

    found = provider().find_fallback("list_countries")
    assert (found.value, found.origin, found.day) == (
        SPAIN,
        "countries.json",
        date(2026, 12, 1),
    )
    page = admin_client.get(screen())
    assert "countries.json" in page.content.decode()
    download = admin_client.get(screen(), {"download": "export"})
    assert json.loads(b"".join(download.streaming_content)) == SPAIN
    assert "attachment" in download["Content-Disposition"]


def test_a_new_file_replaces_the_former_one(
    admin_client, media, django_capture_on_commit_callbacks
) -> None:
    deposit(admin_client)
    with django_capture_on_commit_callbacks(execute=True):
        deposit(admin_client, [], origin="An empty list")
    assert FallbackFile.objects.get().origin == "An empty list"
    assert provider().find_fallback("list_countries").value == []
    assert len(stored(media)) == 1


class OneNameStorage(FileSystemStorage):
    """Always the same name, as a storage that takes it from the content can do."""

    def _save(self, _name, content):
        return super()._save("same.json", content)


def test_a_storage_that_keeps_the_same_name_keeps_the_new_file(
    admin_client, monkeypatch, django_capture_on_commit_callbacks
) -> None:
    storage = OneNameStorage(allow_overwrite=True)
    monkeypatch.setattr(FallbackFile._meta.get_field("file"), "storage", storage)
    with django_capture_on_commit_callbacks(execute=True):
        deposit(admin_client)
        deposit(admin_client, [])
    assert provider().find_fallback("list_countries").value == []


def test_two_providers_never_share_a_file() -> None:
    paths = {
        fallback_path(FallbackFile(provider=name, means="export"), "data.json")
        for name in ("my source", "my_source", "my_source")
    }
    assert len(paths) == 3


def test_a_file_deposited_at_the_same_time_is_replaced(monkeypatch) -> None:
    """Someone else records the first file just after this one looked for it."""
    get = QuerySet.get
    late = []

    def get_too_early(self, *args, **kwargs):
        if self.model is FallbackFile and not late:
            late.append(True)
            FallbackFile.objects.create(
                provider="rates", means="export", file="", origin="a", day=DAY
            )
            raise FallbackFile.DoesNotExist
        return get(self, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "get", get_too_early)
    deposit_file(
        SimpleNamespace(name="rates"), "export", ContentFile(b"1", "b.json"), "b", DAY
    )
    assert FallbackFile.objects.get().origin == "b"


@pytest.mark.parametrize(
    ("content", "name", "message"),
    [
        (SPAIN, "countries.csv", "Expected: .json."),
        (b"not json", "countries.json", "cannot use this file"),
        ([{"code": "ES"}], "countries.json", "a code and a name"),
    ],
)
def test_a_file_that_the_provider_cannot_use_is_refused(
    admin_client, media, content, name, message
) -> None:
    response = deposit(admin_client, content, name)
    assert response.status_code == 200
    assert message in str(errors(response)["file"])
    assert "Countries export" in response.content.decode()
    assert not FallbackFile.objects.exists()
    assert not stored(media)


def test_an_unknown_means_is_refused(admin_client) -> None:
    assert "means" in errors(deposit(admin_client, means="sample"))


def test_a_means_that_fails_does_not_hide_the_others(admin_client, monkeypatch) -> None:
    describe = CountriesProvider.describe_fallback

    def fail(self, means):
        if means.name == "sample":
            raise ConnectionError("<mirror> down")
        return describe(self, means)

    monkeypatch.setattr(CountriesProvider, "describe_fallback", fail)
    html = admin_client.get(screen()).content.decode()
    assert "Cannot be read: &lt;mirror&gt; down" in html
    assert "Countries export" in html


def test_without_a_file_means_there_is_nothing_to_deposit(
    admin_client, monkeypatch
) -> None:
    means = (FallbackMeans("sample", "Sample"),)
    monkeypatch.setattr(CountriesProvider, "fallback_means", means)
    page = admin_client.get(screen())
    assert "The test app" in page.content.decode()
    assert 'type="file"' not in page.content.decode()
    assert 'name="_save"' not in page.content.decode()
    assert deposit(admin_client).status_code == 403


def test_seeing_and_depositing_have_their_own_permissions(client) -> None:
    login(client, "view_providerkitmodel")
    assert client.get(screen()).status_code == 403
    page = client.get(reverse(f"{NAME}_change", args=["local_countries"]))
    assert screen() not in page.content.decode()

    user = User.objects.get(username="editor")
    user.user_permissions.add(Permission.objects.get(codename="view_fallbackfile"))
    page = client.get(screen())
    assert page.status_code == 200
    assert 'type="file"' not in page.content.decode()
    assert deposit(client).status_code == 403

    user.user_permissions.add(Permission.objects.get(codename="change_fallbackfile"))
    assert 'type="file"' in client.get(screen()).content.decode()
    assert deposit(client).status_code == 302


def test_the_screen_needs_to_see_the_providers(client) -> None:
    login(client, "change_fallbackfile")
    assert client.get(screen()).status_code == 403


def test_a_missing_file_does_not_block_the_other_means(admin_client, media) -> None:
    assert admin_client.get(screen(), {"download": "export"}).status_code == 404
    deposit(admin_client)
    stored(media)[0].unlink()
    assert admin_client.get(screen(), {"download": "export"}).status_code == 404
    page = admin_client.get(screen()).content.decode()
    assert "missing from the storage" in page
    assert "?download=" not in page
    assert provider().find_fallback("list_countries").origin == "The test app"


def test_a_configured_api_has_the_button_too(admin_client) -> None:
    from django_providerkit.sources import ApiSource

    source = ApiSource.objects.create(
        code="my-countries",
        display_name="My countries",
        publisher="Me",
        license="MIT",
        citation="Me",
        url="http://127.0.0.1/countries",
        base="countries",
    )
    source.fields.create(name="code", path="code")
    source.fields.create(name="name", path="name")
    change = reverse("admin:django_providerkit_apisource_change", args=[source.pk])
    assert screen("my-countries") in admin_client.get(change).content.decode()
    assert admin_client.get(screen("my-countries")).status_code == 200


def test_the_project_can_choose_the_storage(admin_client, settings, tmp_path) -> None:
    from django_providerkit.fallbacks import fallback_storage

    private = tmp_path / "private"
    settings.STORAGES = {
        **settings.STORAGES,
        "providerkit_fallbacks": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
            "OPTIONS": {"location": private},
        },
    }
    assert fallback_storage().location == str(private)
