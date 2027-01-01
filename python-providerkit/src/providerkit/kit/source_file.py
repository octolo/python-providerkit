"""Recognize a file that cannot be what was asked of a source."""

from __future__ import annotations

import html
import re
import zipfile
from typing import BinaryIO

_START = 1 << 14
_PAGES = {".htm", ".html", ".xhtml"}
_ARCHIVES = {".docx", ".jar", ".kmz", ".ods", ".odt", ".pptx", ".xlsx", ".zip"}
#: How the files of some types always start, after any blank.
_STARTS = {
    ".geojson": re.compile(rb"[{\[]"),
    ".gpkg": re.compile(rb"SQLite format 3\0"),
    ".json": re.compile(rb'[{\["\-0-9tfn]'),
    ".parquet": re.compile(rb"PAR1"),
    ".xml": re.compile(rb"<"),
}
_PAGE = re.compile(
    rb"(<\?xml[^>]*>\s*)?(<!--.*?-->\s*)*<(!doctype\s+html|html)[\s>]", re.I | re.S
)
_TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.I | re.S)


class InvalidFile(OSError):
    """The source answered, but not with the file that was asked.

    It is an ``OSError``, like the failures of the network: sites in maintenance often send
    a web page as if it were the file.
    """


def check_file(file: BinaryIO, file_type: str = "") -> None:
    """Raise ``InvalidFile`` if ``file`` is empty, a web page, or not of ``file_type``.

    ``file_type`` is an extension, such as ``".zip"``. Without one, or with one that is not
    known here, only an empty file and a web page are refused. ``".html"`` accepts a page.

    Only the start of the file is read, or the end of an archive: it may still be damaged.
    """
    file_type = file_type.lower()
    file.seek(0)
    start = file.read(_START)
    if not start:
        raise InvalidFile("The file is empty.")
    if start.startswith((b"\xff\xfe", b"\xfe\xff")):
        start = start.decode("utf-16", errors="ignore").encode()
    text = start.removeprefix(b"\xef\xbb\xbf").lstrip()
    if file_type not in _PAGES and _PAGE.match(text):
        title = _TITLE.search(text)
        name = html.unescape(title[1].decode(errors="replace")) if title else ""
        name = " ".join(name.split())
        about = f" titled “{name}”" if name else ""
        raise InvalidFile(f"A web page{about} came instead of the file.")
    expected = _STARTS.get(file_type)
    if (expected and not expected.match(text)) or (
        file_type in _ARCHIVES and not zipfile.is_zipfile(file)
    ):
        raise InvalidFile(f"This is not a complete {file_type} file.")
    file.seek(0)
