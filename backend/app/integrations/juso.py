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
# A lot token: "214", "214-15", "산3-1" (or "산" "3-1" as two tokens). The real jibunAddr often
# carries the building name AFTER the lot ("… 신영동 214-15 부영빌라"), so the FIRST lot-shaped
# token is the lot — never the end of the string.
_LOT_TOKEN = re.compile(r"^(산)?(\d+)(?:-(\d+))?$")


def _lot_from_jibun(jibun: str | None) -> tuple[bool | None, int | None, int | None]:
    toks = (jibun or "").split()
    for k, tok in enumerate(toks):
        m = _LOT_TOKEN.match(tok)
        if not m:
            continue
        mountain = bool(m.group(1)) or (k > 0 and toks[k - 1] == "산")
        return mountain, int(m.group(2)), int(m.group(3)) if m.group(3) else 0
    return None, None, None


def _lot_pnu(bd_mgt: str | None, mountain: bool | None) -> str | None:
    """The lot's PNU from the 건물관리번호: its first 19 digits are 법정동코드(10) + 산 구분
    (1 일반 / 2 산, as in the PNU; seen live: 1111018600 1 0214 0015 for 신영동 214-15) + 본번(4)
    + 부번(4). Used only when it agrees with mtYn (when present); otherwise None."""
    if not bd_mgt or len(bd_mgt) < 19 or not bd_mgt[:19].isdigit() or bd_mgt[10] not in "12":
        return None
    if mountain is not None and (bd_mgt[10] == "2") != mountain:
        return None
    return bd_mgt[:19]


def _to_dto(item: dict) -> AddressDTO:
    adm = s(item.get("admCd"))
    jibun = s(item.get("jibunAddr"))
    j_mt, j_main, j_sub = _lot_from_jibun(jibun)
    mt = s(item.get("mtYn"))
    mountain = (mt == "1") if mt is not None else j_mt
    main = i(item.get("lnbrMnnm"))
    sub = i(item.get("lnbrSlno"))  # 부번: an explicit response field (docs/04 §1)
    if main is None:
        main = j_main
    if sub is None:
        sub = j_sub if j_main is not None and j_main == main else None
    bd_mgt = s(item.get("bdMgtSn"))
    return AddressDTO(
        road_address=s(item.get("roadAddr")),
        jibun_address=jibun,
        building_name=s(item.get("bdNm")),
        building_mgmt_no=bd_mgt,
        adm_cd=adm,
        sigungu_cd=adm[:5] if adm and len(adm) >= 5 else None,
        mountain=mountain,
        main_no=main,
        sub_no=sub,
        pnu=_lot_pnu(bd_mgt, mountain),
    )


def on_lot(a: AddressDTO, pnu: str) -> bool:
    """True when this result is exactly the PNU's lot: by the bdMgtSn-derived PNU when there is
    one (most reliable), else by 법정동코드 + 산 + 본번 + 부번 (never a neighbouring lot)."""
    if len(pnu) != 19 or not pnu.isdigit() or pnu[10] not in "12":
        return False
    if a.pnu:
        return a.pnu == pnu
    return (a.adm_cd == pnu[:10] and a.mountain is (pnu[10] == "2")
            and a.main_no == int(pnu[11:15]) and a.sub_no == int(pnu[15:19]))


def match_address(items: list[AddressDTO], pnu: str) -> AddressDTO | None:
    """The single search result that is exactly this PNU's lot, else None.

    PNU = 법정동코드(10) + 대장구분(1: 토지대장, 2: 임야대장=산) + 본번(4) + 부번(4).
    """
    hits = [a for a in items if on_lot(a, pnu)]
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
