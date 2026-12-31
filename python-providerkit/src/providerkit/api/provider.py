"""A ProviderKit provider whose behaviour is its configuration."""

import copy
import hashlib
import inspect
import time
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit

from providerkit import ProviderBase

from .client import ApiError, Client, UnreachableApi, public_address
from .description import Description, DescriptionError, bind_service
from .records import (
    Problem,
    ReadError,
    Record,
    find_records,
    has_records_path,
    list_paths,
    look_up,
    map_record,
    parse,
)

MAX_PAGES = 5000
MAX_BYTES = 200 << 20
_NO_DATE = (1980, 1, 1, 0, 0, 0)
_PROVIDER_CLASSES: dict[type, type] = {}


@dataclass(frozen=True)
class Trial:
    """What the first answer gives."""

    #: Some records taken at regular intervals, or what is wrong with them.
    items: list[Record | Problem]
    #: How many records the first answer has.
    found: int
    skipped: int
    #: Paths of the first record, with their values.
    paths: list[tuple[str, str]]


class ApiProvider(ProviderBase):
    """Calls the API that ``config`` describes. See ``Description`` for its entries.

    ProviderKit can load it from a JSON file, like any other provider. The key is given apart, in
    ``secret``: it is never read from ``config``, so that a description can be shown and shared.
    """

    name = "api"
    display_name = "Web API"
    description = "A web API described with data"
    #: Not ``ApiError``: a fallback must not hide a wrong key, address or description.
    unreachable_errors = (UnreachableApi,)
    provider_key = "key"
    config_keys = [item.name for item in fields(Description)]
    config_defaults = {
        "params": {},
        "headers": {},
        "auth": {"kind": "none", "name": ""},
        "format": "json",
        "delimiter": ",",
        "encoding": "utf-8-sig",
        "records": "",
        "pagination": {
            "kind": "none",
            "param": "",
            "start": 1,
            "size_param": "",
            "size": 0,
            "path": "",
            "total": "",
        },
        "pause": 0,
        "fields": {},
        "rules": [],
        "services": {},
    }
    _default_services_cfg = {
        "sample": {
            "label": "Sample",
            "description": "Some records of the first answer, with their fields",
            "format": "list",
            "fields": {},
        },
    }
    secret = ""  # nosec B105
    #: Hosts that may be private, or without https.
    trusted_hosts: frozenset[str] = frozenset()
    #: Callables registered by the project, keyed by the hook name of a service.
    hooks: dict[str, Any] = {}

    def __init__(self, **kwargs):
        hooks = kwargs.pop("hooks", None)
        super().__init__(**kwargs)
        if hooks is not None:
            self.hooks = dict(hooks)
        self._install_services()

    def configure(self, config: dict[str, Any], *, replace: bool = False) -> Any:
        super().configure(config, replace=replace)
        self._install_services()
        return self

    def _install_services(self):
        """Expose each declared service under the same name as a local provider."""
        services = self.describe_api().services
        cfg = copy.deepcopy(getattr(type(self), "services_cfg", {}) or {})
        cfg.setdefault(
            "sample",
            {
                "label": "Sample",
                "description": "Some records of the first answer, with their fields",
                "format": "list",
                "fields": {},
            },
        )
        reserved = self._reserved_service_names()
        for name, service in services.items():
            if name in reserved:
                raise DescriptionError(name, "is already a method of this provider.")
            if name not in cfg:
                cfg[name] = {
                    "label": name,
                    "description": name,
                    "format": "list" if service.result != "one" else "dict",
                    "fields": {
                        field: {"label": field, "description": field, "format": "str"}
                        for field in service.fields
                    },
                }
            setattr(self, name, self._service_method(name))
        self.services_cfg = cfg
        self._associate_mapped_fields(services)
        self.clear_services_cache()
        if hasattr(self, "_service_results_cache"):
            del self._service_results_cache

    def _reserved_service_names(self) -> set[str]:
        declared = {"sample"}
        for cls in type(self).__mro__:
            declared.update(getattr(cls, "services_cfg", {}) or {})
            declared.update(getattr(cls, "_default_services_cfg", {}) or {})
        reserved = set()
        for cls in type(self).__mro__:
            reserved.update(name for name in dir(cls) if not name.startswith("_"))
        return reserved - declared

    def _associate_mapped_fields(self, services):
        """A base that left associations empty reads the names the mapping already produced."""
        if self.fields_associations:
            return
        names = {field for service in services.values() for field in service.fields}
        if names:
            self.fields_associations = {name: name for name in names}

    def _service_method(self, name):
        arguments = self.describe_api().services[name].arguments

        def method(*args, **kwargs):
            return self.run_service(name, *args, **kwargs)

        method.__name__ = name
        method.__signature__ = inspect.Signature(
            [
                inspect.Parameter(
                    argument.name, inspect.Parameter.POSITIONAL_OR_KEYWORD
                )
                for argument in arguments
            ]
        )
        return method

    def run_service(self, name: str, *args: Any, **kwargs: Any) -> Any:
        """Call one declared service and return the same shape as a local provider."""
        api = self.describe_api()
        service = api.services.get(name)
        if service is None:
            raise DescriptionError(name, "is not a service of this API.")
        arguments = dict(kwargs)
        for argument, value in zip(service.arguments, args, strict=False):
            if argument.name in arguments:
                raise DescriptionError(name, f"{argument.name} was given twice.")
            arguments[argument.name] = value
        if len(args) > len(service.arguments):
            raise DescriptionError(name, "has too many arguments.")
        if service.hook:
            hook = self.hooks.get(service.hook)
            if not callable(hook):
                raise ApiError(f"The hook '{service.hook}' is not registered.")
            return hook(self, name, **arguments)
        bound = bind_service(api, service, arguments)
        rows = self._service_records(bound)
        if service.result == "values":
            return [row[service.value] for row in rows]
        if service.result == "one":
            return rows[0] if rows else None
        return rows

    def _service_records(self, api: Description) -> list[dict[str, Any]]:
        rows = []
        number = 0
        found = False
        with self._client(api) as client:
            if api.pagination.kind == "none":
                documents = [parse(_ask(client, api.url, api.params), api)]
            else:
                documents = (document for _content, document in _pages(client, api))
            for document in documents:
                if has_records_path(document, api.records):
                    found = True
                for raw in find_records(document, api.records):
                    number += 1
                    item = map_record(api, raw, number)
                    if item is None:
                        continue
                    if isinstance(item, Problem):
                        raise ReadError(item.reason)
                    rows.append(dict(item.values))
        if not found:
            raise ReadError(f"The answer has no record at '{api.records}'.")
        return rows

    def describe_api(self) -> Description:
        # Only what was given to this provider: environment variables have no say, because
        # whoever chooses the name of the provider would choose which ones are sent.
        return Description.load(self.config)

    @property
    def address(self) -> str:
        """The address with its parameters, without the key."""
        api = self.describe_api()
        if not api.params:
            return api.url
        return (
            f"{api.url}{'&' if urlsplit(api.url).query else '?'}{urlencode(api.params)}"
        )

    def _client(self, api, **options):
        return Client(
            api.auth,
            self.secret,
            api.headers,
            trusted_hosts=self.trusted_hosts,
            **options,
        )

    def fetch(self, path: Path) -> str:
        """Write the answers to ``path`` and return its SHA-256.

        It is the answer itself, or an archive of the answers of an API with pages. The same
        answers always give the same file.
        """
        api = self.describe_api()
        with self._client(api) as client:
            if api.pagination.kind == "none":
                path.write_bytes(_ask(client, api.url, api.params))
            else:
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                    for number, (content, _) in enumerate(_pages(client, api), 1):
                        entry = zipfile.ZipInfo(f"{number:05}.{api.format}", _NO_DATE)
                        entry.compress_type = zipfile.ZIP_DEFLATED
                        archive.writestr(entry, content)
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()

    def read(self, path: Path) -> Iterator[Record | Problem]:
        """The records of a file written by ``fetch``, without those that the rules skip."""
        api = self.describe_api()
        number = 0
        found = False
        for content in _contents(api, path):
            document = parse(content, api)
            if has_records_path(document, api.records):
                found = True
            for raw in find_records(document, api.records):
                number += 1
                item = map_record(api, raw, number)
                if item is not None:
                    yield item
        if not found:
            raise ReadError(f"The answer has no record at '{api.records}'.")

    def try_out(self, limit: int = 10, service: str = "") -> Trial:
        """Ask for the first answer only, quickly, and show what it gives."""
        api = self.describe_api()
        if service:
            declared = api.services.get(service)
            if declared is None:
                raise DescriptionError(service, "is not a service of this API.")
            if declared.arguments:
                raise DescriptionError(
                    service, "needs its arguments before it can be tried."
                )
            if declared.hook:
                raise DescriptionError(service, "is read by a hook, not by this trial.")
            api = bind_service(api, declared, {})
        with self._client(
            api, attempts=1, max_wait=0, timeout=20, max_duration=30
        ) as client:
            if api.pagination.kind == "none":
                document = parse(_ask(client, api.url, api.params), api)
            else:
                _, document = next(_pages(client, api))
            raws = find_records(document, api.records)
            if not raws:
                raise ReadError(
                    f"The answer has no record at '{api.records}'. It holds: {_outline(document)}"
                )
        items, skipped = [], 0
        for number, raw in enumerate(raws, 1):
            item = map_record(api, raw, number)
            if item is None:
                skipped += 1
            else:
                items.append(item)
        # The first records often look alike: one country, or groups of countries.
        if len(items) > limit:
            items = [items[len(items) * number // limit] for number in range(limit)]
        return Trial(items, len(raws), skipped, list_paths(raws[0]))

    def sample(self, limit: int = 10) -> list[dict[str, Any]]:
        """ProviderKit service: some records of the first answer, as dictionaries."""
        return [
            dict(item.values)
            for item in self.try_out(limit).items
            if type(item) is Record
        ]


def provider_class(base: type | None = None) -> type[ApiProvider]:
    """``ApiProvider``, or a subclass that also inherits ``base``.

    The base stays first, so its normalization wins over ``ProviderBase``. The API description
    stays the configuration, even when the base declares other keys.
    """
    if base is None or base is ApiProvider:
        return ApiProvider
    if not isinstance(base, type) or not issubclass(base, ProviderBase):
        raise TypeError("The base must be a ProviderKit provider class.")
    if issubclass(base, ApiProvider):
        return base
    found = _PROVIDER_CLASSES.get(base)
    if found is None:
        found = type(
            f"{base.__name__}Api",
            (base, ApiProvider),
            {"config_keys": list(ApiProvider.config_keys)},
        )
        _PROVIDER_CLASSES[base] = found
    return found


def _ask(client, url, params, *, may_end=False):
    """The content of the answer, or None if there is nothing there and ``may_end``."""
    answer = client.get(url, params)
    if may_end and answer.status == 404:
        return None
    if answer.status >= 400:
        start = client.clean(answer.content[:300].decode("utf-8", "replace")).strip()
        raise ApiError(f"{public_address(url)}: HTTP {answer.status}. {start}")
    return answer.content


def _pages(client, api) -> Iterator[tuple[bytes, Any]]:
    """Every answer, as it came and parsed."""
    paging = api.pagination
    url, params, position, former = api.url, dict(api.params), paging.start, None
    size = 0
    if paging.size_param:
        params[paging.size_param] = str(paging.size)
    for number in range(1, MAX_PAGES + 1):
        if number > 1:
            time.sleep(api.pause)
        if paging.kind in ("page", "offset"):
            params[paging.param] = str(position)
        # Without a total, some APIs say "not found" after the last page.
        counts = paging.kind in ("page", "offset") and not paging.total
        content = _ask(client, url, params, may_end=counts and number > 1)
        if content is None:
            return
        size += len(content)
        if size > MAX_BYTES:
            raise ApiError(f"The pages are larger than {MAX_BYTES} bytes.")
        if content == former:
            raise ApiError(
                "Two pages are the same. Check the page parameter, or say where the answer gives "
                "the total."
            )
        document, former = parse(content, api), content
        records = len(find_records(document, api.records))
        if not records and number > 1:
            return
        yield content, document
        if paging.kind in ("page", "offset"):
            position += 1 if paging.kind == "page" else paging.size
            if paging.total and position >= _total(document, paging):
                return
            continue
        following = look_up(document, paging.path)
        if following in (None, "", False):
            return
        if not isinstance(following, str | int):
            raise ReadError(f"'{paging.path}' does not hold what comes next.")
        if paging.kind == "cursor":
            params[paging.param] = str(following)
        else:
            url, params = urljoin(url, str(following)), {}
            home = urlsplit(api.url)
            if urlsplit(url)[:2] == (
                "http",
                home.netloc,
            ):  # A server behind a proxy says so.
                url = urlsplit(url)._replace(scheme=home.scheme).geturl()
            if urlsplit(url)[:2] != home[:2]:
                raise ApiError("The address of the next page is on another site.")
    raise ApiError(f"More than {MAX_PAGES} pages.")


def _total(document, paging):
    """The first position after the last page."""
    try:
        total = int(look_up(document, paging.total))
    except (TypeError, ValueError):
        raise ReadError(f"'{paging.total}' does not hold a number.") from None
    return paging.start + total


def _contents(api, path):
    if api.pagination.kind == "none":
        yield path.read_bytes()
        return
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            yield archive.read(name)


def _outline(document):
    if isinstance(document, Mapping):
        return ", ".join(map(str, list(document)[:20]))
    if isinstance(document, list):
        first = document[0] if document else None
        inside = (
            f", the first with {_outline(first)}" if isinstance(first, Mapping) else ""
        )
        return f"a list of {len(document)}{inside}"
    return "a single value"
