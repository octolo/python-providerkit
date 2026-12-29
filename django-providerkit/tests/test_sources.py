import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.urls import reverse

from django_providerkit.sources import ApiAccount, ApiField, ApiParameter, ApiSource
from django_providerkit.secrets import SecretError

ADMIN = "admin:django_providerkit_apisource_"
SECRET = "s3cret-key"


@pytest.fixture
def api(monkeypatch, settings):
    """A local API, and the description of what it gives."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self)
            self.send_response(200)
            self.end_headers()
            rows = [{"at": {"id": "FR"}, "v": 1.5, "s": "A"}, {"at": {}, "v": 2, "s": "A"},
                    {"at": {"id": "DE"}, "v": None, "s": "B"}]  # fmt: skip
            self.wfile.write(json.dumps({"rows": rows}).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    settings.PROVIDERKIT_API_TRUSTED_HOSTS = ["127.0.0.1"]
    yield (
        {
            "name": "numbers",
            "display_name": "Numbers",
            "publisher": "Someone",
            "license": "CC0",
            "license_url": "",
            "citation": "Someone, numbers",
            "site_url": "",
            "documentation_url": "",
            "config": {
                "url": f"http://127.0.0.1:{server.server_port}/data",
                "params": {"format": "json"},
                "headers": {"X-Test": "1"},
                "records": "rows",
                "fields": {
                    "place": {"path": "at.id"},
                    "value": {"path": "v", "type": "decimal"},
                    "status": {"path": "s", "choices": {"A": "sure", "B": "not sure"}},
                },
                "rules": [{"path": "v", "test": "filled"}],
            },
        },
        seen,
    )
    server.shutdown()
    server.server_close()


@pytest.fixture
def source(api, db):
    return ApiSource.load(api[0])


def login(client, *codenames, superuser=False):
    user = get_user_model().objects.create_user(
        "u", is_staff=True, is_superuser=superuser
    )
    user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
    client.force_login(user)


def test_a_configured_provider_inherits_a_registered_base(source, settings):
    settings.PROVIDERKIT_API_BASES = {"countries": "tests.country_base.CountryBase"}
    data = source.export()
    data["base"] = "countries"
    data["config"]["services"] = {
        "list_countries": {
            "fields": {"code": {"path": "at.id", "required": False}},
            "result": "records",
        }
    }
    stored = ApiSource.load(data)
    provider = stored.get_provider()
    assert stored.export()["base"] == "countries"
    assert provider.list_countries()[0]["code"] == "FR"
    normalized = provider.normalize(
        provider.list_countries()[0], provider.services_cfg["list_countries"]
    )
    assert normalized["code"] == "FR"
    assert "sample" in provider.services_cfg

    data["base"] = "missing"
    with pytest.raises(ValidationError, match="base class"):
        ApiSource.load(data)


def test_replacing_a_description_drops_the_previous_services(source):
    data = source.export()
    data["config"]["services"] = {
        "list_countries": {
            "fields": {"code": {"path": "at.id", "required": False}},
            "result": "records",
        }
    }
    stored = ApiSource.load(data)
    exported = stored.export()
    exported["config"].pop("services")
    ApiSource.load(exported)
    assert not ApiSource.objects.get().services.exists()


def test_a_service_name_must_follow_the_core_rule(source):
    from django_providerkit.sources import ApiService

    service = ApiService(source=source, name="Bad Name")
    with pytest.raises(ValidationError, match="list_countries"):
        service.full_clean()


def test_source_clean_sees_a_parameter_that_already_sends_the_key(source):
    account(source, "Main", SECRET, default=True, kind="query")
    source.accounts.update(auth_name="fmt")
    ApiParameter.objects.create(source=source, kind="param", name="fmt", value="json")
    with pytest.raises(ValidationError, match="already a parameter"):
        ApiSource.objects.get().full_clean()


def test_a_malformed_service_url_is_refused(source):
    from django_providerkit.sources import ApiService

    service = ApiService(source=source, name="list_countries", url="not-a-url")
    with pytest.raises(ValidationError, match="https://"):
        service.full_clean()


def test_a_service_argument_must_follow_the_core_rule(source):
    from django_providerkit.sources import ApiService, ApiServiceArgument

    service = ApiService(source=source, name="list_countries")
    service.save()
    argument = ApiServiceArgument(service=service, name="Bad Name")
    with pytest.raises(ValidationError, match="form like query"):
        argument.full_clean()


def test_a_service_parameter_cannot_hold_a_key(source):
    from django_providerkit.sources import ApiService, ApiServiceParameter

    service = ApiService(source=source, name="list_countries")
    service.save()
    parameter = ApiServiceParameter(
        service=service, kind="header", name="Authorization", value="secret"
    )
    with pytest.raises(ValidationError, match="key"):
        parameter.full_clean()


def test_get_provider_can_use_a_later_account_when_the_first_key_is_unreadable(source):
    main = account(source, "Main", SECRET, default=True)
    account(source, "Other", "other-key")
    main.encrypted_secret = "broken"
    main.save()
    assert source.get_provider("Other").secret == "other-key"


def test_a_service_survives_the_database(source, api):
    data = source.export()
    data["config"]["services"] = {
        "list_countries": {
            "fields": {"code": {"path": "at.id", "required": False}},
            "result": "records",
        }
    }
    stored = ApiSource.load(data)
    assert (
        stored.export()["config"]["services"]["list_countries"]["result"] == "records"
    )
    assert stored.get_provider().list_countries()[0]["code"] == "FR"
    again = ApiSource.load(json.loads(json.dumps(stored.export())))
    assert again.export() == stored.export()


def test_a_description_survives_the_database(source):
    exported = source.export()
    again = ApiSource.load(json.loads(json.dumps(exported)))
    assert again.pk == source.pk
    assert again.export() == exported
    assert again.get_digest() == source.get_digest()
    assert exported["config"]["fields"]["status"]["choices"] == {
        "A": "sure",
        "B": "not sure",
    }


def test_the_digest_follows_the_mapping(source):
    before = source.get_digest()
    source.fields.filter(name="value").update(multiplier="1000")
    assert ApiSource.objects.get().get_digest() != before


def test_the_provider_reads_the_records(source, tmp_path):
    provider = source.get_provider()
    provider.fetch(tmp_path / "file")
    good, bad = provider.read(tmp_path / "file")
    assert good.values["place"] == "FR"
    assert "no value at 'at.id'" in bad.reason
    assert (provider.name, provider.license) == ("numbers", "CC0")


def account(source, name, secret, *, default=False, kind="bearer"):
    item = ApiAccount(source=source, name=name, auth_kind=kind, is_default=default)
    item.set_secret(secret)
    item.save()
    return item


def test_the_key_is_encrypted_and_tied_to_its_site(source, settings):
    account(source, "Main", SECRET, default=True)
    stored = ApiSource.objects.get()
    saved = stored.accounts.get()
    assert SECRET not in saved.encrypted_secret
    assert stored.get_provider().secret == SECRET
    assert SECRET not in json.dumps(stored.export())
    assert ApiSource.load(stored.export()).get_provider().secret == SECRET

    former = settings.SECRET_KEY
    settings.SECRET_KEY = "another"
    with pytest.raises(SecretError, match="Type it again"):
        stored.get_provider()
    settings.SECRET_KEY_FALLBACKS = [former]
    assert stored.get_provider().secret == SECRET

    stored.url = "https://attacker.example/"
    with pytest.raises(SecretError, match="was typed for http://127"):
        stored.get_provider()


def test_the_account_form_says_why_the_key_cannot_be_read(source, rf, settings):
    from django_providerkit.admin.sources import ApiAccountForm

    item = account(source, "Main", SECRET, default=True)
    data = {"name": "Main", "auth_kind": "bearer", "auth_name": "", "is_default": "on"}

    moved = ApiAccountForm(data, instance=item)
    moved.request = rf.post("/", {"url": "https://attacker.example/"})
    assert not moved.is_valid()
    assert "was typed for" in moved.errors["secret"][0]
    assert "The site has changed" not in moved.errors["secret"][0]

    settings.SECRET_KEY = "another"
    unread = ApiAccountForm(data, instance=item)
    unread.request = rf.post("/", {"url": source.url})
    assert not unread.is_valid()
    assert "encryption key of this server has changed" in unread.errors["secret"][0]
    assert "The site has changed" not in unread.errors["secret"][0]


def test_an_api_can_keep_several_accounts(source):
    account(source, "Main", SECRET, default=True)
    account(source, "Other", "other-key")
    provider = source.get_provider()
    assert provider.secret == SECRET
    assert provider.get_config_indexes() == [1, 2]
    provider.use_config_index(2)
    assert provider.secret == "other-key"
    assert source.get_provider("Other").secret == "other-key"
    assert source.export()["config"]["auth"] == {"kind": "bearer", "name": ""}
    assert "other-key" not in json.dumps(source.export())
    source.accounts.update(is_default=False)
    assert source.default_account() is None
    assert source.get_provider().secret == ""
    assert source.get_provider("Other").secret == "other-key"


@pytest.mark.parametrize(
    "change",
    [
        {"name": "Not A Code"},
        {"license": ""},
        {"class": "os.system"},
        {"config": {"url": "file:///etc/passwd"}},
        {"config": {"url": "https://example.org", "params": {"api_key": "abc"}}},
        {"config": {"url": "https://example.org", "headers": {"Authorization": "abc"}}},
        {"config": {"url": "https://example.org", "auth": {"kind": "query"}}},
    ],
)
def test_a_wrong_description_changes_nothing(source, change):
    before = source.export()
    with pytest.raises(ValidationError):
        ApiSource.load(before | change)
    assert ApiSource.objects.get().export() == before


def test_the_model_names_the_field_to_correct():
    source = ApiSource(url="https://example.org", pagination_kind="page")
    with pytest.raises(ValidationError) as error:
        source.clean()
    assert list(error.value.message_dict) == ["pagination_param"]
    for wrong in (
        ApiField(name="a", path="x", choices="A: reported"),
        ApiField(name="a"),
        ApiParameter(name="Host", kind="header", value="x"),
    ):
        with pytest.raises(ValidationError):
            wrong.clean()


def form_data(client, source):
    """What a browser would send back from the page of a source."""
    page = client.get(reverse(f"{ADMIN}change", args=[source.pk]))
    data = {}
    formsets = [inline.formset for inline in page.context["inline_admin_formsets"]]
    forms = [page.context["adminform"].form]
    for formset in formsets:
        forms += [formset.management_form, *formset.forms]
    for form in forms:
        for bound in form:
            value = bound.value()
            if (
                value is not None
                and value is not False
                and "__prefix__" not in bound.html_name
            ):
                data[bound.html_name] = value
    return page, data


def account_form(data, **fields):
    return data | {
        "accounts-TOTAL_FORMS": "1",
        "accounts-INITIAL_FORMS": "0",
        "accounts-MIN_NUM_FORMS": "0",
        "accounts-MAX_NUM_FORMS": "1000",
        "accounts-0-name": "Main",
        "accounts-0-auth_kind": "none",
        "accounts-0-auth_name": "",
        "accounts-0-is_default": "on",
        **fields,
    }


def test_the_admin_never_shows_the_key(client, source):
    login(client, superuser=True)
    change = reverse(f"{ADMIN}change", args=[source.pk])
    _, data = form_data(client, source)
    wrong = client.post(change, account_form(data, **{"accounts-0-secret": SECRET}))
    assert "Choose how to send the key" in wrong.text
    assert SECRET not in wrong.text

    answer = client.post(
        change,
        account_form(
            data,
            **{"accounts-0-secret": SECRET, "accounts-0-auth_kind": "bearer"},
        ),
    )
    assert answer.status_code == 302, answer.text
    source.refresh_from_db()
    token = source.accounts.get().encrypted_secret
    assert source.get_provider().secret == SECRET

    page, data = form_data(client, source)
    assert "A key is recorded" in page.text
    assert SECRET not in page.text and token not in page.text
    assert client.post(change, data).status_code == 302
    source.refresh_from_db()
    assert source.accounts.get().encrypted_secret == token

    moved = client.post(change, data | {"url": "https://attacker.example/"})
    assert "was typed for" in moved.text
    assert "The site has changed" not in moved.text
    forgotten = dict(data)
    forgotten["accounts-0-forget_secret"] = "on"
    assert client.post(change, forgotten).status_code == 302
    source.refresh_from_db()
    assert not source.accounts.get().has_secret


def test_the_fields_of_the_project_are_offered(client, source):
    login(client, superuser=True)
    page, _ = form_data(client, source)
    assert '<option value="day">Day</option>' in page.text
    # Not a field of the project, but the source has it already.
    assert '<option value="status" selected>status</option>' in page.text


def test_try_shows_the_records_and_records_nothing(client, source, api):
    url = reverse(f"{ADMIN}try_view", args=[source.pk])
    login(client, "view_apisource")
    assert client.get(url).status_code == 403
    assert not api[1]
    get_user_model().objects.all().delete()
    login(client, "change_apisource", "view_apisource")
    page = client.get(url).text
    assert "holds 3 records" in page
    assert "skip 1 of them" in page
    assert "1.5" in page
    assert "no value at &#x27;at.id&#x27;" in page
    paths = client.get(reverse(f"{ADMIN}paths_view", args=[source.pk])).text
    assert "at.id" in paths
    ApiSource.objects.update(records="nowhere")
    assert "It holds: rows" in client.get(url).text


def test_a_source_travels_as_json(client, source):
    login(client, superuser=True)
    exported = client.get(reverse(f"{ADMIN}export_view", args=[source.pk])).json()
    source.delete()
    load = reverse(f"{ADMIN}load_view")
    assert client.get(load).status_code == 200
    answer = client.post(load, {"description": json.dumps(exported)})
    assert answer.status_code == 302, answer.text
    assert ApiSource.objects.get().export() == exported
    bad = client.post(load, {"description": json.dumps(exported | {"name": "No"})})
    assert "Use a form like my-source" in bad.text


def test_replacing_a_source_needs_the_right_to_change_it(client, source):
    login(client, "add_apisource", "view_apisource")
    data = {"description": json.dumps(source.export() | {"publisher": "Other"})}
    client.post(reverse(f"{ADMIN}load_view"), data)
    source.refresh_from_db()
    assert source.publisher == "Someone"


@pytest.mark.django_db
def test_the_command_loads_files(api, tmp_path, capsys):
    path = tmp_path / "numbers.json"
    path.write_text(json.dumps(api[0]))
    call_command("load_api_source", path)
    assert ApiSource.objects.get().code == "numbers"
    path.write_text("{}")
    with pytest.raises(CommandError):
        call_command("load_api_source", path)


def test_a_source_that_does_not_fit_together_is_shown_again(client, source):
    """What only the saved inlines reveal is said on the form, and nothing is recorded."""
    login(client, superuser=True)
    page, data = form_data(client, source)
    services = {
        "services-TOTAL_FORMS": "1",
        "services-0-name": "list_countries",
        "services-0-result": "values",
        "services-0-value": "nothing",
    }
    changed = data | services | {"display_name": "Typed"}
    answer = client.post(page.request["PATH_INFO"], changed)
    assert answer.status_code == 200
    form = answer.context["adminform"].form
    assert form.non_field_errors() == [
        "services.list_countries.value: must name one of the fields."
    ]
    # What was typed is still there, and the database did not change.
    assert form["display_name"].value() == "Typed"
    assert "list_countries" in answer.text
    source.refresh_from_db()
    assert source.display_name == "Numbers"
    assert not source.services.exists()

    right = changed | {"services-0-result": "records", "services-0-value": ""}
    assert client.post(page.request["PATH_INFO"], right).status_code == 302
    assert source.services.get().name == "list_countries"


def test_a_new_source_that_does_not_fit_together_is_not_recorded(client, source):
    login(client, superuser=True)
    _page, data = form_data(client, source)
    ApiSource.objects.all().delete()
    data = account_form(data) | {
        "code": "other",
        "fields-2-name": "day",
        "accounts-0-auth_kind": "query",
        "accounts-0-auth_name": "format",
    }
    for prefix in ("parameters", "fields", "rules"):
        data[f"{prefix}-INITIAL_FORMS"] = "0"
        for number in range(int(data[f"{prefix}-TOTAL_FORMS"])):
            data.pop(f"{prefix}-{number}-id", None)
            data.pop(f"{prefix}-{number}-source", None)
    answer = client.post(reverse(f"{ADMIN}add"), data)
    assert answer.status_code == 200
    assert "is already a parameter" in answer.text
    assert not ApiSource.objects.exists()


def test_a_service_that_does_not_fit_its_source_is_shown_again(client, source):
    login(client, superuser=True)
    data = {"source": source.pk, "name": "list_countries", "result": "values"}
    data |= {"value": "nothing", "pagination_start": "1", "pagination_size": "0"}
    for prefix in ("arguments", "parameters", "fields", "rules"):
        data |= {f"{prefix}-TOTAL_FORMS": "0", f"{prefix}-INITIAL_FORMS": "0"}
    answer = client.post(reverse("admin:django_providerkit_apiservice_add"), data)
    assert answer.status_code == 200
    assert "must name one of the fields" in answer.text
    assert not source.services.exists()
