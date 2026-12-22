"""Process-wide memory for values that can be reused, consumed, or renewed.

A stored value expires after its time to live. Expired entries are removed when
the cache is read or written, so nothing has to run in the background. The cache
belongs to the current process: a restart clears it, and each worker keeps its own.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

_MISSING = object()
_CACHE: dict[str, tuple[Any, float | None]] = {}
_LOCKS: dict[str, threading.Lock] = {}
_GUARD = threading.Lock()


def get(key: str) -> Any | None:
    """Return the stored value when it is still valid."""
    found, value = lookup(key)
    if not found:
        return None
    return value


def lookup(key: str) -> tuple[bool, Any]:
    """Return whether a valid value is stored, and that value."""
    with _GUARD:
        _purge_expired_locked()
        entry = _CACHE.get(key)
        if entry is None:
            return False, None
        return True, entry[0]


def store(key: str, value: Any, ttl: float | None = None) -> None:
    """Store a value. ``ttl`` is a number of seconds. None keeps it until dropped."""
    expires_at = None if ttl is None else time.monotonic() + ttl
    with _GUARD:
        _purge_expired_locked()
        _CACHE[key] = (value, expires_at)


def consume(key: str) -> Any | None:
    """Return the stored value and remove it. None when nothing valid is stored."""
    with _GUARD:
        _purge_expired_locked()
        entry = _CACHE.pop(key, None)
        if entry is None:
            return None
        return entry[0]


def drop(key: str, value: Any = None) -> None:
    """Drop a stored value. When ``value`` is given, drop it only if it is the stored one."""
    with _GUARD:
        entry = _CACHE.get(key)
        if entry is None:
            return
        if value is None or entry[0] == value:
            _CACHE.pop(key, None)


def purge() -> int:
    """Remove expired values and return how many were removed."""
    with _GUARD:
        return _purge_expired_locked()


def clear() -> None:
    """Drop every stored value in this process."""
    with _GUARD:
        _CACHE.clear()


def clear_prefix(prefix: str) -> None:
    """Drop stored values whose key starts with ``prefix``."""
    with _GUARD:
        for key in [key for key in _CACHE if key.startswith(prefix)]:
            _CACHE.pop(key, None)


def remember(key: str, load: Callable[[], tuple[Any, float | None]]) -> Any:
    """Return the stored value, or load and store it. ``load`` returns ``(value, ttl)``."""
    found, value = lookup(key)
    if found:
        return value
    with _lock_for(key):
        found, value = lookup(key)
        if found:
            return value
        loaded, ttl = load()
        store(key, loaded, ttl)
        return loaded


def _lock_for(key: str) -> threading.Lock:
    with _GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


def _purge_expired_locked() -> int:
    now = time.monotonic()
    expired = [
        key
        for key, (_value, expires_at) in _CACHE.items()
        if expires_at is not None and expires_at <= now
    ]
    for key in expired:
        _CACHE.pop(key, None)
    return len(expired)
