"""Process-wide cache for provider authentication state.

The cached value is whatever the provider needs to stay authenticated: a token,
a refresh token, cookies, or any other payload. The cache does not interpret it.
Storage, expiry, and renewal come from the shared process memory.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from providerkit.kit import memory

_PREFIX = "auth:"


def cached_auth(key: str) -> Any | None:
    """Return the cached authentication state when it is still valid."""
    return memory.get(_PREFIX + key)


def store_auth(key: str, value: Any, ttl: float | None = None) -> None:
    """Store authentication state. ``ttl`` is a number of seconds. None keeps it until dropped."""
    memory.store(_PREFIX + key, value, ttl)


def drop_auth(key: str, value: Any = None) -> None:
    """Drop cached state. When ``value`` is given, drop it only if it is the cached one."""
    memory.drop(_PREFIX + key, value)


def clear_auth_cache() -> None:
    """Drop every cached authentication state in this process."""
    memory.clear_prefix(_PREFIX)


def remember_auth(key: str, load: Callable[[], tuple[Any, float | None]]) -> Any:
    """Return cached authentication state, or load and store it once."""
    return memory.remember(_PREFIX + key, load)
