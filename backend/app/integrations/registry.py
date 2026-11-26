"""Adapter registry keyed by service kind.

Task 9B registers real adapters with ``register_adapter`` (e.g. from its own module's
import side effect); the runner never needs editing.
"""

from __future__ import annotations

from collections.abc import Callable

from app.integrations.base import NoAdapterError, PublicDataAdapter
from app.integrations.mock import MockAdapter
from app.models import ServiceKind

AdapterFactory = Callable[[str | None], PublicDataAdapter]

_FACTORIES: dict[ServiceKind, AdapterFactory] = {
    ServiceKind.MOCK: lambda provider: MockAdapter(),
}


def register_adapter(kind: ServiceKind, factory: AdapterFactory | None) -> None:
    """Register (or with ``None`` remove) the factory for a service kind."""
    if factory is None:
        _FACTORIES.pop(kind, None)
    else:
        _FACTORIES[kind] = factory


def get_adapter(service_kind: ServiceKind, provider: str | None) -> PublicDataAdapter:
    factory = _FACTORIES.get(ServiceKind(service_kind))
    if factory is None:
        raise NoAdapterError(str(getattr(service_kind, "value", service_kind)))
    return factory(provider)
