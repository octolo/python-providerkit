from datetime import date
from decimal import Decimal

import pytest

from providerkit.api import Description, DescriptionError, Problem, ReadError, Record
from providerkit.api.records import (
    find_records,
    has_records_path,
    list_paths,
    look_up,
    map_record,
    parse,
)

URL = "https://example.org/data"


def read(content, **config):
    api = Description.load({"url": URL, **config})
    raws = find_records(parse(content.encode(), api), api.records)
    items = [map_record(api, raw, number) for number, raw in enumerate(raws, 1)]
    return [item for item in items if item]


def one(value, **field):
    (item,) = read(f'[{{"v": {value}}}]', fields={"v": {"path": "v", **field}})
    return item.values["v"] if type(item) is Record else item.reason


def test_json_with_the_records_beside_the_metadata():
    content = '[{"updated": "2026-07-01"}, [{"c": {"id": "FR"}, "v": 1.50}, {"c": {}, "v": 2}]]'
    good, bad = read(
        content,
        records="1",
        fields={
            "country": {"path": "c.id"},
            "value": {"path": "v", "type": "decimal"},
            "published_on": {"path": "/0.updated", "type": "date"},
            "unit": {"constant": "person"},
        },
    )
    assert good.values == {
        "country": "FR",
        "value": Decimal("1.50"),
        "published_on": date(2026, 7, 1),
        "unit": "person",
    }
    assert type(bad) is Problem
    assert bad.reason == "country: no value at 'c.id'."
    assert bad.values["value"] == 2


def test_a_single_xml_child_is_still_a_record():
    document = parse(
        b'<S><Obs Y="2020"/></S>',
        Description.load({"url": URL, "format": "xml", "records": "Obs"}),
    )
    assert has_records_path(document, "Obs")
    assert len(find_records(document, "Obs")) == 1


def test_xml_with_the_values_of_the_element_around():
    content = """<m:D xmlns:m="urn:x"><m:S ID="a"><Obs Y="2020">x<N>1</N></Obs><Obs Y="2021"/></m:S>
    <m:S ID="b"><Obs Y="2022"/></m:S></m:D>"""
    fields = {"id": {"path": "../@ID"}, "year": {"path": "@Y", "type": "integer"}}
    items = read(content, format="xml", records="S.Obs", fields=fields)
    assert [tuple(item.values.values()) for item in items] == [
        ("a", 2020), ("a", 2021), ("b", 2022),
    ]  # fmt: skip


def test_xml_cannot_declare_entities():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY f SYSTEM "file:///etc/passwd">]><x>&f;&a;</x>'
    with pytest.raises(ReadError):
        read(bomb, format="xml")


def test_csv():
    content = '\ufeffcountry;value.total;note\nFR;"1 234,5";x;extra\nDE;;\n'
    fields = {
        "country": {"path": "country"},
        "value": {"path": "value.total", "type": "decimal", "decimal_mark": ","},
    }
    good, bad = read(content, format="csv", delimiter=";", fields=fields)
    assert good.values["value"] == Decimal("1234.5")
    assert type(bad) is Problem


@pytest.mark.parametrize(
    ("value", "field", "expected"),
    [
        ('"1,234,567.5"', {"type": "decimal"}, Decimal("1234567.5")),
        ('"3,5"', {"type": "decimal"}, "v: '3,5' cannot be read as decimal."),
        (
            '"3.5"',
            {"type": "decimal", "decimal_mark": ","},
            "v: '3.5' cannot be read as decimal.",
        ),
        (
            '"1.234.567,5"',
            {"type": "decimal", "decimal_mark": ","},
            Decimal("1234567.5"),
        ),
        ("12.5", {"type": "decimal", "multiplier": "1000"}, Decimal("12500")),
        (
            "1e60",
            {"type": "decimal", "multiplier": "1e60"},
            "v: '1E+60' cannot be read as decimal.",
        ),
        ("81.3048780487805", {"type": "decimal", "decimals": 2}, Decimal("81.30")),
        ("81.5", {"type": "decimal", "decimals": 2}, Decimal("81.5")),
        ('"NaN"', {"type": "decimal"}, "v: 'NaN' cannot be read as decimal."),
        ("2020.0", {"type": "integer"}, 2020),
        ("2020.5", {"type": "integer"}, "v: '2020.5' cannot be read as integer."),
        (
            '"1e999999999"',
            {"type": "integer"},
            "v: '1e999999999' cannot be read as integer.",
        ),
        ('"2026-12-31T10:00:00Z"', {"type": "date"}, date(2026, 12, 31)),
        (
            '"31/12/2026"',
            {"type": "date", "date_format": "%d/%m/%Y"},
            date(2026, 12, 31),
        ),
        ('"A"', {"choices": {"A": "reported"}}, "reported"),
        (
            '"Z"',
            {"choices": {"A": "reported"}},
            "v: 'Z' is not one of the expected values.",
        ),
        ("null", {"required": False}, None),
        ("true", {}, "true"),
    ],
)
def test_values(value, field, expected):
    assert one(value, **field) == expected


def test_rules_skip_or_reject():
    content = '[{"c": "", "u": "0"}, {"c": "FR", "u": "3"}, {"c": "DE", "u": "0"}]'
    rules = [
        {"path": "c", "test": "filled"},
        {"path": "u", "test": "one_of", "value": "0|1", "otherwise": "reject"},
    ]
    bad, good = read(content, rules=rules, fields={"c": {"path": "c"}})
    assert (bad.number, bad.values) == (2, {"c": "FR"})
    assert "u is '3'" in bad.reason
    assert good == Record(3, {"c": "DE"})


def test_a_path_only_looks_up_data():
    for path in ("__class__", "upper", "a.__class__.__mro__", "a.upper", "a.0"):
        assert look_up({"a": "text"}, path) is None


def test_paths_are_listed_with_their_values():
    document = [
        {"pages": 2},
        {"meta": {"on": "x"}, "rows": [{"a": {"b": 1}}, {"a": 2}]},
    ]
    raw = find_records(document, "1.rows")[0]
    paths = dict(list_paths(raw))
    assert paths == {"a.b": "1", "../meta.on": "x", "/0.pages": "2"}


@pytest.mark.parametrize(
    ("config", "where"),
    [
        ({"url": "ftp://example.org"}, "url"),
        ({"url": "https://user:pass@example.org"}, "url"),
        ({"url": "https://example.org/?api_key=secret"}, "url"),
        ({"params": {"token": "secret"}}, "params"),
        ({"headers": {"Authorization": "secret"}}, "headers"),
        ({"url": "https://example.org:port/"}, "url"),
        ({"code": "import os"}, "description"),
        ({"fields": {"a": {"path": "x", "code": "1"}}}, "fields.a"),
        ({"fields": {"a": {}}}, "fields.a"),
        ({"fields": {"a": {"path": "x", "type": "python"}}}, "fields.a.type"),
        ({"fields": {"a": {"path": "x", "multiplier": "2*3"}}}, "fields.a.multiplier"),
        (
            {"fields": {"a": {"path": "x", "multiplier": "1e200"}}},
            "fields.a.multiplier",
        ),
        ({"fields": {"a": {"path": "x", "decimals": "2"}}}, "fields.a.decimals"),
        ({"rules": [{"path": "x", "test": "matches"}]}, "rules.1.test"),
        ({"rules": [{"path": "x"}]}, "rules.1"),
        ({"headers": {"Host": "internal"}}, "headers"),
        ({"headers": {"X": "a\r\nHost: b"}}, "headers"),
        ({"auth": {"kind": "query"}}, "auth.name"),
        ({"auth": {"kind": "query", "name": "k"}, "url": URL + "?k=1"}, "auth.name"),
        ({"pagination": {"kind": "page"}}, "pagination.param"),
        (
            {"format": "csv", "pagination": {"kind": "next", "path": "x"}},
            "pagination.kind",
        ),
        ({"encoding": "nope"}, "encoding"),
        ({"pause": 3600}, "pause"),
    ],
)
def test_a_wrong_description_names_what_to_correct(config, where):
    with pytest.raises(DescriptionError) as error:
        Description.load({"url": URL, **config})
    assert error.value.where == where
