from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable

    from providerkit.kit import ProviderBase


class ProviderListExecute:
    """Execute providers."""

    def execute_providers(
        self, command: str, first: bool = False, *args, **kwargs
    ) -> tuple[list[dict[str, Any]], str]:
        """Execute each provider."""
        get_providers_func: Callable[..., list[ProviderBase]] = cast(
            "Callable[..., list[ProviderBase]]", getattr(self, "get_providers")
        )
        load_kwargs = dict(kwargs)
        load_kwargs.setdefault("lib_name", "providerkit")
        providers = get_providers_func(**load_kwargs)
        if not providers:
            raise RuntimeError("No providers available")
        pv_executed: list[dict[str, Any]] = []
        last_provider = None

        for provider in providers:
            last_provider = provider
            stop = self._execute_provider(
                provider, command, first, pv_executed, *args, **kwargs
            )
            if stop:
                break
        self._store_execution(
            command, first, pv_executed, last_provider, *args, **kwargs
        )
        return pv_executed, last_provider.name if last_provider else ""

    def _execute_provider(
        self,
        provider: ProviderBase,
        command: str,
        first: bool,
        pv_executed: list[dict[str, Any]],
        *args,
        **kwargs,
    ) -> bool:
        indexes = (
            provider.get_config_indexes()
            if hasattr(provider, "get_config_indexes")
            else [1]
        )
        previous = getattr(provider, "config_index", 1)
        try:
            for config_index in indexes:
                if (
                    self._call_provider(
                        provider, command, config_index, pv_executed, *args, **kwargs
                    )
                    and first
                ):
                    return True
        finally:
            if hasattr(provider, "use_config_index"):
                provider.use_config_index(previous)
        return False

    def _call_provider(
        self,
        provider: ProviderBase,
        command: str,
        config_index: int,
        pv_executed: list[dict[str, Any]],
        *args,
        **kwargs,
    ) -> bool:
        if hasattr(provider, "use_config_index"):
            provider.use_config_index(config_index)
        row = {
            "name": provider.name,
            "provider": provider,
            "config_index": config_index,
        }
        try:
            provider.call_service(command, *args, **kwargs)
        except Exception as e:
            row["error"] = str(e)
            pv_executed.append(row)
            return False
        pv_executed.append(row)
        return True

    def _store_execution(
        self,
        command: str,
        first: bool,
        pv_executed: list[dict[str, Any]],
        last_provider: ProviderBase | None,
        *args,
        **kwargs,
    ) -> None:
        if not hasattr(self, "_service_results_cache"):
            self._service_results_cache: dict[str, Any] = {}
        if not hasattr(self, "_get_hash_service_args"):

            def _get_hash_service_args(*_args, **_kwargs):
                return ""

            self._get_hash_service_args = _get_hash_service_args
        self._service_results_cache[command] = {
            "hash": self._get_hash_service_args(command, first, *args, **kwargs),
            "result": pv_executed,
            "last_provider": last_provider.name if last_provider else "",
            "kwargs": kwargs,
        }
