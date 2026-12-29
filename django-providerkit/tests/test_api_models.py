import pytest
from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType

from django_providerkit.sources import ApiSource


@pytest.fixture
def source():
    return ApiSource.load(
        {
            "name": "demo-source",
            "display_name": "Demo source",
            "publisher": "Demo",
            "license": "CC0",
            "citation": "Demo.",
            "config": {"url": "https://example.org/data.json"},
        }
    )


@pytest.mark.django_db
def test_an_api_can_be_attached_to_several_models(source):
    user = ContentType.objects.get_for_model(User)
    group = ContentType.objects.get_for_model(Group)
    source.models.set([user, group])

    assert set(source.models.values_list("model", flat=True)) == {"group", "user"}
    assert user.apis.get() == source
    assert group.apis.get() == source


@pytest.mark.django_db
def test_a_model_does_not_see_an_api_that_is_not_attached(source):
    user = ContentType.objects.get_for_model(User)
    group = ContentType.objects.get_for_model(Group)
    source.models.add(user)

    assert list(group.apis.all()) == []
    assert list(user.apis.all()) == [source]
