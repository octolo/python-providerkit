from providerkit.providers.base import ProviderListBase

from django_providerkit.fallbacks import FallbackFile
from django_providerkit.sources import (  # noqa: F401
    ApiAccount,
    ApiField,
    ApiParameter,
    ApiRule,
    ApiService,
    ApiServiceArgument,
    ApiServiceField,
    ApiServiceParameter,
    ApiServiceRule,
    ApiSource,
)

from .provider import ProviderkitModel
from .service import ProviderServiceModel, ProviderServiceModelBase
from .define import create_service_provider_model

services_models = []
for svc, cfg in getattr(ProviderListBase, "services_cfg", {}).items():
    model = create_service_provider_model(
        svc, cfg["fields"], "django_providerkit", "name"
    )
    services_models.append(model)
    globals()[str(model.__name__)] = model

__all__ = [
    "FallbackFile",
    "ProviderkitModel",
    "ProviderServiceModel",
    "ProviderServiceModelBase",
    *[str(model.__name__) for model in services_models],
]
