"""국토교통부 토지임야정보(속성정보) adapter — V-World 국가중점데이터 ``ladfrlList``.

Spec: docs/04-public-api-research.md §3. Endpoint (admin-configured), documented as
``https://api.vworld.kr/ned/data/ladfrlList``; auth ``key`` query param (+ optional
``domain``); request ``pnu``, ``format=json``, ``numOfRows``, ``pageNo``.

Owner-related outputs (``posesnSeCode``/``posesnSeCodeNm`` 소유구분, ``cnrsPsnCo`` 공유인수)
and any other unknown field are never read: only pnu, 법정동명+지번, 지목명, 면적 are mapped.

The success envelope is not documented (only the error one was observed:
``{"ladfrlVOList": {"error":..., "message":...}}``); records are recognised as objects
under ``ladfrlVOList`` that carry the documented ``pnu`` field.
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
from app.integrations.common import BaseHttpAdapter, d, provider_error, s, valid_pnu

ROOT = "ladfrlVOList"
_FATAL = {"INVALID_KEY", "INCORRECT_KEY", "UNAVAILABLE_KEY", "OVER_REQUEST_LIMIT"}
_TRANSIENT = {"SYSTEM_ERROR", "UNKNOWN_ERROR"}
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
        root = data.get(ROOT) if isinstance(data, dict) else None
        if root is None:
            raise AdapterError("malformed_response:no_root")
        if isinstance(root, dict) and "error" in root:
            code = s(root.get("error")) or "?"
            msg = root.get("message")
            if code in _FATAL:
                raise provider_error(FatalAdapterError, "auth_or_quota", code, msg, conn)
            if code in _TRANSIENT:
                raise provider_error(TransientAdapterError, "service_error", code, msg, conn)
            raise provider_error(AdapterError, "request_rejected", code, msg, conn)
        for rec in _records(root):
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
