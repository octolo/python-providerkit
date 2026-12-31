"""Ask a source first, then use a local copy if it cannot be reached."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date


@dataclass(frozen=True)
class LocalCopy:
    """What a source said earlier, and the day it did, when it is known."""

    value: Any
    copied_on: date | None = None


@dataclass(frozen=True)
class Outcome:
    """An answer that says where it comes from."""

    value: Any
    #: The copy that was used. None if the source itself answered.
    copy: LocalCopy | None = None
    #: Why the source could not be reached, if a copy was used.
    error: Exception | None = None

    @property
    def is_copy(self) -> bool:
        return self.copy is not None

    @property
    def copied_on(self) -> date | None:
        return self.copy.copied_on if self.copy else None


def call_with_fallback(
    ask: Callable[[], Any],
    find_copy: Callable[[], LocalCopy | None],
    errors: tuple[type[Exception], ...] = (OSError,),
) -> Outcome:
    """Return the answer of ``ask``, or the copy if it raises one of ``errors``.

    ``find_copy`` is only called when it is needed. Without a copy, the error of the
    source is raised. Any other error is a mistake that a copy must not hide. The
    failures of the network, those of ``requests`` included, are all ``OSError``.
    """
    try:
        return Outcome(ask())
    except errors as error:
        copy = find_copy()
        if copy is None:
            raise
        return Outcome(copy.value, copy, error)


class FallbackMixin:
    """Mixin for the providers that can keep copies of what their source says."""

    #: The errors that mean that the source cannot be reached.
    unreachable_errors: tuple[type[Exception], ...] = (OSError,)

    def find_copy(
        self, _service_name: str, *_args: Any, **_kwargs: Any
    ) -> LocalCopy | None:
        """The copy to use for this call, or None. To be overridden by providers."""
        return None

    def call_service_with_fallback(
        self, service_name: str, *args: Any, **kwargs: Any
    ) -> Outcome:
        """Like ``call_service()``, but use ``find_copy()`` if the source is unreachable.

        The copy is not cached as a result of the service: the next call asks the source
        again.
        """
        call_service: Callable[..., Any] = getattr(self, "call_service")  # noqa: B009
        return call_with_fallback(
            lambda: call_service(service_name, *args, **kwargs),
            lambda: self.find_copy(service_name, *args, **kwargs),
            self.unreachable_errors,
        )
