"""국토교통부 건축HUB 건축물대장정보 서비스 adapter (data.go.kr 15134735).

Spec: docs/04-public-api-research.md §2 (official swagger embedded in the dataset page).
Base endpoint (admin-configured), documented as
``https://apis.data.go.kr/1613000/BldRgstHubService``; operations ``getBrTitleInfo``
(표제부) and ``getBrAtchJibunInfo`` (부속지번); auth ``serviceKey`` query param.
"""

from __future__ import annotations

import time

from app.integrations.base import (
    ExposAreaDTO,
    AdapterError,
    AttachedJibunDTO,
    BuildingDTO,
    ConnectionConfig,
    FatalAdapterError,
    Page,
    TestResult,
    TransientAdapterError,
)
from app.integrations.common import (
    BaseHttpAdapter,
    as_list,
    d,
    i,
    provider_error,
    raise_unrecognised,
    s,
    valid_pnu,
)

TITLE_OP = "getBrTitleInfo"
ATTACHED_OP = "getBrAtchJibunInfo"
# 전유공용면적 (official operationId, data.go.kr 15134735 Swagger; docs/04 §2)
EXPOS_OP = "getBrExposPubuseAreaInfo"


def _is_collective(item: dict) -> bool:
    """대장구분 집합. The Swagger gives only field names (regstrGbCd 대장구분코드 /
    regstrGbCdNm 대장구분코드명); "집합" by name, else code "2" — code mapping UNVERIFIED."""
    nm = s(item.get("regstrGbCdNm"))
    if nm is not None:
        return nm == "집합"
    return s(item.get("regstrGbCd")) == "2"


def _is_exclusive(item: dict) -> bool:
    """전유 (not 공용): by exposPubuseGbCdNm "전유", else code "1" when the name is absent —
    code mapping UNVERIFIED. Anything else is never imported as a 호."""
    nm = s(item.get("exposPubuseGbCdNm"))
    if nm is not None:
        return nm == "전유"
    return s(item.get("exposPubuseGbCd")) == "1"
MAX_ROWS = 100  # maximum not documented: conservative cap

# PNU 대장구분 (부동산종합공부시스템 운영 및 관리규정 별표3: 1 토지대장, 2 임야대장)
# -> 건축HUB platGbCd (0 대지, 1 산, 2 블록); 임야대장 lots carry "산" (시행령 제56조).
_PNU_TO_PLAT = {"1": "0", "2": "1"}
_PLAT_TO_PNU = {v: k for k, v in _PNU_TO_PLAT.items()}

# data.go.kr gateway codes (dataset page "오픈API 에러코드 안내")
_TRANSIENT = {"01", "05", "23"}  # app error, timeout, per-second limit
_FATAL = {"20", "22", "29", "30", "31"}  # denied, daily quota, blocked IP, bad/expired key


def pnu_to_query(pnu: str) -> dict[str, str]:
    """Split a 19-digit PNU into the 건축HUB lot query (see docs/04 §4)."""
    valid_pnu(pnu)
    plat = _PNU_TO_PLAT.get(pnu[10])
    if plat is None:
        raise ValueError("unsupported 대장구분 digit in pnu")
    return {
        "sigunguCd": pnu[0:5], "bjdongCd": pnu[5:10], "platGbCd": plat,
        "bun": pnu[11:15], "ji": pnu[15:19],
    }


def query_to_pnu(sigunguCd: str, bjdongCd: str, platGbCd: str, bun: str, ji: str) -> str:  # noqa: N803
    land = _PLAT_TO_PNU.get(str(platGbCd).strip())
    if land is None:
        raise ValueError("platGbCd cannot be expressed as a PNU")
    parts = [str(x).strip() for x in (sigunguCd, bjdongCd, bun, ji)]
    if not all(p.isdigit() for p in parts):
        raise ValueError("non-numeric lot component")
    sg, bj, b, j = parts
    if len(sg) != 5 or len(bj) != 5 or len(b) > 4 or len(j) > 4:
        raise ValueError("lot component has the wrong length")
    return valid_pnu(f"{sg}{bj}{land}{b.zfill(4)}{j.zfill(4)}")


def _try_pnu(*parts) -> str | None:
    try:
        return query_to_pnu(*[s(p) or "" for p in parts])
    except ValueError:
        return None


def _building(item: dict, fallback_pnu: str | None) -> BuildingDTO | None:
    rid = s(item.get("mgmBldrgstPk"))
    if rid is None:
        return None
    pnu = _try_pnu(item.get("sigunguCd"), item.get("bjdongCd"), item.get("platGbCd"),
                   item.get("bun"), item.get("ji")) or fallback_pnu
    name = " ".join(x for x in (s(item.get("bldNm")), s(item.get("dongNm"))) if x) or None
    return BuildingDTO(
        register_id=rid,
        mgmt_bld_no=rid,
        name=name,
        main_use_name=s(item.get("mainPurpsCdNm")),
        etc_use_text=s(item.get("etcPurps")),
        floors=i(item.get("grndFlrCnt")),
        total_floor_area_m2=d(item.get("totArea")),
        household_count=i(item.get("hhldCnt")),  # 세대수
        dwelling_count=i(item.get("fmlyCnt")),  # 가구수 (다가구주택의 가구)
        parcel_pnus=(pnu,) if pnu else (),
        source="API",
        plat_plc=s(item.get("platPlc")),
        collective=_is_collective(item),
        dong_name=s(item.get("dongNm")),
    )


# Per lot the district sync now makes up to three calls on this gateway (표제부, 부속지번,
# 전유공용면적), and the real gateway answered bursts with 503 / HTML pages: one call per second.
BLD_HUB_MIN_INTERVAL_S = 1.0


class BldHubAdapter(BaseHttpAdapter):
    provider = "datagokr-bldhub"

    def __init__(self, *, min_interval_s: float = BLD_HUB_MIN_INTERVAL_S, **kw) -> None:
        super().__init__(min_interval_s=min_interval_s, **kw)

    def _call(self, conn: ConnectionConfig, op: str, q: dict, page: int, page_size: int):
        rows = max(1, min(int(page_size), MAX_ROWS))
        page = max(1, int(page))
        params = {
            "serviceKey": self._key(conn),
            "sigunguCd": q["sigunguCd"], "bjdongCd": q["bjdongCd"],
            "platGbCd": q["platGbCd"], "bun": q["bun"], "ji": q["ji"],
            "_type": "json", "numOfRows": rows, "pageNo": page,
        }
        data = self._get_json(conn, f"{conn.endpoint.rstrip('/')}/{op}", params)
        if not isinstance(data, dict):
            raise AdapterError("malformed_response:not_object")
        gw = data.get("OpenAPI_ServiceResponse")
        if isinstance(gw, dict):
            hdr = gw.get("cmmMsgHeader") or {}
            gw_code = s(hdr.get("returnReasonCode")) if isinstance(hdr, dict) else None
            if not gw_code:
                raise_unrecognised(data, self._last_status, conn, "unrecognized_error")
            self._raise_for(gw_code, hdr.get("errMsg"), conn)
        root = data.get("response", data)
        header = root.get("header") if isinstance(root, dict) else None
        if not isinstance(header, dict):
            raise_unrecognised(data, self._last_status, conn, "malformed_response:no_header")
        code = s(header.get("resultCode")) or ""
        if not code:
            raise_unrecognised(data, self._last_status, conn, "unrecognized_error")
        if set(code) != {"0"}:
            self._raise_for(code, header.get("resultMsg"), conn)
        body = root.get("body") or {}
        items_obj = body.get("items") if isinstance(body, dict) else None
        raw = as_list(items_obj.get("item")) if isinstance(items_obj, dict) else []
        total = (i(body.get("totalCount")) or 0) if isinstance(body, dict) else 0
        # The provider may ignore numOfRows: prefer the page size it reports, and stop on an
        # empty page. Callers that must not lose items (sync) also count collected items
        # against ``total`` themselves.
        got = (i(body.get("numOfRows")) if isinstance(body, dict) else None) or rows
        items = [x for x in raw if isinstance(x, dict)]
        nxt = page + 1 if raw and (page - 1) * got + len(raw) < total else None
        return items, nxt, total

    @staticmethod
    def _raise_for(code: str, message, conn: ConnectionConfig):
        if code in _TRANSIENT:
            raise provider_error(TransientAdapterError, "service_error", code, message, conn)
        if code in _FATAL:
            raise provider_error(FatalAdapterError, "auth_or_quota", code, message, conn)
        raise provider_error(AdapterError, "request_rejected", code, message, conn)

    def fetch_title(
        self, conn: ConnectionConfig, sigungu_cd: str, bjdong_cd: str, plat_gb_cd: str,
        bun: str, ji: str, page: int, page_size: int,
    ) -> Page[BuildingDTO]:
        q = {"sigunguCd": sigungu_cd, "bjdongCd": bjdong_cd, "platGbCd": plat_gb_cd,
             "bun": bun, "ji": ji}
        items, nxt, total = self._call(conn, TITLE_OP, q, page, page_size)
        fallback = _try_pnu(sigungu_cd, bjdong_cd, plat_gb_cd, bun, ji)
        out = [b for b in (_building(x, fallback) for x in items) if b is not None]
        return Page(out, nxt, total)

    def fetch_attached_jibun(
        self, conn: ConnectionConfig, sigungu_cd: str, bjdong_cd: str, plat_gb_cd: str,
        bun: str, ji: str, page: int, page_size: int,
    ) -> Page[AttachedJibunDTO]:
        q = {"sigunguCd": sigungu_cd, "bjdongCd": bjdong_cd, "platGbCd": plat_gb_cd,
             "bun": bun, "ji": ji}
        items, nxt, total = self._call(conn, ATTACHED_OP, q, page, page_size)
        out = []
        for x in items:
            rid = s(x.get("mgmBldrgstPk"))
            if rid is None:
                continue
            out.append(AttachedJibunDTO(
                register_id=rid,
                main_pnu=_try_pnu(x.get("sigunguCd"), x.get("bjdongCd"), x.get("platGbCd"),
                                  x.get("bun"), x.get("ji")),
                attached_pnu=_try_pnu(x.get("atchSigunguCd"), x.get("atchBjdongCd"),
                                      x.get("atchPlatGbCd"), x.get("atchBun"), x.get("atchJi")),
            ))
        return Page(out, nxt, total)

    def fetch_expos_area(
        self, conn: ConnectionConfig, sigungu_cd: str, bjdong_cd: str, plat_gb_cd: str,
        bun: str, ji: str, page: int, page_size: int,
    ) -> Page[ExposAreaDTO]:
        """ALL 전유공용면적 rows of one lot (전유 and 공용, flagged): filtering here would make
        a page of only 공용 rows look empty and stop the pager early."""
        q = {"sigunguCd": sigungu_cd, "bjdongCd": bjdong_cd, "platGbCd": plat_gb_cd,
             "bun": bun, "ji": ji}
        items, nxt, total = self._call(conn, EXPOS_OP, q, page, page_size)
        out = []
        for x in items:
            rid = s(x.get("mgmBldrgstPk"))
            if rid is None:
                continue
            out.append(ExposAreaDTO(
                register_unit_id=rid, dong=s(x.get("dongNm")), ho=s(x.get("hoNm")),
                floor_name=s(x.get("flrNoNm")), area_m2=d(x.get("area")),
                exclusive=_is_exclusive(x), collective=_is_collective(x),
            ))
        return Page(out, nxt, total)

    def test_connection(self, conn: ConnectionConfig) -> TestResult:
        t0 = time.monotonic()
        # the official swagger sample lot (sigunguCd=11680, bjdongCd=10300, bun=0012)
        page = self.fetch_title(conn, "11680", "10300", "0", "0012", "0000", 1, 1)
        ms = int((time.monotonic() - t0) * 1000)
        return TestResult(True, f"ok: building register answered ({len(page.items)} item)", ms)
