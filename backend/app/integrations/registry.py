"""Adapter registry keyed by service kind.

Task 9B registers real adapters with ``register_adapter`` (e.g. from its own module's
import side effect); the runner never needs editing.
"""

from __future__ import annotations

from collections.abc import Callable

from app.integrations.base import NoAdapterError, PublicDataAdapter
from app.integrations.bld_hub import BldHubAdapter
from app.integrations.juso import JusoAdapter
from app.integrations.land_register import LandRegisterAdapter
from app.integrations.mock import MockAdapter
from app.models import ServiceKind

AdapterFactory = Callable[[str | None], PublicDataAdapter]

# Task 9B: the three verified public-data services (docs/04-public-api-research.md).
# CUSTOM stays unregistered (NoAdapterError -> "no_adapter_for_service_kind").
_FACTORIES: dict[ServiceKind, AdapterFactory] = {
    ServiceKind.MOCK: lambda provider: MockAdapter(),
    ServiceKind.ADDRESS: lambda provider: JusoAdapter(),
    ServiceKind.BUILDING_REGISTER: lambda provider: BldHubAdapter(),
    ServiceKind.LAND_REGISTER: lambda provider: LandRegisterAdapter(),
}


_DEFAULTS = dict(_FACTORIES)


def register_adapter(kind: ServiceKind, factory: AdapterFactory | None) -> None:
    """Register a factory for a service kind; ``None`` restores the built-in default
    (or removes the registration when the kind has none, e.g. CUSTOM)."""
    if factory is None:
        if kind in _DEFAULTS:
            _FACTORIES[kind] = _DEFAULTS[kind]
        else:
            _FACTORIES.pop(kind, None)
    else:
        _FACTORIES[kind] = factory


def get_adapter(service_kind: ServiceKind, provider: str | None) -> PublicDataAdapter:
    factory = _FACTORIES.get(ServiceKind(service_kind))
    if factory is None:
        raise NoAdapterError(str(getattr(service_kind, "value", service_kind)))
    return factory(provider)
