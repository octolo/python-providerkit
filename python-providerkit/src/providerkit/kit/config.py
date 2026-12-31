"""Configuration management mixin for providers."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any, cast

_MISSING = object()
_MAX_RESOLVER_CONFIG_INDEX = 32

FIELDS_CONFIG_BASE = {
    "config_status_str": {
        "label": "Config status",
        "description": "Config status",
        "format": "str",
    },
    "config_prefix": {
        "label": "Config prefix",
        "description": "Config prefix",
        "format": "str",
    },
    "config_keys": {
        "label": "Config keys",
        "description": "Config keys",
        "format": "list",
    },
    "missing_config_keys": {
        "label": "Missing config keys",
        "description": "Missing config keys",
        "format": "list",
    },
    "is_config_ready": {
        "label": "Is config ready",
        "description": "Is config ready",
        "format": "bool",
    },
    "config_count": {
        "label": "Config count",
        "description": "Number of configurations",
        "format": "int",
    },
}


class ConfigMixin:
    """Mixin for managing provider configuration."""

    config_keys: list[str] = []
    #: Those of ``config_keys`` that the provider works without, such as the address of a mirror.
    config_optional: list[str] = []
    config_prefix: str = ""
    config_authorized: list[str] = [
        "check_config_keys",
        "get_config_keys",
        "get_missing_config_keys",
    ]
    _config_resolvers: list[Callable[[str, str], Any]] = []

    @classmethod
    def register_config_resolver(cls, resolver: Callable[[str, str], Any]) -> None:
        """Register an external config resolver (e.g. Django settings).

        The resolver receives (provider_name, key) and returns
        the value or None if not found.
        """
        if resolver not in cls._config_resolvers:
            cls._config_resolvers.append(resolver)

    def _init_config(self, config: dict[str, Any] | None = None) -> None:
        if not hasattr(self, "_config"):
            self._config: dict[str, Any] = {}
        if not hasattr(self, "_config_index"):
            self._config_index = 1
        if config is not None:
            filtered = self._filter_config(config)
            self._config = filtered
            self.clear_config_cache()

    def _env_prefixes(self) -> list[str]:
        provider_name = str(getattr(self, "name", "")).upper().replace("-", "_")
        prefixes: list[str] = []
        if self.config_prefix:
            prefixes.append(f"{self.config_prefix}_{provider_name}_")
        prefixes.append(f"{provider_name}_")
        return prefixes

    def _env_config_key_names(self) -> set[str]:
        names: set[str] = set()
        prefixes = self._env_prefixes()
        if self.config_prefix:
            prefixes = prefixes[:1]
        for env_name in os.environ:
            for prefix in prefixes:
                if env_name.startswith(prefix) and len(env_name) > len(prefix):
                    names.add(env_name[len(prefix) :])
        return names

    def _configured_base_keys(self) -> list[str]:
        keys = [str(key) for key in (self.get_config_keys() or []) if key]
        if keys:
            return keys
        raw_keys = {str(name) for name in (getattr(self, "_config", {}) or {})}
        raw_keys.update(
            str(name) for name in (getattr(self, "config_defaults", {}) or {})
        )
        raw_keys.update(self._env_config_key_names())
        bases: list[str] = []
        for name in sorted(raw_keys):
            if not self._is_incremental_name(name, raw_keys):
                bases.append(name)
        return bases

    def _is_incremental_name(self, name: str, names: set[str]) -> bool:
        for base in names:
            if base == name:
                continue
            prefix = f"{base}_"
            if not name.startswith(prefix):
                continue
            suffix = name[len(prefix) :]
            if suffix.isdigit() and int(suffix) >= 2:
                return True
        return False

    def _slot_index_from_name(self, name: str, base_keys: list[str]) -> int | None:
        if name in base_keys:
            return None
        matched: int | None = None
        matched_len = -1
        for base in base_keys:
            prefix = f"{base}_"
            if not name.startswith(prefix) or len(base) <= matched_len:
                continue
            suffix = name[len(prefix) :]
            if suffix.isdigit() and int(suffix) >= 2:
                matched = int(suffix)
                matched_len = len(base)
        return matched

    def _config_key_allowed(self, key: str, base_keys: list[str] | None = None) -> bool:
        keys = (
            list(base_keys) if base_keys is not None else list(self.config_keys or [])
        )
        if not keys:
            return True
        if key in keys:
            return True
        return self._slot_index_from_name(key, keys) is not None

    def _filter_config(self, config: dict[str, Any]) -> dict[str, Any]:
        if not self.config_keys:
            return dict(config)
        return {
            key: value for key, value in config.items() if self._config_key_allowed(key)
        }

    def _env_key_names(self, key: str) -> list[str]:
        provider_name = getattr(self, "name", "")
        provider_name_upper = str(provider_name).upper().replace("-", "_")
        key_upper = key.upper()
        names: list[str] = []
        if self.config_prefix:
            names.append(f"{self.config_prefix}_{provider_name_upper}_{key_upper}")
        names.append(f"{provider_name_upper}_{key_upper}")
        return names

    def _lookup_exact_config(self, key: str) -> Any:
        config = getattr(self, "_config", {})
        if key in config and config.get(key) is not None:
            return config.get(key)

        provider_name = getattr(self, "name", "")
        for resolver in self._config_resolvers:
            value = resolver(provider_name, key)
            if value is not None:
                return value

        for env_key in self._env_key_names(key):
            value = os.getenv(env_key)
            if value is not None:
                return value

        config_defaults = getattr(self, "config_defaults", {})
        if key in config_defaults:
            return config_defaults[key]

        return _MISSING

    def _get_config_or_env(self, key: str, default: Any = None) -> Any:
        index = self.config_index
        if index > 1:
            value = self._lookup_exact_config(f"{key}_{index}")
            if value is not _MISSING and value is not None:
                return value

        value = self._lookup_exact_config(key)
        if value is not _MISSING:
            return value
        return default

    @property
    def config_index(self) -> int:
        """Return the active configuration slot."""
        return int(getattr(self, "_config_index", 1) or 1)

    def use_config_index(self, index: int) -> None:
        """Select the configuration slot used by later lookups."""
        if index < 1:
            raise ValueError("config index must be >= 1")
        self._config_index = index
        self.clear_config_cache()

    def _incremental_indexes_from_mapping(
        self, mapping: dict[str, Any], base_keys: list[str]
    ) -> set[int]:
        found: set[int] = set()
        for name in mapping:
            index = self._slot_index_from_name(str(name), base_keys)
            if index is not None:
                found.add(index)
        return found

    def _incremental_indexes_from_env(self, base_keys: list[str]) -> set[int]:
        found: set[int] = set()
        prefixes = self._env_prefixes()
        for env_name in os.environ:
            for prefix in prefixes:
                if not env_name.startswith(prefix):
                    continue
                remainder = env_name[len(prefix) :]
                upper_keys = [key.upper() for key in base_keys]
                index = self._slot_index_from_name(remainder, upper_keys)
                if index is not None:
                    found.add(index)
        return found

    def _incremental_indexes_from_resolvers(self, base_keys: list[str]) -> set[int]:
        found: set[int] = set()
        if not self._config_resolvers or not base_keys:
            return found
        provider_name = getattr(self, "name", "")
        for index in range(2, _MAX_RESOLVER_CONFIG_INDEX + 1):
            for key in base_keys:
                slot_key = f"{key}_{index}"
                for resolver in self._config_resolvers:
                    if resolver(provider_name, slot_key) is not None:
                        found.add(index)
                        break
                if index in found:
                    break
        return found

    def get_config_indexes(self) -> list[int]:
        """Return configuration slots, always including the unsuffixed slot."""
        base_keys = self._configured_base_keys()
        indexes = {1}
        indexes.update(
            self._incremental_indexes_from_mapping(
                getattr(self, "_config", {}) or {}, base_keys
            )
        )
        indexes.update(
            self._incremental_indexes_from_mapping(
                getattr(self, "config_defaults", {}) or {}, base_keys
            )
        )
        indexes.update(self._incremental_indexes_from_env(base_keys))
        indexes.update(self._incremental_indexes_from_resolvers(base_keys))
        return sorted(indexes)

    @property
    def config_count(self) -> int:
        """Return how many configuration slots are available."""
        return len(self.get_config_indexes())

    def iter_config_slots(self) -> Iterator[Any]:
        """Yield this provider once per configuration slot."""
        previous = self.config_index
        try:
            for index in self.get_config_indexes():
                self.use_config_index(index)
                yield self
        finally:
            self.use_config_index(previous)

    def configure(self, config: dict[str, Any], *, replace: bool = False) -> Any:
        """Update provider configuration."""
        if not hasattr(self, "_config"):
            self._config = {}
        filtered = self._filter_config(config)
        if replace:
            self._config = filtered
        else:
            self._config.update(filtered)
        self.clear_config_cache()
        return self

    def get_config_keys(self) -> list[str]:
        """Get configuration keys."""
        return getattr(self, "config_keys", [])

    @property
    def config(self) -> dict[str, Any]:
        """Access configuration values."""
        if not hasattr(self, "_config"):
            self._config = {}
        return self._config

    def _current_slot_ready(self, config: dict[str, Any] | None = None) -> bool:
        return not self._missing_in_current_slot(config)

    def _missing_in_current_slot(
        self, config: dict[str, Any] | None = None
    ) -> list[str]:
        optional = self.config_optional
        status = self.check_config_keys(config)
        return [
            key
            for key, present in status.items()
            if not present and key not in optional
        ]

    def check_config_keys(
        self, config: dict[str, Any] | None = None
    ) -> dict[str, bool]:
        """Say for each configuration key, required or not, whether it is present."""
        config_defaults = getattr(self, "config_defaults", {})

        if config is not None:
            result: dict[str, bool] = {}
            for key in self.config_keys:
                present = key in config
                if not present:
                    present = key in config_defaults
                if not present:
                    value = self._get_config_or_env(key)
                    present = value is not None
                result[key] = present
            return result

        if hasattr(self, "_config_keys_cache"):
            cached = getattr(self, "_config_keys_cache", {})
            return cast("dict[str, bool]", cached)

        config_to_check = getattr(self, "_config", {})
        cached_result: dict[str, bool] = {}
        index = self.config_index
        for key in self.config_keys:
            present = key in config_to_check
            if not present and index > 1:
                present = f"{key}_{index}" in config_to_check
            if not present:
                present = key in config_defaults
            if not present and index > 1:
                present = f"{key}_{index}" in config_defaults
            if not present:
                value = self._get_config_or_env(key)
                present = value is not None
            cached_result[key] = present
        self._config_keys_cache = cached_result
        return cached_result

    def clear_config_cache(self) -> None:
        """Clear cached config keys check results."""
        if hasattr(self, "_config_keys_cache"):
            delattr(self, "_config_keys_cache")

    def is_config_ready(self, config: dict[str, Any] | None = None) -> bool:
        """Check if all required configuration keys are present."""
        if config is not None:
            return self._current_slot_ready(config)

        previous = self.config_index
        try:
            for index in self.get_config_indexes():
                self.use_config_index(index)
                if self._current_slot_ready():
                    return True
            return False
        finally:
            self.use_config_index(previous)

    def get_missing_config_keys(
        self, config: dict[str, Any] | None = None
    ) -> list[str]:
        """Get the required configuration keys that are missing."""
        if config is None and self.is_config_ready():
            return []
        return self._missing_in_current_slot(config)

    @property
    def missing_config_keys(self) -> list[str]:
        """Get list of missing configuration keys."""
        return self.get_missing_config_keys()

    @property
    def config_status_str(self) -> str:
        """Get status of configuration keys."""
        if self.is_config_ready():
            return "✓"
        missing_keys = self.get_missing_config_keys()
        if not missing_keys:
            return "N/A"
        mk = len(self.config_keys) - len(missing_keys)
        return f"{mk}/{len(self.config_keys)}"
