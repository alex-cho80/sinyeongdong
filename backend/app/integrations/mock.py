"""Deterministic synthetic data adapter. Makes no network calls."""

from __future__ import annotations

from decimal import Decimal

from app.integrations.base import (
    BuildingDTO,
    ConnectionConfig,
    Page,
    ParcelDTO,
    TestResult,
)

_SRC = "MOCK"


def _pnu(n: int) -> str:
    # 10-digit synthetic legal-dong code + land type + 4-digit main lot + 4-digit sub lot
    return f"9999010100{1}{n:04d}0000"


_JIMOK = ["대", "대", "전", "대", "대", "답", "대", "대", "잡종지", "대", "대", "도로"]

_PARCELS = [
    ParcelDTO(
        pnu=_pnu(n),
        address=f"가상시 모의구 시험동 {n}번지",
        jimok=_JIMOK[n - 1],
        area_m2=Decimal(80 + n * 12) + Decimal("0.50"),
        source=_SRC,
    )
    for n in range(1, 13)
]


def _b(n, pnus, name, main_use, etc_use, floors, area, hh, dw) -> BuildingDTO:
    return BuildingDTO(
        register_id=f"MOCK-B{n:03d}",
        mgmt_bld_no=f"9999-{n:05d}",
        name=name,
        main_use_name=main_use,
        etc_use_text=etc_use,
        floors=floors,
        total_floor_area_m2=Decimal(area),
        household_count=hh,
        dwelling_count=dw,
        parcel_pnus=tuple(_pnu(p) for p in pnus),
        source=_SRC,
    )


_BUILDINGS = [
    _b(1, [1], "모의주택A", "단독주택", "다가구주택", 3, "212.40", 5, 5),
    _b(2, [2], "모의주택B", "공동주택", "다세대주택", 4, "310.25", 8, 8),
    _b(3, [2], "모의주택C", "공동주택", "연립주택", 4, "298.00", 8, 8),  # 2nd bldg on parcel 2
    _b(4, [3, 4], "모의주택D", "단독주택", "단독주택", 2, "145.80", 1, 1),  # spans 2 parcels
    _b(5, [5], "모의주택E", "공동주택", "다세대주택", 5, "402.10", 12, 12),
    _b(6, [6], "새롬빌라", None, None, 3, "187.00", None, None),  # villa name, no use text
    _b(7, [7], "모의주택G", "단독주택", "다가구주택", 3, "230.60", 6, 6),
    _b(8, [8], "모의주택H", "공동주택", "연립주택", 4, "351.90", 10, 10),
]


def _page(items: list, page: int, page_size: int) -> Page:
    if page < 1 or page_size < 1:
        return Page([], None)
    start = (page - 1) * page_size
    chunk = items[start : start + page_size]
    return Page(list(chunk), page + 1 if start + page_size < len(items) else None)


class MockAdapter:
    provider = "mock"

    def test_connection(self, conn: ConnectionConfig) -> TestResult:
        return TestResult(True, "mock adapter ok", 0)

    def fetch_parcels(self, conn: ConnectionConfig, page: int, page_size: int) -> Page[ParcelDTO]:
        return _page(_PARCELS, page, page_size)

    def fetch_buildings(
        self, conn: ConnectionConfig, page: int, page_size: int
    ) -> Page[BuildingDTO]:
        return _page(_BUILDINGS, page, page_size)
