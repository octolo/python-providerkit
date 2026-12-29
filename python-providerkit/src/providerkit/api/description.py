"""How to call an API and read its answer, as plain data that JSON can hold.

Nothing here is ever executed: a path only looks up keys, and every other choice is one of a
closed list.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from decimal import Decimal, InvalidOperation
from typing import Any, Self, cast
from urllib.parse import parse_qsl, quote, urlsplit

FORMATS = ("json", "csv", "xml")
AUTHENTICATIONS = ("none", "query", "header", "bearer", "basic")
PAGINATIONS = ("none", "page", "offset", "cursor", "next")
TYPES = ("text", "integer", "decimal", "date")
TESTS = ("filled", "empty", "equals", "differs", "one_of")
OUTCOMES = ("skip", "reject")
DECIMAL_MARKS = (".", ",")
RESULTS = ("records", "values", "one")
PLACES = ("path", "param")
_ARGUMENT = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_SERVICE = re.compile(r"[a-z][a-z0-9_]*\Z")
#: Names that hold a key. The key itself is given apart, never in a description.
KEY_NAMES = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "api_key",
        "apikey",
        "key",
        "token",
        "access_token",
        "password",
        "secret",
        "cookie",
    }
)


class DescriptionError(ValueError):
    """The description cannot work. ``where`` names the part to correct."""

    def __init__(self, where: str, message: str):
        self.where = where
        self.message = message
        super().__init__(f"{where}: {message}")


class _Part:
    @classmethod
    def load(cls, data: Any, where: str) -> Self:
        if not isinstance(data, Mapping):
            raise DescriptionError(where, "must be an object.")
        known = {item.name for item in fields(cast(Any, cls))}
        if unknown := sorted(set(map(str, data)) - known):
            raise DescriptionError(where, f"unknown entries: {', '.join(unknown)}.")
        try:
            part = cls(**data)
        except TypeError:
            raise DescriptionError(where, "an entry is missing.") from None
        part.check(where)
        return part

    def check(self, where: str):
        pass


def _one_of(value, allowed, where):
    if value not in allowed:
        raise DescriptionError(where, f"must be one of {', '.join(allowed)}.")


def _texts(value, where):
    if not isinstance(value, Mapping) or not all(
        isinstance(text, str) for pair in value.items() for text in pair
    ):
        raise DescriptionError(where, "must map texts to texts.")


def _text(value, where):
    if not isinstance(value, str):
        raise DescriptionError(where, "must be a text.")


@dataclass(frozen=True, kw_only=True)
class Authentication(_Part):
    """Where the key goes. The key itself is never part of a description."""

    kind: str = "none"
    #: Name of the query parameter or header.
    name: str = ""

    def check(self, where):
        _one_of(self.kind, AUTHENTICATIONS, f"{where}.kind")
        _text(self.name, f"{where}.name")
        if self.kind in ("query", "header") and not self.name:
            raise DescriptionError(
                f"{where}.name", f"is needed to send the key as a {self.kind}."
            )


@dataclass(frozen=True, kw_only=True)
class Pagination(_Part):
    """How to get the following answers.

    ``page`` and ``offset`` count, ``cursor`` sends back a text found in the answer, and
    ``next`` follows an address found in it.
    """

    kind: str = "none"
    #: Query parameter that holds the page, the offset or the cursor.
    param: str = ""
    #: Number of the first page, or first offset.
    start: int = 1
    size_param: str = ""
    size: int = 0
    #: Where the answer gives the next cursor or address.
    path: str = ""
    #: Where the answer gives the number of pages, or of records with ``offset``. Without it,
    #: pages are asked for until one is empty.
    total: str = ""

    def check(self, where):
        _one_of(self.kind, PAGINATIONS, f"{where}.kind")
        for name in ("param", "size_param", "path", "total"):
            _text(getattr(self, name), f"{where}.{name}")
        for name in ("start", "size"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise DescriptionError(f"{where}.{name}", "must be a whole number.")
        needed = {
            "page": ("param",),
            "offset": ("param", "size"),
            "cursor": ("param", "path"),
            "next": ("path",),
        }
        for name in needed.get(self.kind, ()):
            if not getattr(self, name):
                raise DescriptionError(
                    f"{where}.{name}", f"is needed by '{self.kind}'."
                )
        if self.size_param and not self.size:
            raise DescriptionError(
                f"{where}.size", "is needed with the size parameter."
            )


@dataclass(frozen=True, kw_only=True)
class Field(_Part):
    """One value to read from each record, or a constant."""

    path: str = ""
    constant: str = ""
    type: str = "text"
    #: What to replace the texts of the source with. Another text is a problem.
    choices: Mapping[str, str] = field(default_factory=dict)
    #: For a date that is not written like 2026-12-31, such as ``%d/%m/%Y``.
    date_format: str = ""
    decimal_mark: str = "."
    #: For figures given in thousands, for instance.
    multiplier: str = "1"
    #: Round to this number of decimals, for averages given as 81.3048780487805.
    decimals: int | None = None
    #: Whether a record without this value is a problem.
    required: bool = True

    def check(self, where):
        for name in ("path", "constant", "date_format", "multiplier"):
            _text(getattr(self, name), f"{where}.{name}")
        if bool(self.path) == bool(self.constant):
            raise DescriptionError(where, "needs either a path or a constant.")
        _one_of(self.type, TYPES, f"{where}.type")
        _one_of(self.decimal_mark, DECIMAL_MARKS, f"{where}.decimal_mark")
        _texts(self.choices, f"{where}.choices")
        if type(self.required) is not bool:
            raise DescriptionError(f"{where}.required", "must be true or false.")
        if self.decimals is not None and (
            type(self.decimals) is not int or self.decimals < 0
        ):
            raise DescriptionError(
                f"{where}.decimals", "must be a whole number, or null."
            )
        try:
            multiplier = Decimal(self.multiplier)
            usable = multiplier.is_finite() and multiplier != 0
        except InvalidOperation:
            usable = False
            multiplier = None
        if not usable:
            raise DescriptionError(
                f"{where}.multiplier", "must be a number other than 0."
            )
        if multiplier is not None and abs(multiplier.adjusted()) > 100:
            raise DescriptionError(
                f"{where}.multiplier", "must stay within 100 digits."
            )


@dataclass(frozen=True, kw_only=True)
class Rule(_Part):
    """A condition to use a record. Otherwise it is skipped, or reported as a problem."""

    path: str
    test: str
    #: With ``one_of``, the texts are separated by ``|``.
    value: str = ""
    otherwise: str = "skip"

    def check(self, where):
        _text(self.path, f"{where}.path")
        _text(self.value, f"{where}.value")
        if not self.path:
            raise DescriptionError(f"{where}.path", "is needed.")
        _one_of(self.test, TESTS, f"{where}.test")
        _one_of(self.otherwise, OUTCOMES, f"{where}.otherwise")


def _placeholders(url: str) -> set[str]:
    return set(_ARGUMENT.findall(url))


def _sample_url(url: str) -> str:
    return _ARGUMENT.sub("x", url)


@dataclass(frozen=True, kw_only=True)
class Argument(_Part):
    """One service argument, sent as a path piece or as a query parameter."""

    name: str
    place: str = "param"
    #: Parameter name. Empty uses the argument name.
    target: str = ""

    def check(self, where):
        _text(self.name, f"{where}.name")
        _text(self.target, f"{where}.target")
        if not _SERVICE.fullmatch(self.name):
            raise DescriptionError(f"{where}.name", "must be a form like query.")
        _one_of(self.place, PLACES, f"{where}.place")
        if self.target and not _SERVICE.fullmatch(self.target):
            raise DescriptionError(f"{where}.target", "must be a form like query.")


@dataclass(frozen=True, kw_only=True)
class Service:
    """One provider service: where to ask, and how to read the answer."""

    name: str
    #: Empty uses the address of the API.
    url: str = ""
    params: Mapping[str, str] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    format: str = ""
    delimiter: str = ""
    encoding: str = ""
    records: str = ""
    pagination: Pagination | None = None
    pause: float | None = None
    fields: Mapping[str, Field] = field(default_factory=dict)
    rules: tuple[Rule, ...] = ()
    arguments: tuple[Argument, ...] = ()
    result: str = "records"
    #: Field whose values are the result, when ``result`` is ``values``.
    value: str = ""
    #: Name of a hook registered by the project. Empty uses the description.
    hook: str = ""

    @classmethod
    def load(cls, name: str, data: Any) -> Self:
        where = f"services.{name}"
        if not isinstance(data, Mapping):
            raise DescriptionError(where, "must be an object.")
        known = {item.name for item in fields(cast(Any, cls))} - {"name"}
        if unknown := sorted(set(map(str, data)) - known):
            raise DescriptionError(where, f"unknown entries: {', '.join(unknown)}.")
        columns, rules = data.get("fields") or {}, data.get("rules") or []
        arguments = data.get("arguments") or []
        if not isinstance(columns, Mapping):
            raise DescriptionError(f"{where}.fields", "must be an object.")
        if not isinstance(rules, list | tuple):
            raise DescriptionError(f"{where}.rules", "must be a list.")
        if not isinstance(arguments, list | tuple):
            raise DescriptionError(f"{where}.arguments", "must be a list.")
        pagination = data.get("pagination")
        service = cls(
            name=name,
            url=data.get("url", ""),
            params=data.get("params") or {},
            headers=data.get("headers") or {},
            format=data.get("format", ""),
            delimiter=data.get("delimiter", ""),
            encoding=data.get("encoding", ""),
            records=data.get("records", ""),
            pagination=(
                None
                if pagination is None
                else Pagination.load(pagination, f"{where}.pagination")
            ),
            pause=data.get("pause"),
            fields={
                field_name: Field.load(value, f"{where}.fields.{field_name}")
                for field_name, value in columns.items()
            },
            rules=tuple(
                Rule.load(rule, f"{where}.rules.{number}")
                for number, rule in enumerate(rules, 1)
            ),
            arguments=tuple(
                Argument.load(argument, f"{where}.arguments.{number}")
                for number, argument in enumerate(arguments, 1)
            ),
            result=data.get("result", "records"),
            value=data.get("value", ""),
            hook=data.get("hook", ""),
        )
        service.check(where)
        return service

    def check(self, where: str):
        if not _SERVICE.fullmatch(self.name) or self.name == "sample":
            raise DescriptionError(where, "must be a service name like list_countries.")
        self._check_text(where)
        self._check_pause(where)
        _texts(self.params, f"{where}.params")
        _texts(self.headers, f"{where}.headers")
        _check_credential_names(self.params, f"{where}.params")
        _check_credential_names(self.headers, f"{where}.headers")
        _one_of(self.result, RESULTS, f"{where}.result")
        if self.result == "values" and self.value not in self.fields:
            raise DescriptionError(f"{where}.value", "must name one of the fields.")
        if self.hook and not _SERVICE.fullmatch(self.hook):
            raise DescriptionError(f"{where}.hook", "must be a form like search_hook.")
        self._check_arguments(where)

    def _check_text(self, where: str):
        for name in ("url", "delimiter", "encoding", "records", "value", "hook"):
            _text(getattr(self, name), f"{where}.{name}")
        if self.format:
            _one_of(self.format, FORMATS, f"{where}.format")
        if self.delimiter and len(self.delimiter) != 1:
            raise DescriptionError(f"{where}.delimiter", "must be one character.")
        if self.encoding:
            try:
                "".encode(self.encoding)
            except LookupError:
                raise DescriptionError(
                    f"{where}.encoding", "is not a known encoding."
                ) from None

    def _check_pause(self, where: str):
        if self.pause is None:
            return
        if (
            isinstance(self.pause, bool)
            or not isinstance(self.pause, int | float)
            or not 0 <= self.pause <= 60
        ):
            raise DescriptionError(
                f"{where}.pause", "must be a number of seconds from 0 to 60."
            )

    def _check_arguments(self, where: str):
        names = [argument.name for argument in self.arguments]
        if len(names) != len(set(names)):
            raise DescriptionError(f"{where}.arguments", "must not repeat an argument.")
        if self.url:
            _check_url(
                self.url, where=f"{where}.url", placeholders=_placeholders(self.url)
            )
        path_names = {
            argument.name for argument in self.arguments if argument.place == "path"
        }
        found = _placeholders(self.url)
        if found - path_names:
            unknown = ", ".join(sorted(found - path_names))
            raise DescriptionError(f"{where}.url", f"unknown argument: {unknown}.")
        if path_names - found:
            missing = ", ".join(sorted(path_names - found))
            raise DescriptionError(
                f"{where}.arguments", f"{missing} is missing from the address."
            )


def bind_service(
    source: Description, service: Service, arguments: Mapping[str, Any]
) -> Description:
    """The request of one service, with its arguments filled in."""
    given = {
        name: "" if value is None else str(value) for name, value in arguments.items()
    }
    _check_bound_arguments(service, given)
    url, params = _apply_arguments(source, service, given)
    _check_bound_url(source, service, url)
    return Description.load(_bound_description(source, service, url, params))


def _check_bound_arguments(service: Service, given: Mapping[str, str]) -> None:
    declared = {argument.name for argument in service.arguments}
    if extra := sorted(set(given) - declared):
        raise DescriptionError(service.name, f"unknown argument: {', '.join(extra)}.")
    if missing := sorted(declared - set(given)):
        raise DescriptionError(service.name, f"missing argument: {', '.join(missing)}.")


def _apply_arguments(
    source: Description, service: Service, given: Mapping[str, str]
) -> tuple[str, dict[str, str]]:
    url = service.url or source.url
    params = {**source.params, **service.params}
    for argument in service.arguments:
        value = given[argument.name]
        if argument.place == "path":
            url = url.replace("{" + argument.name + "}", quote(value, safe=""))
        else:
            params[argument.target or argument.name] = value
    return url, params


def _check_bound_url(source: Description, service: Service, url: str) -> None:
    if _placeholders(url) or "{" in url or "}" in url:
        raise DescriptionError(
            f"services.{service.name}.url", "still holds an argument."
        )
    home = urlsplit(source.url)
    target = urlsplit(url)
    if (target.scheme, target.hostname, target.port) != (
        home.scheme,
        home.hostname,
        home.port,
    ):
        raise DescriptionError(
            f"services.{service.name}.url", "must stay on the site of the API."
        )


def _bound_description(
    source: Description, service: Service, url: str, params: Mapping[str, str]
) -> dict[str, Any]:
    return {
        "url": url,
        "params": params,
        "headers": {**source.headers, **service.headers},
        "auth": {
            "kind": source.auth.kind,
            "name": source.auth.name,
        },
        "format": service.format or source.format,
        "delimiter": service.delimiter or source.delimiter,
        "encoding": service.encoding or source.encoding,
        "records": service.records
        if service.url or service.records
        else source.records,
        "pagination": _pagination_data(service.pagination or source.pagination),
        "pause": source.pause if service.pause is None else service.pause,
        "fields": {
            name: {
                "path": item.path,
                "constant": item.constant,
                "type": item.type,
                "choices": dict(item.choices),
                "date_format": item.date_format,
                "decimal_mark": item.decimal_mark,
                "multiplier": item.multiplier,
                "decimals": item.decimals,
                "required": item.required,
            }
            for name, item in (service.fields or source.fields).items()
        },
        "rules": [
            {
                "path": rule.path,
                "test": rule.test,
                "value": rule.value,
                "otherwise": rule.otherwise,
            }
            for rule in (service.rules or source.rules)
        ],
    }


def _pagination_data(pagination: Pagination) -> dict[str, Any]:
    return {
        "kind": pagination.kind,
        "param": pagination.param,
        "start": pagination.start,
        "size_param": pagination.size_param,
        "size": pagination.size,
        "path": pagination.path,
        "total": pagination.total,
    }


def _check_url(url: str, *, where: str, placeholders: set[str] | None = None):
    checked = _sample_url(url) if placeholders else url
    try:
        parts = urlsplit(checked)
        parts.port  # noqa: B018 - raises if it is not a number
    except ValueError:
        raise DescriptionError(where, "is not a valid address.") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise DescriptionError(where, "must start with https://.")
    if parts.username is not None or parts.password is not None:
        raise DescriptionError(where, "must not hold a user name or a password.")
    if parts.fragment:
        raise DescriptionError(where, "must not hold a '#'.")
    if placeholders and (
        "{" in (parts.hostname or "") or "}" in (parts.hostname or "")
    ):
        raise DescriptionError(where, "must not hold an argument in the host.")
    _check_credential_names(
        (name for name, _value in parse_qsl(parts.query, keep_blank_values=True)),
        where,
    )
    return parts


def _check_credential_names(names, where: str) -> None:
    for name in names:
        if name.lower() in KEY_NAMES:
            raise DescriptionError(
                where, f"'{name}' looks like a key. Give the key apart."
            )


@dataclass(frozen=True, kw_only=True)
class Description:
    url: str
    params: Mapping[str, str] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    auth: Authentication = field(default_factory=Authentication)
    format: str = "json"
    #: For CSV.
    delimiter: str = ","
    encoding: str = "utf-8-sig"
    #: Where the records are in the answer. Empty if the answer is the list itself.
    records: str = ""
    pagination: Pagination = field(default_factory=Pagination)
    #: Seconds to wait between two requests.
    pause: float = 0
    fields: Mapping[str, Field] = field(default_factory=dict)
    rules: tuple[Rule, ...] = ()
    services: Mapping[str, Service] = field(default_factory=dict)

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> Self:
        """Check a description made of dictionaries, lists, texts and numbers."""
        data = dict(data)
        if unknown := sorted(
            set(data) - {item.name for item in fields(cast(Any, cls))}
        ):
            raise DescriptionError(
                "description", f"unknown entries: {', '.join(unknown)}."
            )
        columns, rules = data.get("fields") or {}, data.get("rules") or []
        services = data.get("services") or {}
        if not isinstance(columns, Mapping):
            raise DescriptionError("fields", "must be an object.")
        if not isinstance(rules, list | tuple):
            raise DescriptionError("rules", "must be a list.")
        if not isinstance(services, Mapping):
            raise DescriptionError("services", "must be an object.")
        description = cls(
            **{
                **data,
                "url": data.get("url", ""),
                "auth": Authentication.load(data.get("auth") or {}, "auth"),
                "pagination": Pagination.load(
                    data.get("pagination") or {}, "pagination"
                ),
                "fields": {
                    name: Field.load(value, f"fields.{name}")
                    for name, value in columns.items()
                },
                "rules": tuple(
                    Rule.load(rule, f"rules.{number}")
                    for number, rule in enumerate(rules, 1)
                ),
                "services": {
                    str(name): Service.load(str(name), value)
                    for name, value in services.items()
                },
            }
        )
        description._check()
        return description

    def _check(self):
        parts = self._check_address()
        self._check_headers()
        self._check_format()
        self._check_pause()
        self._check_auth_parameter(parts)
        self._check_services(parts)

    def _check_address(self):
        for name in ("url", "delimiter", "encoding", "records"):
            _text(getattr(self, name), name)
        parts = _check_url(self.url, where="url")
        if _placeholders(self.url):
            raise DescriptionError("url", "must not hold an argument.")
        _texts(self.params, "params")
        _check_credential_names(self.params, "params")
        return parts

    def _check_headers(self):
        _texts(self.headers, "headers")
        _check_credential_names(self.headers, "headers")
        for name, value in self.headers.items():
            if not name.isascii() or any(char in name + value for char in "\r\n"):
                raise DescriptionError("headers", f"'{name}' is not a valid header.")
            if name.lower() in (
                "host",
                "content-length",
                "transfer-encoding",
                "connection",
            ):
                raise DescriptionError("headers", f"'{name}' cannot be chosen.")

    def _check_format(self):
        _one_of(self.format, FORMATS, "format")
        if len(self.delimiter) != 1:
            raise DescriptionError("delimiter", "must be one character.")
        try:
            "".encode(self.encoding)
        except LookupError:
            raise DescriptionError("encoding", "is not a known encoding.") from None
        if self.format == "csv" and self.pagination.kind in ("cursor", "next"):
            raise DescriptionError(
                "pagination.kind", "a CSV file cannot say what comes next."
            )

    def _check_pause(self):
        if isinstance(self.pause, bool) or not isinstance(self.pause, int | float):
            raise DescriptionError("pause", "must be a number of seconds.")
        if not 0 <= self.pause <= 60:
            raise DescriptionError("pause", "must be from 0 to 60 seconds.")

    def _check_auth_parameter(self, parts):
        # The key would be sent twice, and shown with the address.
        given = {*self.params, *dict(parse_qsl(parts.query, keep_blank_values=True))}
        if self.auth.kind == "query" and self.auth.name in given:
            raise DescriptionError(
                "auth.name",
                f"'{self.auth.name}' is already a parameter: remove it there.",
            )

    def _check_services(self, parts):
        for name, service in self.services.items():
            if name != service.name:
                raise DescriptionError(f"services.{name}", "must use its own name.")
            url = service.url or self.url
            target = urlsplit(_sample_url(url))
            if (target.scheme, target.hostname, target.port) != (
                parts.scheme,
                parts.hostname,
                parts.port,
            ):
                raise DescriptionError(
                    f"services.{name}.url", "must stay on the site of the API."
                )
