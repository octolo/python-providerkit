"""ProviderKit - Generic provider management library."""

from importlib.metadata import version

__version__ = version("providerkit")

from .cli import main
from .helpers import get_providers
from .helpers.load import (
    autodiscover_providers,
    load_providers_from_config,
    load_providers_from_json,
)
from .kit import ProviderBase
from .kit.config import ConfigMixin
from .kit.cost import CostMixin
from .kit.fallback import (
    DepositedFile,
    Fallback,
    FallbackMeans,
    FallbackMixin,
    FileMeans,
    Outcome,
    call_with_fallback,
)
from .kit.package import PackageMixin
from .kit.source_file import InvalidFile, check_file
from .kit.urls import UrlsMixin

PROVIDERKIT_FIELDS_BACKEND = {
    "backend": {
        "label": "Backend display name",
        "description": "Backend display name",
        "format": "str",
    },
    "backend_name": {
        "label": "Simple backend name (e.g., nominatim)",
        "description": "Simple backend name (e.g., nominatim)",
        "format": "str",
    },
}

PROVIDERKIT_FIELDS_SERVICES = {
    "name": {
        "label": "Service name",
        "description": "Service name",
        "format": "str",
    },
    "fields": {
        "label": "Service fields",
        "description": "Service fields",
        "format": "dict",
    },
    "description": {
        "label": "Service description",
        "description": "Service description",
        "format": "str",
    },
}

__all__ = [
    "ProviderBase",
    "ConfigMixin",
    "CostMixin",
    "DepositedFile",
    "Fallback",
    "FallbackMeans",
    "FallbackMixin",
    "FileMeans",
    "InvalidFile",
    "Outcome",
    "PackageMixin",
    "UrlsMixin",
    "autodiscover_providers",
    "call_with_fallback",
    "check_file",
    "get_providers",
    "load_providers_from_config",
    "load_providers_from_json",
    "main",
]
