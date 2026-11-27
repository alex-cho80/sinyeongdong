"""도로명주소 검색 API (행정안전부 주소기반산업지원서비스) adapter.

Spec: docs/04-public-api-research.md §1. Endpoint (admin-configured), documented as
``https://business.juso.go.kr/addrlink/addrLinkApi.do``; auth ``confmKey`` query param;
JSON envelope ``results.common`` / ``results.juso``. Errors arrive as HTTP 200 with
``common.errorCode`` != "0".
"""

from __future__ import annotations

import re
import time

from app.integrations.base import (
    AdapterError,
    AddressDTO,
    ConnectionConfig,
    FatalAdapterError,
    Page,
    TestResult,
    TransientAdapterError,
)
from app.integrations.common import (
    BaseHttpAdapter,
    as_list,
    i,
    provider_error,
    raise_unrecognised,
    s,
)

MAX_PAGE_SIZE = 100  # not documented; conservative cap

_FATAL = {"E0001", "E0014"}  # unapproved key / expired development key
_TRANSIENT = {"-999"}  # 시스템에러
# E0005..E0013, E0015: problems with the search term -> non-retriable AdapterError
_TAIL = re.compile(r"(\d+)(?:-(\d+))?\s*$")


def _to_dto(item: dict) -> AddressDTO:
    adm = s(item.get("admCd"))
    jibun = s(item.get("jibunAddr"))
    sub = None
    m = _TAIL.search(jibun or "")
    if m:
        sub = int(m.group(2)) if m.group(2) else 0
    mt = s(item.get("mtYn"))
    return AddressDTO(
        road_address=s(item.get("roadAddr")),
        jibun_address=jibun,
        building_name=s(item.get("bdNm")),
        building_mgmt_no=s(item.get("bdMgtSn")),
        adm_cd=adm,
        sigungu_cd=adm[:5] if adm and len(adm) >= 5 else None,
        mountain=None if mt is None else mt == "1",
        main_no=i(item.get("lnbrMnnm")),
        sub_no=sub,
    )


def match_address(items: list[AddressDTO], pnu: str) -> AddressDTO | None:
    """The single search result that is exactly this PNU's lot, else None.

    PNU = 법정동코드(10) + 대장구분(1: 토지대장, 2: 임야대장=산) + 본번(4) + 부번(4).
    """
    if len(pnu) != 19 or not pnu.isdigit() or pnu[10] not in "12":
        return None
    adm, mountain = pnu[:10], pnu[10] == "2"
    main, sub = int(pnu[11:15]), int(pnu[15:19])
    hits = [
        a for a in items
        if a.adm_cd == adm and a.mountain is mountain and a.main_no == main and a.sub_no == sub
    ]
    return hits[0] if len(hits) == 1 else None


class JusoAdapter(BaseHttpAdapter):
    provider = "juso"

    def search(
        self, conn: ConnectionConfig, keyword: str, page: int, page_size: int
    ) -> Page[AddressDTO]:
        size = max(1, min(int(page_size), MAX_PAGE_SIZE))
        page = max(1, int(page))
        data = self._get_json(conn, conn.endpoint, {
            "confmKey": self._key(conn), "currentPage": page, "countPerPage": size,
            "keyword": keyword, "resultType": "json",
        })
        results = data.get("results") if isinstance(data, dict) else None
        common = results.get("common") if isinstance(results, dict) else None
        if not isinstance(common, dict):
            raise_unrecognised(data, self._last_status, conn, "malformed_response:no_results_common")
        code = s(common.get("errorCode")) or ""
        if not code:
            raise_unrecognised(data, self._last_status, conn, "unrecognized_error")
        if code != "0":
            msg = common.get("errorMessage")
            if code in _FATAL:
                raise provider_error(FatalAdapterError, "auth_failed", code, msg, conn)
            if code in _TRANSIENT:
                raise provider_error(TransientAdapterError, "service_error", code, msg, conn)
            raise provider_error(AdapterError, "request_rejected", code, msg, conn)
        items = [_to_dto(x) for x in as_list(results.get("juso")) if isinstance(x, dict)]
        total = i(common.get("totalCount")) or 0
        got = i(common.get("countPerPage")) or size  # what the provider actually used
        more = items and (page - 1) * got + len(items) < total
        return Page(items, page + 1 if more else None, total)

    def test_connection(self, conn: ConnectionConfig) -> TestResult:
        t0 = time.monotonic()
        page = self.search(conn, "세종대로", 1, 1)  # any valid search term
        ms = int((time.monotonic() - t0) * 1000)
        return TestResult(True, f"ok: address search answered ({len(page.items)} item)", ms)
