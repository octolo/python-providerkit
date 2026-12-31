"""Ask a source first, then what the provider has to replace it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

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
        asks the source again.
        """
        call_service: Callable[..., Any] = getattr(self, "call_service")  # noqa: B009
        return call_with_fallback(
            lambda: call_service(service_name, *args, **kwargs),
            lambda: self.find_fallback(service_name, *args, **kwargs),
            self.unreachable_errors,
        )
