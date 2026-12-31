"""Former import path. The API client now lives in ``providerkit.api``."""

from providerkit.api import (
    ApiError,
    ApiProvider,
    Client,
    Description,
    DescriptionError,
    ForbiddenAddress,
    Problem,
    ReadError,
    Record,
    Service,
    Trial,
    UnreachableApi,
    provider_class,
)

__all__ = [
    "ApiError",
    "ApiProvider",
    "Client",
    "Description",
    "DescriptionError",
    "ForbiddenAddress",
    "Problem",
    "ReadError",
    "Record",
    "Service",
    "Trial",
    "UnreachableApi",
    "provider_class",
]
