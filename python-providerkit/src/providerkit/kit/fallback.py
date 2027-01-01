"""Ask a source first, then what the provider has to replace it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, BinaryIO, ClassVar
from urllib.parse import urlsplit

from .source_file import InvalidFile, check_file

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date


@dataclass(frozen=True)
class Fallback:
    """What replaces the answer of a source that cannot be reached."""

    value: Any
    #: Where it comes from, in the words of the provider: a file, a mirror, a database.
    origin: str = ""
    #: The day when the source said so, if it is known.
    day: date | None = None


@dataclass(frozen=True)
class Outcome:
    """An answer that says where it comes from."""

    value: Any
    #: What replaced the source. None if the source itself answered.
    fallback: Fallback | None = None
    #: Why the source could not be reached, if it was replaced.
    error: Exception | None = None

    @property
    def is_fallback(self) -> bool:
        return self.fallback is not None


@dataclass(frozen=True)
class FallbackMeans:
    """A means that a provider has to replace its source, such as a mirror."""

    name: str
    label: str
    description: str = ""


@dataclass(frozen=True)
class FileMeans(FallbackMeans):
    """A file that someone can give to the provider."""

    #: The accepted extensions, such as ``(".csv", ".zip")``. Any file if empty.
    extensions: tuple[str, ...] = ()

    def accepts(self, filename: str) -> bool:
        return not self.extensions or filename.lower().endswith(
            tuple(extension.lower() for extension in self.extensions)
        )


@dataclass(frozen=True)
class DepositedFile:
    """A file given to a provider, wherever it is stored."""

    #: Opens the file to read its bytes.
    open: Callable[[], BinaryIO]
    origin: str = ""
    day: date | None = None


def call_with_fallback(
    ask: Callable[[], Any],
    find_fallback: Callable[[], Fallback | None],
    errors: tuple[type[Exception], ...] = (OSError,),
) -> Outcome:
    """Return the answer of ``ask``, or the fallback if it raises one of ``errors``.

    ``find_fallback`` is only called when it is needed. If it has nothing, the error of
    the source is raised. Any other error is a mistake that must not be hidden. The
    failures of the network, those of ``requests`` included, are all ``OSError``.
    """
    try:
        return Outcome(ask())
    except errors as error:
        found = find_fallback()
        if found is None:
            raise
        return Outcome(found.value, found, error)


class FallbackMixin:
    """Mixin for the providers that can do without their source for a while."""

    #: The errors that mean that the source cannot be reached.
    unreachable_errors: tuple[type[Exception], ...] = (OSError,)
    #: The means that ``find_fallback()`` can use, for those who look after the provider.
    fallback_means: tuple[FallbackMeans, ...] = ()
    #: The extension of what the source sends, such as ``".zip"``, if its name does not say
    #: it or is wrong. ``".html"`` if web pages are expected.
    source_file_type: str = ""
    _fallback_file_finders: ClassVar[
        list[Callable[[Any, str], DepositedFile | None]]
    ] = []

    @classmethod
    def register_fallback_file_finder(
        cls, finder: Callable[[Any, str], DepositedFile | None]
    ) -> None:
        """Register where the deposited files are, such as Django storage.

        The finder receives the provider and the name of the means. It returns the file, or
        None if it has none.
        """
        if finder not in cls._fallback_file_finders:
            cls._fallback_file_finders.append(finder)

    def fallback_file(self, name: str) -> DepositedFile | None:
        """The file deposited for the means ``name``, to be read by ``find_fallback()``."""
        for finder in self._fallback_file_finders:
            found = finder(self, name)
            if found is not None:
                return found
        return None

    def check_fallback_file(self, name: str, file: BinaryIO) -> None:
        """Raise ``ValueError`` if ``file`` cannot be used for the means ``name``.

        It is called before the file is deposited. Override this to read it.
        """

    def check_source_file(self, file: BinaryIO, name: str = "") -> None:
        """Raise ``InvalidFile`` if ``file`` cannot be what was asked of the source.

        ``name`` is the name or the address of the file, if it has one: its extension says
        which type to expect, unless ``source_file_type`` does. ProviderKit does not call
        it: whoever receives the file does, before keeping it. The answer of an API is
        checked in the same way, with ``io.BytesIO(response.content)``.

        Override this to accept more, or to refuse more after ``super()``.
        """
        suffix = PurePosixPath(urlsplit(name).path).suffix
        check_file(file, self.source_file_type or suffix)

    def describe_fallback(self, means: FallbackMeans) -> Fallback | None:
        """What ``means`` holds now: its origin and its day. None if it holds nothing.

        The value is not needed. Override this for a means that is not a file.
        """
        if isinstance(means, FileMeans):
            file = self.fallback_file(means.name)
            if file is not None:
                return Fallback(None, file.origin, file.day)
        return None

    def find_fallback(
        self, _service_name: str, *_args: Any, **_kwargs: Any
    ) -> Fallback | None:
        """What replaces the source for this call, or None.

        Only the provider knows its means: a file, a mirror, a database. Override this to
        try them, in the order that suits it.
        """
        return None

    def call_service_with_fallback(
        self, service_name: str, *args: Any, **kwargs: Any
    ) -> Outcome:
        """Like ``call_service()``, but use ``find_fallback()`` if the source is down.

        What replaces the source is not cached as a result of the service: the next call
        asks the source again. An ``InvalidFile`` always leads to the fallback.
        """
        call_service: Callable[..., Any] = getattr(self, "call_service")  # noqa: B009
        return call_with_fallback(
            lambda: call_service(service_name, *args, **kwargs),
            lambda: self.find_fallback(service_name, *args, **kwargs),
            (*self.unreachable_errors, InvalidFile),
        )
