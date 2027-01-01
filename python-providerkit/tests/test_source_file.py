"""A file that cannot be what was asked of a source is refused."""

from __future__ import annotations

import io
import zipfile

import pytest

from providerkit import Fallback, InvalidFile, ProviderBase, check_file

PAGE = b"""\xef\xbb\xbf
<!-- cache --><!DOCTYPE html>
<html><head><title>Site en cours
de maintenance &amp; plus</title></head></html>"""


def _archive() -> bytes:
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("a.txt", "a" * 1000)
    return content.getvalue()


class _Provider(ProviderBase):
    name = "files"
    display_name = "Files"
    _default_services_cfg = {"rates": {"label": "Rates", "fields": {}}}
    unreachable_errors = (KeyError,)
    content = b""

    def rates(self):
        self.check_source_file(io.BytesIO(self.content), "https://example.org/r.json")
        return self.content

    def find_fallback(self, service_name, *args, **kwargs):
        return Fallback(b"kept")


@pytest.mark.parametrize("name", ["", "https://example.org/a.zip?b=c.html", "a.csv"])
def test_a_web_page_is_refused_whatever_was_asked(name) -> None:
    with pytest.raises(InvalidFile, match="“Site en cours de maintenance & plus”"):
        _Provider().check_source_file(io.BytesIO(PAGE), name)


@pytest.mark.parametrize(
    ("content", "name"),
    [
        (b"", ""),
        (_archive()[:-30], "a.ZIP"),
        (b"Too many requests", "a.zip"),
        (b"<error/>", "a.json"),
        (b"Forbidden", "a.xml"),
        ("Forbidden".encode("utf-16"), "a.xml"),
        ("<html></html>".encode("utf-16"), "a.csv"),
        (b"{}", "a.parquet"),
    ],
)
def test_a_file_of_another_type_is_refused(content, name) -> None:
    with pytest.raises(InvalidFile):
        _Provider().check_source_file(io.BytesIO(content), name)


@pytest.mark.parametrize(
    ("content", "name"),
    [
        (_archive(), "a.zip"),
        (_archive(), "api/export"),
        (b'\xef\xbb\xbf\n {"a": 1}', "a.json"),
        ('{"a": 1}'.encode("utf-16"), "a.json"),
        (b"<?xml version='1.0'?><html-list/>", "a.xml"),
        (b"a,b\n<html>,1\n", "a.csv"),
        (b"anything", "a.unknown"),
        (PAGE, "a.html"),
    ],
)
def test_other_files_are_accepted(content, name) -> None:
    _Provider().check_source_file(io.BytesIO(content), name)


def test_a_provider_can_say_what_it_expects() -> None:
    class Pages(_Provider):
        source_file_type = ".html"

    class Archives(_Provider):
        source_file_type = ".zip"

        def check_source_file(self, file, name=""):
            super().check_source_file(file, name)
            if "b.txt" not in zipfile.ZipFile(file).namelist():
                raise InvalidFile("b.txt is missing.")

    Pages().check_source_file(io.BytesIO(PAGE), "a.json")
    with pytest.raises(InvalidFile, match="not a complete"):
        Archives().check_source_file(io.BytesIO(b"{}"), "a.json")
    with pytest.raises(InvalidFile, match=r"b\.txt"):
        Archives().check_source_file(io.BytesIO(_archive()))


def test_a_refused_file_leads_to_the_fallback() -> None:
    provider = _Provider()
    provider.content = PAGE
    outcome = provider.call_service_with_fallback("rates")
    assert outcome.value == b"kept"
    assert isinstance(outcome.error, InvalidFile)
    provider.content = b"{}"
    assert provider.call_service_with_fallback("rates").value == b"{}"


def test_outside_a_provider() -> None:
    check_file(io.BytesIO(b"[1]"), ".json")
    with pytest.raises(InvalidFile):
        check_file(io.BytesIO(PAGE))
