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


class HttpStatusError(AdapterError):
    """Non-2xx response from ``safe_get``. ``str()`` is only ``http_<status>``; the
    size-capped response ``body`` is kept as an attribute for the adapter layer (which
    must scrub anything it copies into a message) and is never put in the message."""

    def __init__(self, status: int, body: str = "", retry_after: float | None = None) -> None:
        super().__init__(f"http_{status}")
        self.status = status
        self.body = body
        self.retry_after = retry_after  # seconds from a Retry-After header, if any


class TransientHttpStatusError(TransientAdapterError, HttpStatusError):
    """HTTP 429 / 5xx (retryable unless the adapter finds a quota code in the body)."""


class FatalAdapterError(AdapterError):
    """Non-retriable failure of the connection itself (bad/expired key, quota exhausted,
    access denied). A district sync stops using that connection for the rest of the run."""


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
    total: int | None = None  # provider's totalCount, when it reports one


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
    plat_plc: str | None = None  # register's 대지위치 text (used as an address search term)
    # not persisted: used by the sync to decide the 호 (전유부) lookup and to map 호 -> 동
    collective: bool = False  # 대장구분 집합 (regstrGbCdNm "집합" / regstrGbCd "2", unverified)
    dong_name: str | None = None  # 동명칭


@dataclass(frozen=True)
class ExposAreaDTO:
    """One 건축HUB 전유공용면적 row. A 호 may have several rows (floors, 공용 parts): only
    ``exclusive`` rows describe the 호 itself. No owner data exists in this operation."""

    register_unit_id: str  # mgmBldrgstPk of the 전유부 record
    dong: str | None  # 동명칭
    ho: str | None  # 호명칭
    floor_name: str | None  # 층번호명
    area_m2: Decimal | None  # 면적(㎡)
    exclusive: bool  # 전유 (not 공용)
    collective: bool  # 대장구분 집합


@dataclass(frozen=True)
class AddressDTO:
    """One road-name address search result (주소기반산업지원서비스). No owner data exists."""

    road_address: str | None
    jibun_address: str | None
    building_name: str | None
    building_mgmt_no: str | None
    adm_cd: str | None  # 행정구역코드 (10 digits = 법정동코드)
    sigungu_cd: str | None  # admCd[:5]
    mountain: bool | None  # mtYn
    main_no: int | None  # lnbrMnnm (fallback: the first lot token of jibunAddr)
    sub_no: int | None  # lnbrSlno (fallback: the first lot token of jibunAddr, see docs/04)
    pnu: str | None = None  # bdMgtSn[:19] when consistent with mtYn (the lot's PNU)


@dataclass(frozen=True)
class AttachedJibunDTO:
    """건축HUB 부속지번: the register ``register_id`` also stands on ``attached_pnu``."""

    register_id: str
    main_pnu: str | None
    attached_pnu: str | None  # None when the attached lot cannot be expressed as a PNU


class PublicDataAdapter(Protocol):
    def test_connection(self, conn: ConnectionConfig) -> TestResult: ...

    def fetch_parcels(
        self, conn: ConnectionConfig, page: int, page_size: int
    ) -> Page[ParcelDTO]: ...

    def fetch_buildings(
        self, conn: ConnectionConfig, page: int, page_size: int
    ) -> Page[BuildingDTO]: ...
