import pytest
from django.urls import reverse
from providerkit.api import Description

from django_providerkit.sources import ApiSource
from tests.api_boosted_views import install_sample_apis
from tests.sample_apis import SAMPLE_APIS, SAMPLE_CODES
from tests.test_sources import login

INSTALL = "admin:django_boosted_boostedview_install_sample_apis_view"


@pytest.mark.parametrize("data", SAMPLE_APIS, ids=SAMPLE_CODES)
def test_each_sample_is_a_valid_description(data):
    Description.load(data["config"])


@pytest.mark.django_db
def test_install_records_every_sample_and_keeps_the_others():
    ApiSource.load(
        {
            "name": "mine",
            "display_name": "Mine",
            "publisher": "Me",
            "license": "None",
            "citation": "Me",
            "config": {"url": "https://example.org/data"},
        }
    )
    install_sample_apis(replace=False)
    assert set(ApiSource.objects.values_list("code", flat=True)) == {
        *SAMPLE_CODES,
        "mine",
    }
    world_bank = ApiSource.objects.get(code="world-bank-population")
    assert world_bank.format == "json"
    assert world_bank.pagination_kind == "page"
    assert set(world_bank.fields.values_list("name", flat=True)) == {
        "country",
        "year",
        "value",
    }

    ApiSource.objects.filter(code="nager-holidays-fr").update(publisher="Edited")
    install_sample_apis(replace=False)
    assert ApiSource.objects.get(code="nager-holidays-fr").publisher == "Nager.Date"

    install_sample_apis(replace=True)
    assert ApiSource.objects.filter(code="mine").exists()
    assert ApiSource.objects.filter(code__in=SAMPLE_CODES).count() == len(SAMPLE_CODES)


@pytest.mark.django_db
def test_the_admin_installs_the_sample_apis(client):
    login(client, superuser=True)
    url = reverse(INSTALL)
    page = client.get(url)
    assert page.status_code == 200
    assert "world-bank-population" in page.text
    assert "ecb-euro-rates" in page.text
    answer = client.post(url, {"_load": "Install"})
    assert answer.status_code == 302
    assert ApiSource.objects.filter(code__in=SAMPLE_CODES).count() == len(SAMPLE_CODES)
    ApiSource.objects.filter(code="world-gdp").delete()
    assert client.post(url, {"_reload": "Reload"}).status_code == 302
    assert ApiSource.objects.filter(code="world-gdp").exists()


@pytest.mark.django_db
def test_installing_the_samples_needs_the_right_to_add(client):
    login(client, "view_apisource")
    assert client.get(reverse(INSTALL)).status_code == 403
