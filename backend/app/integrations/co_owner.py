"""국토교통부 공유지연명정보(속성정보) — V-World 국가중점데이터 ``cnrdlnList`` (apiNum=77).

COUNTS-ONLY reference (owner-approved (D'), docs/04 §3a): per lot, only the number of
공유인 and the 소유구분 class are derived. The official output (AL_D005) has NO name, address or
share field; the only fields ever read here are ``pnu``, ``cnrsPsnSn`` (공유인일련번호),
``posesnSeCode``/``posesnSeCodeNm`` (소유구분) and ``totalCount``. Every other field (법정동,
지번, 대장구분, 데이터기준일자 …) is ignored and nothing per co-owner is returned or stored.

Request: ``GET https://api.vworld.kr/ned/data/cnrdlnList`` with ``key``, (``domain``), ``pnu``,
``format=json``, ``numOfRows`` (max 1000), ``pageNo``. It reuses the LAND_REGISTER connection
(same V-World key + domain): the URL is ``/ned/data/cnrdlnList`` on that connection's host.

UNVERIFIED live (no real key here): the success envelope. By analogy with ``ladfrlList`` (whose
records arrive under ``ladfrlVOList``) records are looked for under ``cnrdlnVOList`` or any
top-level ``…VOList`` key, as objects carrying the documented ``pnu``. The verified ``ladfrlList``
"no record" envelope (HTTP 200 ``{"response": {"error": "", …, "totalCount": 0}}``) means no data.
Anything else raises a SAFE diagnostic naming the top-level keys (``common.response_diagnostic``).
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from app.integrations.base import AdapterError, ConnectionConfig
from app.integrations.common import (
    BaseHttpAdapter,
    find_provider_error,
    i,
    raise_unrecognised,
    s,
    valid_pnu,
)
from app.integrations.land_register import _classify, _no_record_envelope, _records
from app.models.assets import OWNERSHIP_CLASSES  # noqa: F401 - re-exported

ROOT = "cnrdlnVOList"
PATH = "/ned/data/cnrdlnList"
PAGE_SIZE = 1000  # documented maximum of numOfRows
MAX_PAGES = 50

# 소유구분 -> small enum. Mapped by NAME (posesnSeCodeNm); the documented code table (AL_D005:
# 0 일본인·창씨명등, 1 개인, 2 국유지, 3 외국인·외국공공기관, 4 시·도유지, 5 군유지, 6 법인, 7 종중,
# 8 종교단체, 9 기타단체) is the fallback only when the name is missing.
PUBLIC_CLASSES = frozenset({"STATE", "LOCAL_GOV"})  # 국·공유지
_BY_CODE = {0: "OTHER", 1: "INDIVIDUAL", 2: "STATE", 3: "FOREIGN", 4: "LOCAL_GOV", 5: "LOCAL_GOV",
            6: "CORPORATION", 7: "CLAN", 8: "RELIGIOUS", 9: "OTHER_GROUP"}


def co_owner_endpoint(land_endpoint: str) -> str:
    u = urlsplit(land_endpoint or "")
    return urlunsplit((u.scheme or "https", u.netloc, PATH, "", ""))


def class_of(name: str | None, code: str | None) -> str:
    n = "".join(ch for ch in (name or "") if ch.isalnum())
    if n:
        if "외국" in n:
            return "FOREIGN"
        if "국유" in n:
            return "STATE"
        if n.endswith("유지") or n in ("공유", "시도유", "군유", "시유", "구유", "도유"):
            return "LOCAL_GOV"  # 시·도유지, 군유지, 시유지, 구유지, 공유지(公有地)
        for key, cls in (("개인", "INDIVIDUAL"), ("법인", "CORPORATION"), ("종중", "CLAN"),
                         ("종교", "RELIGIOUS"), ("기타단체", "OTHER_GROUP"), ("일본인", "OTHER"),
                         ("창씨", "OTHER")):
            if key in n:
                return cls
        return "UNKNOWN"
    c = i(code)
    return _BY_CODE.get(c, "UNKNOWN") if c is not None else "UNKNOWN"


@dataclass(frozen=True)
class CoOwnerRef:
    """Counts only — nothing per co-owner."""
    co_owner_count: int
    ownership_class: str
    raw_codes: tuple[str, ...]  # distinct 소유구분 codes as received (kept for the report)


def _root(data):
    if not isinstance(data, dict):
        return None
    if ROOT in data:
        return data[ROOT]
    for k, v in data.items():
        if isinstance(k, str) and k.endswith("VOList"):
            return v
    return None


class CoOwnerAdapter(BaseHttpAdapter):
    provider = "vworld-cnrdln"

    def _page(self, conn: ConnectionConfig, pnu: str, page: int):
        """-> (records of this pnu, totalCount|None, page had any record) or None = no data."""
        params = {"key": self._key(conn), "pnu": pnu, "format": "json",
                  "numOfRows": PAGE_SIZE, "pageNo": page}
        domain = s(conn.params.get("domain"))
        if domain:
            params["domain"] = domain
        data = self._get_json(conn, co_owner_endpoint(conn.endpoint), params)
        signal, code, text = find_provider_error(data, ROOT)
        if signal:
            if not code:
                raise_unrecognised(data, self._last_status, conn, "unrecognized_error")
            raise _classify(code, text, conn)
        root = _root(data)
        if root is None and _no_record_envelope(data):
            return None
        if root is None:
            raise_unrecognised(data, self._last_status, conn, "malformed_response:no_root")
        recs = _records(root)
        total = i(root.get("totalCount")) if isinstance(root, dict) else None
        if not recs and total is None:
            raise_unrecognised(data, self._last_status, conn, "unrecognized_response")
        if not recs and total == 0:
            return None
        return [r for r in recs if s(r.get("pnu")) == pnu], total, bool(recs)

    def fetch_co_owners(self, conn: ConnectionConfig, pnu: str) -> CoOwnerRef | None:
        """Reads ALL pages of one lot; None when V-World has no 공유지연명 for it."""
        valid_pnu(pnu)
        rows: list[dict] = []
        total = None
        for page in range(1, MAX_PAGES + 1):
            got = self._page(conn, pnu, page)
            if got is None:
                if page == 1:
                    return None
                break
            recs, t, any_rec = got
            total = t if t is not None else total
            rows += recs
            if not any_rec or (total is not None and page * PAGE_SIZE >= total):
                break
        else:
            raise AdapterError("too_many_pages")
        if not rows:
            return None
        serials = [s(r.get("cnrsPsnSn")) for r in rows]
        count = len(set(serials)) if all(serials) else len(rows)
        classes = {class_of(s(r.get("posesnSeCodeNm")), s(r.get("posesnSeCode"))) for r in rows}
        cls = classes.pop() if len(classes) == 1 else "MIXED"
        codes = tuple(sorted({c for r in rows if (c := s(r.get("posesnSeCode")))}))
        return CoOwnerRef(count, cls, codes)

    def test_connection(self, conn: ConnectionConfig):  # pragma: no cover - not a connection kind
        raise AdapterError("use_land_register_connection_test")
