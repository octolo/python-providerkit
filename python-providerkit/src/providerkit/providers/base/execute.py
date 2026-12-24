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
            "Callable[..., list[ProviderBase]]", self.get_providers
        )  # type: ignore[attr-defined]
        load_kwargs = dict(kwargs)
        load_kwargs.setdefault("lib_name", "providerkit")
        providers = get_providers_func(**load_kwargs)
        if not providers:
            raise RuntimeError("No providers available")
        pv_executed = []
        last_provider = None

        for provider in providers:
            last_provider = provider
            indexes = (
                provider.get_config_indexes()
                if hasattr(provider, "get_config_indexes")
                else [1]
            )
            previous = getattr(provider, "config_index", 1)
            stop = False
            try:
                for config_index in indexes:
                    if hasattr(provider, "use_config_index"):
                        provider.use_config_index(config_index)
                    try:
                        provider.call_service(command, *args, **kwargs)
                        pv_executed.append(
                            {
                                "name": provider.name,
                                "provider": provider,
                                "config_index": config_index,
                            }
                        )
                        if first:
                            stop = True
                            break
                    except Exception as e:
                        pv_executed.append(
                            {
                                "name": provider.name,
                                "provider": provider,
                                "config_index": config_index,
                                "error": str(e),
                            }
                        )
            finally:
                if hasattr(provider, "use_config_index"):
                    provider.use_config_index(previous)
            if stop:
                break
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
        return pv_executed, last_provider.name if last_provider else ""
