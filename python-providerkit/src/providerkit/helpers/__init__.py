from __future__ import annotations

import time
from typing import Any

from providerkit.kit import ProviderBase  # noqa: TC001
from providerkit.providers import (
    ProviderListConfig,
    ProviderListFolder,
    ProviderListJson,
    ProviderListPackage,
)

from .load import (
    load_providers_from_config,  # noqa: F401
    load_providers_from_dir,  # noqa: F401
    load_providers_from_json,  # noqa: F401
)


def get_providerkit(
    **kwargs: Any,
) -> ProviderListConfig | ProviderListFolder | ProviderListJson | ProviderListPackage:
    if kwargs.get("config"):
        return ProviderListConfig()
    if kwargs.get("dir_path"):
        return ProviderListFolder()
    if kwargs.get("json"):
        return ProviderListJson()
    lib_name = kwargs.get("lib_name", "providerkit")
    if lib_name != "providerkit":
        from providerkit.helpers.load import _first_existing_json

        if _first_existing_json(lib_name, None) is not None:
            return ProviderListJson()
    return ProviderListPackage()


def get_providers(**kwargs: Any) -> list[ProviderBase]:
    pvk = get_providerkit(**kwargs)
    lib_name = kwargs.pop("lib_name", "providerkit")
    return pvk.get_providers(lib_name=lib_name, **kwargs)


def call_providers(**kwargs: Any) -> list[dict[str, Any]]:
    lib_name = kwargs.pop("lib_name", "providerkit")
    command = kwargs.pop("command", "get_providers")
    first = kwargs.pop("first", False)
    pvs = get_providers(lib_name=lib_name, **kwargs)
    results = []
    for provider in pvs:
        indexes = (
            provider.get_config_indexes()
            if hasattr(provider, "get_config_indexes")
            else [1]
        )
        previous = getattr(provider, "config_index", 1)
        try:
            for config_index in indexes:
                if hasattr(provider, "use_config_index"):
                    provider.use_config_index(config_index)
                start_time = time.time()
                result = {
                    "name": provider.name,
                    "provider": provider,
                    "config_index": config_index,
                }
                try:
                    result["result"] = provider.call_service(command, **kwargs)
                    result["response_time"] = round(
                        time.time() - start_time, 3
                    )  # Time in seconds with 3 decimal places
                    if first:
                        return [result]
                except Exception as e:
                    result["error"] = str(e)
                    result["response_time"] = round(
                        time.time() - start_time, 3
                    )  # Time in seconds with 3 decimal places
                    if not hasattr(provider, "_service_results_cache"):
                        provider._service_results_cache = {}
                    if command not in provider._service_results_cache:
                        provider._service_results_cache[command] = {}
                    provider._service_results_cache[command]["result"] = {
                        "error": str(e)
                    }
                results.append(result)
        finally:
            if hasattr(provider, "use_config_index"):
                provider.use_config_index(previous)
    return results
