"""국토교통부 토지임야정보(속성정보) adapter — V-World 국가중점데이터 ``ladfrlList``.

Spec: docs/04-public-api-research.md §3. Endpoint (admin-configured), documented as
``https://api.vworld.kr/ned/data/ladfrlList``; auth ``key`` query param (+ optional
``domain``); request ``pnu``, ``format=json``, ``numOfRows``, ``pageNo``.

Owner-related outputs (``posesnSeCode``/``posesnSeCodeNm`` 소유구분, ``cnrsPsnCo`` 공유인수)
and any other unknown field are never read: only pnu, 법정동명+지번, 지목명, 면적 are mapped.

The success envelope is not documented (only the error one was observed, again live on
2026-11-27 with a bogus key: ``{"ladfrlVOList": {"error": "INVALID_KEY", "message": ...}}``);
records are recognised as objects under ``ladfrlVOList`` that carry the documented ``pnu``
field. A BLANK/null ``error`` is not an error (a real key answered with one present and
empty, which used to surface as ``request_rejected:?``). Errors are also read from dict
shapes and the V-World ``response.status == "ERROR"`` envelope (defensive, unverified);
anything unreadable raises a SAFE diagnostic (``common.response_diagnostic``).
"""

from __future__ import annotations

import time

from app.integrations.base import (
    AdapterError,
    ConnectionConfig,
    FatalAdapterError,
    ParcelDTO,
    TestResult,
    TransientAdapterError,
)
from app.integrations.common import (
    BaseHttpAdapter,
    d,
    find_provider_error,
    provider_error,
    raise_unrecognised,
    s,
    valid_pnu,
)

ROOT = "ladfrlVOList"
# Official error table (apiNum=128): INVALID_KEY 등록되지 않은 인증키, INCORRECT_KEY 인증키 정보가
# 올바르지 않음(예: 발급 시 입력한 도메인이 다를 경우), UNAVAILABLE_KEY 일시 사용 불가,
# OVER_REQUEST_LIMIT 일일 제한량 초과, SYSTEM_ERROR / UNKNOWN_ERROR (level 3). Key and quota
# errors are Fatal: a district sync never keeps calling with a refused key.
_AUTH = {"INVALID_KEY", "INCORRECT_KEY", "UNAVAILABLE_KEY"}
_QUOTA = {"OVER_REQUEST_LIMIT"}
_TRANSIENT = {"SYSTEM_ERROR", "UNKNOWN_ERROR"}


def _classify(code: str | None, text: str | None, conn: ConnectionConfig):
    c = (code or "").upper()
    if c in _QUOTA or "REQUEST_LIMIT" in c or "QUOTA" in c:
        return provider_error(FatalAdapterError, "quota_exceeded", code, text, conn)
    t = (text or "").lower()
    if "DOMAIN" in c or (c not in _AUTH and ("domain" in t or "도메인" in t)):
        # not in the official table (there INCORRECT_KEY covers a domain mismatch); defensive
        return provider_error(AdapterError, "domain_mismatch", code or "DOMAIN", text, conn)
    if c in _AUTH or "EXPIRED" in c or c.endswith("_KEY"):
        return provider_error(FatalAdapterError, "auth_failed", code, text, conn)
    if c in _TRANSIENT:
        return provider_error(TransientAdapterError, "service_error", code, text, conn)
    return provider_error(AdapterError, "request_rejected", code, text, conn)
SAMPLE_PNU = "1111010100100890025"  # the official reference sample value


def _records(node, depth: int = 0) -> list[dict]:
    if depth > 3:
        return []
    if isinstance(node, list):
        return [r for x in node for r in _records(x, depth + 1)]
    if isinstance(node, dict):
        if "pnu" in node:
            return [node]
        return [r for v in node.values() for r in _records(v, depth + 1)]
    return []


def _no_record_envelope(data) -> bool:
    """Observed live (2026-11-27, real key): a PNU with no record is answered with HTTP 200
    ``{"response": {"error": "", "message": "", "numOfRows": .., "pageNo": .., "totalCount": 0}}``
    instead of the ``ladfrlVOList`` success envelope. True only for that envelope with an
    empty/absent error, no records and a totalCount that is numerically 0 (int or string);
    a non-zero or missing totalCount without records stays unrecognised."""
    resp = data.get("response") if isinstance(data, dict) else None
    if not isinstance(resp, dict) or s(resp.get("error")) or _records(resp):
        return False
    total = s(resp.get("totalCount"))
    return total is not None and total.isdigit() and int(total) == 0


def _address(rec: dict) -> str | None:
    dong, lot = s(rec.get("ldCodeNm")), s(rec.get("mnnmSlno"))
    if lot and s(rec.get("regstrSeCode")) == "2" and not lot.startswith("산"):
        lot = "산" + lot  # 임야대장 lots are written with "산" (시행령 제56조①)
    return " ".join(x for x in (dong, lot) if x) or None


class LandRegisterAdapter(BaseHttpAdapter):
    provider = "vworld-ladfrl"

    def fetch_land(self, conn: ConnectionConfig, pnu: str) -> ParcelDTO | None:
        """Land attributes for one PNU, or None when the register has no such lot."""
        valid_pnu(pnu)
        params = {"key": self._key(conn), "pnu": pnu, "format": "json",
                  "numOfRows": 10, "pageNo": 1}
        domain = s(conn.params.get("domain"))
        if domain:
            params["domain"] = domain
        data = self._get_json(conn, conn.endpoint, params)
        signal, code, text = find_provider_error(data, ROOT)
        if signal:
            if not code:
                raise_unrecognised(data, self._last_status, conn, "unrecognized_error")
            raise _classify(code, text, conn)
        root = data.get(ROOT) if isinstance(data, dict) else None
        if root is None and _no_record_envelope(data):
            return None  # live: a PNU without a record -> `response` envelope, totalCount 0
        if root is None:
            raise_unrecognised(data, self._last_status, conn, "malformed_response:no_root")
        records = _records(root)
        if not records and not (isinstance(root, dict) and "totalCount" in root):
            # neither an error, nor records, nor the documented totalCount: say what came back
            raise_unrecognised(data, self._last_status, conn, "unrecognized_response")
        for rec in records:
            if s(rec.get("pnu")) == pnu:
                return ParcelDTO(
                    pnu=pnu,
                    address=_address(rec),
                    jimok=s(rec.get("lndcgrCodeNm")),
                    area_m2=d(rec.get("lndpclAr")),
                    source="API",
                )
        return None

    def test_connection(self, conn: ConnectionConfig) -> TestResult:
        t0 = time.monotonic()
        found = self.fetch_land(conn, SAMPLE_PNU)
        ms = int((time.monotonic() - t0) * 1000)
        return TestResult(True, f"ok: land register answered (found={found is not None})", ms)
