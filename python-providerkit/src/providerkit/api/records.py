"""Read the records of an answer, and the values of each record."""

import csv
import io
import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree.ElementTree import ParseError  # nosec B405

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from .description import Description, Field, Rule

_MISSING = object()
_MAX_EXPONENT = 100
_PARENT = "../"
_GROUPED = {
    ".": re.compile(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?"),
    ",": re.compile(r"[+-]?\d{1,3}(\.\d{3})+(,\d+)?"),
}


class ReadError(Exception):
    """The answer does not have the form that the description says."""


@dataclass(frozen=True)
class Record:
    #: Position among all the records of the source, from 1.
    number: int
    values: Mapping[str, Any]


@dataclass(frozen=True)
class Problem:
    number: int
    reason: str
    #: The values that could be read all the same, to tell which record it is.
    values: Mapping[str, Any]


@dataclass(frozen=True)
class Raw:
    """A record as the source gives it, with what surrounds it."""

    value: Any
    #: The objects that contain it, the closest one last.
    parents: tuple[Any, ...] = ()
    document: Any = None


def parse(content: bytes, description: Description) -> Any:
    """The answer as dictionaries, lists and texts."""
    try:
        if description.format == "json":
            return json.loads(
                content, parse_float=Decimal, parse_constant=_refuse_constant
            )
        if description.format == "xml":
            return _element(fromstring(content, forbid_dtd=True))
        text = content.decode(description.encoding)
        rows = csv.DictReader(
            io.StringIO(text, newline=""), delimiter=description.delimiter
        )
        # A line longer than the header has no name for the rest.
        return [
            {name: value for name, value in row.items() if name is not None}
            for row in rows
        ]
    except (
        ValueError,
        ParseError,
        DefusedXmlException,
        csv.Error,
        RecursionError,
    ) as error:
        kind = description.format.upper()
        raise ReadError(f"The answer is not readable as {kind}: {error}") from None


def _refuse_constant(name):
    raise ValueError(f"{name} is not a number")


def _element(element):
    """An XML element: ``@name`` is an attribute, ``#text`` the text beside attributes."""
    found: dict[str, Any] = {
        f"@{_local(name)}": value for name, value in element.items()
    }
    for child in element:
        name, value = _local(child.tag), _element(child)
        if name not in found:
            found[name] = value
        elif isinstance(found[name], list):
            found[name].append(value)
        else:
            found[name] = [found[name], value]
    text = (element.text or "").strip()
    if not found:
        return text
    if text:
        found["#text"] = text
    return found


def _local(name):
    return name.rpartition("}")[2]


def look_up(value: Any, path: str) -> Any:
    """What is at ``path``, such as ``country.names.0``, or None."""
    found = _look_up(value, path.split(".") if path else [])
    return None if found is _MISSING else found


def _look_up(value, parts):
    if not parts:
        return value
    if isinstance(value, dict):
        # A key may hold dots itself.
        for size in range(len(parts), 0, -1):
            key = ".".join(parts[:size])
            if key in value:
                found = _look_up(value[key], parts[size:])
                if found is not _MISSING:
                    return found
    elif (
        isinstance(value, list) and parts[0].isdecimal() and int(parts[0]) < len(value)
    ):
        return _look_up(value[int(parts[0])], parts[1:])
    return _MISSING


def find_records(document: Any, path: str) -> list[Raw]:
    """The records at ``path``. On the way, every item of a list is visited."""
    return list(_walk(document, path.split(".") if path else [], (), document))


def has_records_path(document: Any, path: str) -> bool:
    """Whether ``path`` is present, even when the collection there is empty."""
    return _path_present(document, path.split(".") if path else [])


def _path_present(value: Any, parts: list[str]) -> bool:
    if not parts:
        return value is not None
    if isinstance(value, dict):
        for size in range(len(parts), 0, -1):
            key = ".".join(parts[:size])
            if key in value:
                return _path_present(value[key], parts[size:])
        return False
    if isinstance(value, list):
        if parts[0].isdecimal():
            index = int(parts[0])
            return index < len(value) and _path_present(value[index], parts[1:])
        return any(_path_present(item, parts) for item in value)
    return False


def _walk(value, parts, parents, document) -> Iterator[Raw]:
    if not parts:
        for item in value if isinstance(value, list) else [value]:
            if item not in (None, ""):
                yield Raw(item, parents, document)
    elif isinstance(value, dict):
        for size in range(len(parts), 0, -1):
            key = ".".join(parts[:size])
            if key in value:
                yield from _walk(value[key], parts[size:], (*parents, value), document)
                return
    elif isinstance(value, list):
        if parts[0].isdecimal():
            if int(parts[0]) < len(value):
                yield from _walk(value[int(parts[0])], parts[1:], parents, document)
            return
        for item in value:
            yield from _walk(item, parts, parents, document)


def read_value(raw: Raw, path: str) -> Any:
    """``/x`` starts from the whole answer, and each ``../`` from the object around."""
    if path.startswith("/"):
        return look_up(raw.document, path[1:])
    value, parents = raw.value, raw.parents
    while path.startswith(_PARENT):
        if not parents:
            return None
        path, value, parents = path[len(_PARENT) :], parents[-1], parents[:-1]
    return look_up(value, path)


def _as_text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if isinstance(value, dict | list) else str(value).strip()


def _passes(rule: Rule, raw: Raw) -> bool:
    text = _as_text(read_value(raw, rule.path))
    match rule.test:
        case "filled":
            return text != ""
        case "empty":
            return text == ""
        case "equals":
            return text == rule.value
        case "differs":
            return text != rule.value
    return text in [choice.strip() for choice in rule.value.split("|")]


def _number(text, field: Field):
    if _GROUPED[field.decimal_mark].fullmatch(plain := re.sub(r"[\s']", "", text)):
        plain = plain.replace("," if field.decimal_mark == "." else ".", "")
    if field.decimal_mark == ",":
        if "." in plain:  # Otherwise 1.5 would silently pass for 1,5.
            raise ValueError
        plain = plain.replace(",", ".")
    number = Decimal(plain)
    # 1e999999999 is a short text, but a number that would fill the memory.
    if not number.is_finite() or abs(number.adjusted()) > _MAX_EXPONENT:
        raise ValueError
    multiplier = Decimal(field.multiplier)
    if multiplier != 1:
        number *= multiplier
    if not number.is_finite() or abs(number.adjusted()) > _MAX_EXPONENT:
        raise ValueError
    exponent = number.as_tuple().exponent
    if (
        field.decimals is not None
        and isinstance(exponent, int)
        and -exponent > field.decimals
    ):
        number = round(number, field.decimals)
    return number


def _date(text, field: Field):
    if field.date_format:
        return datetime.strptime(text, field.date_format).date()
    try:
        return date.fromisoformat(text)
    except ValueError:
        return datetime.fromisoformat(text).date()


def convert(field: Field, raw: Raw) -> Any:
    """The value of a field, or None if the source has none. Raises ``ValueError``."""
    text = field.constant or _as_text(read_value(raw, field.path))
    if not text:
        return None
    if field.choices:
        if text not in field.choices:
            raise ValueError(f"'{text[:100]}' is not one of the expected values")
        text = field.choices[text]
    try:
        if field.type == "integer":
            number = _number(text, field)
            if number != number.to_integral_value():
                raise ValueError
            return int(number)
        if field.type == "decimal":
            return _number(text, field)
        if field.type == "date":
            return _date(text, field)
    except (ArithmeticError, InvalidOperation, ValueError):
        raise ValueError(f"'{text[:100]}' cannot be read as {field.type}") from None
    return text


def map_record(
    description: Description, raw: Raw, number: int
) -> Record | Problem | None:
    """The record, what is wrong with it, or None if the rules skip it."""
    reasons, values = [], {}
    for rule in description.rules:
        if not _passes(rule, raw):
            if rule.otherwise == "skip":
                return None
            found = _as_text(read_value(raw, rule.path))[:100]
            wanted = f"{rule.test} {rule.value}".strip()
            reasons.append(f"{rule.path} is '{found}', but the rule is: {wanted}")
    for name, field in description.fields.items():
        try:
            values[name] = convert(field, raw)
        except ValueError as error:
            reasons.append(f"{name}: {error}")
            continue
        if values[name] is None and field.required:
            reasons.append(f"{name}: no value at '{field.path}'")
    if reasons:
        return Problem(number, "; ".join(reasons) + ".", values)
    return Record(number, values)


def list_paths(raw: Raw, limit: int = 200) -> list[tuple[str, str]]:
    """Every path that has a value for this record, with that value, to help to describe it."""
    found: list[tuple[str, str]] = []

    def visit(value, path, skipped=None):
        if len(found) >= limit or value is skipped:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                visit(
                    item,
                    f"{path}{'' if path.endswith('/') or not path else '.'}{key}",
                    skipped,
                )
        elif isinstance(value, list):
            # Lists around the record hold the other records.
            if skipped is None:
                for index, item in enumerate(value[:20]):
                    visit(item, f"{path}{'' if not path else '.'}{index}")
        else:
            found.append((path, _as_text(value)[:200]))

    visit(raw.value, "")
    for level, parent in enumerate(reversed(raw.parents), 1):
        visit(parent, _PARENT * level, raw.value)
    if isinstance(raw.document, list):
        for index, item in enumerate(raw.document[:5]):
            if (
                isinstance(item, dict)
                and item is not raw.value
                and item not in raw.parents
            ):
                visit(item, f"/{index}", raw.value)
    return found
