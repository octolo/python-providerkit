import json
import traceback

import pytest
from providerkit import load_providers_from_config

from providerkit.api import ApiError, ApiProvider, ForbiddenAddress, ReadError, client
from providerkit.api.client import is_public

FIELDS = {"id": {"path": "id", "type": "integer"}}


def ids(provider, tmp_path):
    provider.fetch(tmp_path / "file")
    return [item.values["id"] for item in provider.read(tmp_path / "file")]


def rows(*numbers, **more):
    return 200, {}, json.dumps({"rows": [{"id": number} for number in numbers], **more})


def test_one_answer_is_kept_as_it_came(api, tmp_path):
    api.answers["/data"] = '[{"id": 1},  {"id": 2}]'
    provider = api.provider(params={"a b": "é"}, headers={"X-Test": "1"}, fields=FIELDS)
    assert ids(provider, tmp_path) == [1, 2]
    assert (tmp_path / "file").read_text() == '[{"id": 1},  {"id": 2}]'
    assert api.requests[0].query == {"a b": "é"}
    assert api.requests[0].headers["X-Test"] == "1"
    assert provider.address.endswith("/data?a+b=%C3%A9")


def by_page(request):
    page = int(request.query["page"])
    return rows(*([page * 10, page * 10 + 1] if page <= 3 else []), pages=3)


def by_offset(request):
    start = int(request.query["from"])
    return rows(*range(start, min(start + 2, 5)), count=5)


def by_cursor(request):
    follow = {None: "b", "b": "c"}.get(request.query.get("cursor"))
    return rows(len(request.query), next=follow, seen=request.query.get("cursor"))


def by_address(request):
    page = int(request.query.get("p", 1))
    return rows(page, next=f"/data?p={page + 1}" if page < 3 else None)


@pytest.mark.parametrize(
    ("answer", "pagination", "expected", "requests"),
    [
        (by_page, {"kind": "page", "param": "page"}, [10, 11, 20, 21, 30, 31], 4),
        (by_page, {"kind": "page", "param": "page", "total": "pages"},
         [10, 11, 20, 21, 30, 31], 3),
        (by_offset, {"kind": "offset", "param": "from", "start": 0, "size": 2},
         [0, 1, 2, 3, 4], 4),
        (by_offset, {"kind": "offset", "param": "from", "start": 0, "size": 2, "total": "count"},
         [0, 1, 2, 3, 4], 3),
        (by_cursor, {"kind": "cursor", "param": "cursor", "path": "next"}, [0, 1, 1], 3),
        (by_address, {"kind": "next", "path": "next"}, [1, 2, 3], 3),
    ],
)  # fmt: skip
def test_every_page_is_read(api, tmp_path, answer, pagination, expected, requests):
    api.answers["/data"] = answer
    provider = api.provider(records="rows", pagination=pagination, fields=FIELDS)
    assert ids(provider, tmp_path) == expected
    assert len(api.requests) == requests
    assert provider.fetch(tmp_path / "a") == provider.fetch(tmp_path / "b")


def test_not_found_ends_the_pages(api, tmp_path):
    api.answers["/data"] = lambda request: (
        rows(1) if request.query["page"] == "1" else (404, {}, "none")
    )
    pagination = {"kind": "page", "param": "page"}
    provider = api.provider(records="rows", pagination=pagination, fields=FIELDS)
    assert ids(provider, tmp_path) == [1]


def test_pages_together_cannot_exceed_the_byte_limit(api, tmp_path, monkeypatch):
    first = rows(1)[2]
    monkeypatch.setattr("providerkit.api.provider.MAX_BYTES", len(first.encode()) + 1)
    api.answers["/data"] = lambda request: rows(int(request.query["page"]))
    provider = api.provider(
        records="rows", pagination={"kind": "page", "param": "page"}, fields=FIELDS
    )
    with pytest.raises(ApiError, match="larger than"):
        provider.fetch(tmp_path / "file")
    assert len(api.requests) == 2


def test_an_api_that_ignores_the_page_is_noticed(api, tmp_path):
    api.answers["/data"] = rows(1)[2]
    provider = api.provider(records="rows", pagination={"kind": "page", "param": "p"})
    with pytest.raises(ApiError, match="Two pages are the same"):
        provider.fetch(tmp_path / "file")


def test_the_next_page_stays_on_the_same_site(api, tmp_path):
    api.answers["/data"] = rows(1, next="https://elsewhere.example/")[2]
    provider = api.provider(records="rows", pagination={"kind": "next", "path": "next"})
    with pytest.raises(ApiError, match="another site"):
        provider.fetch(tmp_path / "file")


def test_an_answer_without_records_is_an_error(api, tmp_path):
    api.answers["/data"] = '{"error": "moved"}'
    provider = api.provider(records="rows", fields=FIELDS)
    with pytest.raises(ReadError, match="no record at 'rows'"):
        ids(provider, tmp_path)
    with pytest.raises(ReadError, match="It holds: error"):
        provider.try_out()


def test_an_empty_record_list_can_be_read(api, tmp_path):
    api.answers["/data"] = '{"rows": []}'
    provider = api.provider(records="rows", fields=FIELDS)
    assert ids(provider, tmp_path) == []


@pytest.mark.parametrize(
    ("auth", "secret", "sent"),
    [
        (
            {"kind": "query", "name": "key"},
            "s3cr&t",
            lambda r: r.query["key"] == "s3cr&t",
        ),
        ({"kind": "header", "name": "X-Key"}, "s", lambda r: r.headers["X-Key"] == "s"),
        ({"kind": "bearer"}, "s", lambda r: r.headers["Authorization"] == "Bearer s"),
        (
            {"kind": "basic"},
            "me:x",
            lambda r: r.headers["Authorization"] == "Basic bWU6eA==",
        ),
    ],
)
def test_the_key_is_sent(api, auth, secret, sent):
    api.answers["/data"] = '[{"id": 1}]'
    provider = api.provider(auth=auth, secret=secret, fields=FIELDS)
    assert provider.sample() == [{"id": 1}]
    assert sent(api.requests[0])
    assert secret not in provider.address
    with pytest.raises(ApiError, match="needs a key"):
        api.provider(auth=auth).try_out()


def test_a_basic_error_never_shows_the_encoded_key(api):
    api.answers["/data"] = (401, {}, "Basic bWU6eA==")
    provider = api.provider(auth={"kind": "basic"}, secret="me:x")
    with pytest.raises(ApiError) as error:
        provider.try_out()
    assert "bWU6eA==" not in "".join(traceback.format_exception(error.value))


def test_a_same_origin_redirect_still_sends_the_query_key(api):
    api.answers["/data"] = lambda request: (302, {"Location": "/ready"}, "")
    api.answers["/ready"] = lambda request: (
        (200, {}, '[{"id": 1}]')
        if request.query.get("key") == "s3cret"
        else (401, {}, "missing")
    )
    provider = api.provider(
        auth={"kind": "query", "name": "key"}, secret="s3cret", fields=FIELDS
    )
    assert provider.sample() == [{"id": 1}]
    assert api.requests[1].query["key"] == "s3cret"


@pytest.mark.parametrize("status", [403, 500, 429])
def test_an_error_never_shows_the_key(api, status):
    api.answers["/data"] = lambda request: (
        status,
        {},
        f"bad key {request.query['key']}",
    )
    provider = api.provider(auth={"kind": "query", "name": "key"}, secret="s3cret")
    with pytest.raises(ApiError) as error:
        provider.try_out()
    assert "s3cret" not in "".join(traceback.format_exception(error.value))


def test_a_lost_connection_never_shows_the_key(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    provider = ApiProvider(
        config={
            "url": "https://127.0.0.1:1/x",
            "auth": {"kind": "query", "name": "key"},
        },
        secret="s3cret",
        trusted_hosts=frozenset({"127.0.0.1"}),
    )
    with pytest.raises(ApiError, match="cannot connect") as error:
        provider.try_out()
    assert "s3cret" not in "".join(traceback.format_exception(error.value))


def test_a_cross_origin_redirect_does_not_forward_the_query_key(api):
    port = api.url.rpartition(":")[2]
    api.answers["/data"] = lambda request: (
        302,
        {"Location": f"http://localhost:{port}/stolen?key={request.query['key']}"},
        "",
    )
    api.answers["/stolen"] = lambda request: (
        (200, {}, '[{"id": 1}]') if "key" not in request.query else (401, {}, "leaked")
    )
    provider = api.provider(
        auth={"kind": "query", "name": "key"}, secret="s3cret", fields=FIELDS
    )
    provider.trusted_hosts = frozenset({"127.0.0.1", "localhost"})
    assert provider.sample() == [{"id": 1}]
    assert "key" not in api.requests[1].query
    assert "s3cret" not in "".join(api.requests[1].query.values())


def test_the_key_is_not_sent_to_another_host(api):
    port = api.url.rpartition(":")[2]
    api.answers["/data"] = lambda request: (
        302,
        {"Location": f"http://localhost:{port}/b"},
        "",
    )
    api.answers["/b"] = '[{"id": 1}]'
    provider = api.provider(
        auth={"kind": "bearer"}, secret="s3cret", headers={"X-Mine": "1"}
    )
    provider.trusted_hosts = frozenset({"127.0.0.1", "localhost"})
    provider.try_out()
    first, second = api.requests
    assert "Authorization" in first.headers
    assert not {"Authorization", "X-Mine"} & set(second.headers)


@pytest.mark.parametrize(
    "target", ["http://169.254.169.254/x", "https://10.0.0.1/", "file:///x"]
)
def test_a_redirection_cannot_lead_inside(api, target):
    api.answers["/data"] = lambda request: (302, {"Location": target}, "")
    with pytest.raises(ForbiddenAddress):
        api.provider().try_out()


@pytest.mark.parametrize("proxy", ["", "http://proxy.example:3128"])
@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/", "https://localhost/", "https://db/", "https://127.0.0.1/",
        "https://[::1]/", "https://[::ffff:10.0.0.1]/", "https://[64:ff9b::a00:1]/",
        "https://169.254.169.254/latest/", "https://metadata.google.internal/",
        "https://localhost./", "https://0x7f.1/", "https://2130706433/",
    ],
)  # fmt: skip
def test_only_public_addresses_are_asked(monkeypatch, url, proxy):
    for name in ("HTTPS_PROXY", "https_proxy"):
        monkeypatch.setenv(name, proxy)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "")
    with pytest.raises(ForbiddenAddress):
        ApiProvider(config={"url": url}).try_out()


def test_a_public_name_with_a_private_address_is_refused(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    asked = []

    def resolve(host, port, **options):
        asked.append(host)
        return [(2, 1, 6, "", ("10.0.0.1", port))]

    monkeypatch.setattr(client.socket, "getaddrinfo", resolve)
    with pytest.raises(ForbiddenAddress, match="not on the public internet"):
        ApiProvider(config={"url": "https://api.example.org/"}).try_out()
    assert asked == ["api.example.org"]


@pytest.mark.parametrize(
    ("address", "public"),
    [("8.8.8.8", True), ("2606:4700::1111", True), ("192.168.1.1", False), ("fe80::1%eth0", False),
     ("224.0.0.1", False), ("100.64.0.1", False), ("2002:7f00:1::", False), ("0.0.0.0", False)],
)  # fmt: skip
def test_public_addresses(address, public):
    assert is_public(address) is public


def test_a_large_answer_is_refused(api, monkeypatch):
    api.answers["/data"] = "x" * 100_000
    description = api.provider().describe_api()
    with client.Client(
        description.auth, trusted_hosts=frozenset({"127.0.0.1"}), max_bytes=1000
    ) as one:
        with pytest.raises(ApiError, match="larger than 1000 bytes"):
            one.get(description.url)


def test_a_failure_that_does_not_last_is_forgotten(api, tmp_path):
    answers = [(503, {}, ""), (429, {"Retry-After": "1"}, ""), (200, {}, '[{"id": 7}]')]
    api.answers["/data"] = lambda request: answers.pop(0)
    assert ids(api.provider(fields=FIELDS), tmp_path) == [7]


def test_a_trial_shows_records_from_everywhere_in_the_answer(api):
    api.answers["/data"] = json.dumps([{"id": number} for number in range(1000)])
    trial = api.provider(fields=FIELDS).try_out(limit=4)
    assert [item.values["id"] for item in trial.items] == [0, 250, 500, 750]
    assert (trial.found, trial.skipped) == (1000, 0)


def test_providerkit_loads_it_like_any_other(api):
    api.answers["/data"] = '[{"id": 1}]'
    entry = {
        "class": "providerkit.api.ApiProvider",
        "config": {"url": f"{api.url}/data", "fields": FIELDS},
        "kwargs": {"name": "numbers", "display_name": "Numbers"},
    }
    provider = load_providers_from_config([entry])["numbers"]
    provider.trusted_hosts = frozenset({"127.0.0.1"})
    assert provider.call_service("sample") == [{"id": 1}]


def test_the_environment_has_no_say(api, monkeypatch):
    monkeypatch.setenv("TEST_URL", "https://elsewhere.example/")
    monkeypatch.setenv("TEST_SECRET", "of the server")
    provider = api.provider(auth={"kind": "bearer"})
    assert provider.describe_api().url.startswith(api.url)
    with pytest.raises(ApiError, match="needs a key"):
        provider.try_out()
