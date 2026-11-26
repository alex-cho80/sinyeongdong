"""Adapter contract for public-data sources.

DTOs carry only fields published by public registers: there are deliberately no
owner/contact fields anywhere in this module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Generic, Protocol, TypeVar

T = TypeVar("T")


class AdapterError(Exception):
    """Non-transient adapter failure (bad key, malformed response ...). Aborts the run."""


class TransientAdapterError(AdapterError):
    """Retryable failure: HTTP 429/5xx, timeouts, connection resets."""


class NoAdapterError(Exception):
    """No adapter is registered for the connection's service kind."""


class UnsafeEndpointError(Exception):
    """Endpoint failed the SSRF guard."""


@dataclass(frozen=True)
class ConnectionConfig:
    provider: str
    endpoint: str
    api_key: str = field(repr=False)
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # not a pytest class

    ok: bool
    message: str
    latency_ms: int


@dataclass(frozen=True)
class Page(Generic[T]):
    items: list[T]
    next_page: int | None


@dataclass(frozen=True)
class ParcelDTO:
    pnu: str
    address: str | None
    jimok: str | None
    area_m2: Decimal | None
    source: str


@dataclass(frozen=True)
class BuildingDTO:
    register_id: str
    mgmt_bld_no: str | None
    name: str | None
    main_use_name: str | None
    etc_use_text: str | None
    floors: int | None
    total_floor_area_m2: Decimal | None
    household_count: int | None
    dwelling_count: int | None
    parcel_pnus: tuple[str, ...]
    source: str


class PublicDataAdapter(Protocol):
    def test_connection(self, conn: ConnectionConfig) -> TestResult: ...

    def fetch_parcels(
        self, conn: ConnectionConfig, page: int, page_size: int
    ) -> Page[ParcelDTO]: ...

    def fetch_buildings(
        self, conn: ConnectionConfig, page: int, page_size: int
    ) -> Page[BuildingDTO]: ...
