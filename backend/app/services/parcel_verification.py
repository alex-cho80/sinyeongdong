"""편입 필지 교차 검증 (docs/22): every 편입 필지 (DistrictParcel) is checked, independently, against

  land      토지대장 (V-World ladfrlList)            — the lot exists; 지목 and 면적 equal ours
  cadastre  연속지적도 (V-World LP_PA_CBND_BUBUN)    — a polygon exists for the PNU; its 지번 label is
                                                      this PNU's lot; polygon area vs 대장 area (flag)
  address   주소 API (juso)                          — the 지번 address resolves to this PNU
                                                      (bdMgtSn[:19]); a lot without a building may
                                                      legitimately have none (EXPECTED_NONE)
  building  건축물대장 (건축HUB 표제부 + 부속지번)     — register buildings on the lot == our
                                                      building_parcels links; no_building_at honest
  import    가져온 파일 (import_batches)              — every 편입 필지 came from an approved batch,
                                                      none lost, PNU well formed

Statuses per check: OK / MISMATCH / NOT_FOUND / EXPECTED_NONE (address only) / NOT_CHECKED.
A failed or unavailable call is NOT_CHECKED — never OK and never a mismatch (unknown != OK).

Per parcel a VERDICT is derived (neither the file nor an API is assumed right):
  CONSISTENT      all sources that answered agree
  FILE_ONLY       in our list, but neither 토지대장 nor 연속지적도 knows the PNU -> 파일 오류 의심
                  (지번 오타·분할·합병·폐쇄 가능); alternative PNUs (산 구분, 본번/부번 뒤바뀜) are probed
  SOURCE_CONFLICT the sources disagree (with each other or with our stored values)
  API_ONLY        the only finding is something the register has and we lack (누락 의심)
  CHECK_FAILED    a source could not be asked -> unknown
Items the registers show that our list/DB lacks (register buildings not in our DB, 부속지번 lots
outside the list) are also returned as ``api_only`` rows.

NOTHING is corrected, linked, unlinked or deleted: the run only reads the business tables. The
result (counts + per-parcel statuses, PNUs/codes/public register values only — no owner data, no
keys) is stored in ``parcel_verification_runs`` unless ``store=False``.

Calls go through the same SSRF-guarded adapters, stored (Fernet) keys, per-adapter pacing,
retry/backoff and breaker rules as the district sync (``sync_service``).
"""
from __future__ import annotations

import random
import re
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

import shapely
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.integrations import net
from app.integrations.base import (
    AdapterError,
    ConnectionConfig,
    FatalAdapterError,
    NoAdapterError,
    TransientAdapterError,
    UnsafeEndpointError,
)
from app.integrations.bld_hub import pnu_to_query
from app.integrations.cadastral import CadastralAdapter, data_endpoint
from app.integrations.juso import _lot_from_jibun
from app.integrations.redact import describe_error
from app.integrations.registry import get_adapter
from app.integrations.templates import connection_params
from app.models import (
    Building,
    BuildingParcel,
    District,
    DistrictParcel,
    ImportBatch,
    Parcel,
    ParcelVerificationRun,
    ServiceKind,
)
from app.security.crypto import decrypt
from app.services.gis_service import GisError
from app.services.parcel_shapes import AREA_WARN_REL, _area_m2, _validate
from app.services.sync_service import (
    BREAKER_THRESHOLD,
    RETRY_AFTER_CAP_S,
    RETRY_BASE_S,
    RETRY_JITTER,
    _all_pages,
    _pick_connection,
)

OK, MISMATCH, NOT_FOUND, NOT_CHECKED, EXPECTED_NONE = (
    "OK", "MISMATCH", "NOT_FOUND", "NOT_CHECKED", "EXPECTED_NONE")
STATUSES = (OK, MISMATCH, NOT_FOUND, EXPECTED_NONE, NOT_CHECKED)
CONSISTENT, FILE_ONLY, SOURCE_CONFLICT, API_ONLY, CHECK_FAILED = (
    "CONSISTENT", "FILE_ONLY", "SOURCE_CONFLICT", "API_ONLY", "CHECK_FAILED")
VERDICTS = (CONSISTENT, FILE_ONLY, SOURCE_CONFLICT, API_ONLY, CHECK_FAILED)
CHECKS = ("land", "cadastre", "address", "building", "import")
SOURCES = ("LAND_REGISTER", "CADASTRE", "ADDRESS", "BUILDING_REGISTER")

# Tolerances (docs/22 §3)
AREA_STEP = Decimal("0.1")  # 토지대장 면적 vs ours: equal after rounding both to 0.1 ㎡ (half up)
POLYGON_AREA_WARN_REL = AREA_WARN_REL  # polygon area vs 대장 area: > 10 % -> flag only
STORED_GEOM_DIFF_REL = 0.01  # symmetric difference / polygon area > 1 % -> flag only
ADDRESS_PAGE = 100

# 지목 부호 (공간정보관리법 시행령 제58조, 지적도면 표기). 연속지적도 jibun labels end with it.
JIMOK_CODE = {
    "전": "전", "답": "답", "과수원": "과", "목장용지": "목", "임야": "임", "광천지": "광",
    "염전": "염", "대": "대", "공장용지": "장", "학교용지": "학", "주차장": "차", "주유소용지": "주",
    "창고용지": "창", "도로": "도", "철도용지": "철", "제방": "제", "하천": "천", "구거": "구",
    "유지": "유", "양어장": "양", "수도용지": "수", "공원": "공", "체육용지": "체", "유원지": "원",
    "종교용지": "종", "사적지": "사", "묘지": "묘", "잡종지": "잡",
}
_CBND_JIBUN = re.compile(r"^\s*(산)?\s*(\d+)(?:-(\d+))?\s*(\S*)\s*$")
FILE_ONLY_NOTE = "파일 오류 의심: 지번 오타·분할·합병·폐쇄 가능 — 구청 자료로 확인"
API_ONLY_NOTE = "누락 의심 — 구청 자료로 확인"


# ---- helpers ---------------------------------------------------------------------------------
def lot_label(pnu: str) -> str:
    """'27-7', '산12-3' from a 19-digit PNU (no validation of the 법정동 part)."""
    main, sub = int(pnu[11:15]), int(pnu[15:19])
    return ("산" if pnu[10] == "2" else "") + (f"{main}-{sub}" if sub else str(main))


def pnu_well_formed(pnu: str | None) -> str | None:
    """None when fine, else a reason code."""
    if not isinstance(pnu, str) or len(pnu) != 19 or not pnu.isdigit():
        return "pnu_not_19_digits"
    if pnu[10] not in "12":
        return "pnu_bad_mountain_digit"  # 11th digit: 1 토지대장, 2 임야대장(산)
    if int(pnu[11:15]) == 0:
        return "pnu_zero_main_number"
    return None


def jibun_text(address: str | None, pnu: str) -> str:
    """'구기동 27-7' — the 동 token before the lot in our stored address, plus the PNU's lot."""
    toks = (address or "").split()
    for k, tok in enumerate(toks):
        if re.match(r"^(산)?\d+(-\d+)?$", tok) and k > 0:
            dong = toks[k - 1] if toks[k - 1] != "산" else (toks[k - 2] if k > 1 else "")
            return f"{dong} {lot_label(pnu)}".strip()
    return lot_label(pnu)


def round_area(v: Decimal | None) -> Decimal | None:
    return None if v is None else Decimal(v).quantize(AREA_STEP, rounding=ROUND_HALF_UP)


def _num(v) -> float | None:
    return None if v is None else float(v)


def _check(status: str, reason: str | None = None, **detail) -> dict:
    return {"status": status, "reason": reason, **detail}


def alt_pnus(pnu: str) -> list[tuple[str, str]]:
    """Plausible typo variants of a PNU (probed only when the lot is not in the register)."""
    out = [(pnu[:10] + ("2" if pnu[10] == "1" else "1") + pnu[11:], "mountain_flag")]
    if pnu[15:19] != "0000" and pnu[15:19] != pnu[11:15]:
        out.append((pnu[:11] + pnu[15:19] + pnu[11:15], "bun_ji_swapped"))
    return out


# ---- calling ---------------------------------------------------------------------------------
@dataclass
class _Source:
    name: str
    cfg: ConnectionConfig | None = None
    adapter: object = None
    calls: int = 0  # HTTP attempts (retries included)
    consecutive: int = 0
    disabled: bool = False
    error: str | None = None  # why the source is unusable (scrubbed)
    failures: int = 0

    @property
    def usable(self) -> bool:
        return self.cfg is not None and not self.disabled


@dataclass
class _Ctx:
    secrets: list[str]
    sleep: Callable[[float], None]
    now: Callable[[], float]
    deadline: float
    max_retries: int
    base_delay_s: float
    jitter: Callable[[], float]
    sources: dict[str, _Source] = field(default_factory=dict)

    def call(self, src: _Source, fn, *args):
        """One logical request, same rules as the district sync: transient errors retried with a
        jittered exponential backoff (Retry-After honoured, capped), BREAKER_THRESHOLD failed
        logical calls in a row or a Fatal error (bad key / quota) disable the source for the run."""
        attempt = 0
        while True:
            if src.disabled:
                raise FatalAdapterError("connection_disabled_for_run")
            if self.now() > self.deadline:
                raise AdapterError("verification_deadline_exceeded")
            src.calls += 1
            try:
                out = fn(src.cfg, *args)
            except Exception as e:  # noqa: BLE001
                if (isinstance(e, TransientAdapterError) and not isinstance(e, FatalAdapterError)
                        and attempt < self.max_retries):
                    delay = self.base_delay_s * (2 ** attempt) * (1 + RETRY_JITTER * self.jitter())
                    ra = getattr(e, "retry_after", None)
                    if isinstance(ra, (int, float)) and ra > delay:
                        delay = min(float(ra), RETRY_AFTER_CAP_S)
                    self.sleep(delay)
                    attempt += 1
                    continue
                src.failures += 1
                if isinstance(e, FatalAdapterError):
                    self._disable(src, describe_error(e, self.secrets))
                    raise
                src.consecutive += 1
                if src.consecutive >= BREAKER_THRESHOLD:
                    self._disable(src, f"circuit_open:{BREAKER_THRESHOLD}_consecutive_failures"
                                       f" (last {describe_error(e, self.secrets)})")
                raise
            src.consecutive = 0
            return out

    def _disable(self, src: _Source, why: str) -> None:
        if not src.disabled:
            src.disabled = True
            src.error = src.error or why

    def error_text(self, e: Exception) -> str:
        return describe_error(e, self.secrets)[:200]


def _open_sources(db: Session, ctx: _Ctx, adapters: dict | None, timeout_s: float) -> None:
    """LAND_REGISTER, ADDRESS, BUILDING_REGISTER from the stored connections; CADASTRE reuses the
    LAND_REGISTER connection (same V-World key/domain, /req/data on the same host)."""
    adapters = adapters or {}
    for name, kind in (("LAND_REGISTER", ServiceKind.LAND_REGISTER),
                       ("ADDRESS", ServiceKind.ADDRESS),
                       ("BUILDING_REGISTER", ServiceKind.BUILDING_REGISTER)):
        src = ctx.sources[name] = _Source(name)
        row = _pick_connection(db, kind)
        if row is None:
            src.error = "no_connection"
            continue
        try:
            key = decrypt(row.key_encrypted)
        except Exception:  # noqa: BLE001 - rotated encryption key
            src.error = "stored_key_unreadable"
            continue
        ctx.secrets.append(key)
        try:
            net.validate_outbound_url(row.endpoint or "")
            adapter = adapters.get(name) or get_adapter(kind, row.provider)
        except (UnsafeEndpointError, NoAdapterError) as e:
            src.error = ctx.error_text(e)
            continue
        src.cfg = ConnectionConfig(provider=row.provider or "", endpoint=row.endpoint or "",
                                   api_key=key, params=connection_params(row, timeout_s))
        src.adapter = adapter
    land = ctx.sources["LAND_REGISTER"]
    cad = ctx.sources["CADASTRE"] = _Source("CADASTRE")
    if land.cfg is None:
        cad.error = land.error
    else:
        try:
            net.validate_outbound_url(data_endpoint(land.cfg.endpoint))
            cad.cfg = land.cfg
            cad.adapter = adapters.get("CADASTRE") or CadastralAdapter()
        except UnsafeEndpointError as e:
            cad.error = ctx.error_text(e)


def _ask(ctx: _Ctx, name: str, fn_name: str, *args):
    """-> (ok, value, error). ``ok`` False means unknown (NOT_CHECKED)."""
    src = ctx.sources[name]
    if src.cfg is None:
        return False, None, src.error or "no_connection"
    if src.disabled:
        return False, None, "connection_disabled_for_run"
    try:
        return True, ctx.call(src, getattr(src.adapter, fn_name), *args), None
    except Exception as e:  # noqa: BLE001
        return False, None, ctx.error_text(e)


def _ask_twice_if_none(ctx: _Ctx, name: str, fn_name: str, *args):
    """A "no record" answer is asked ONCE more before it counts as definitive (removal safety,
    docs/22 §5). -> (ok, value, error, repeat) with repeat None (not repeated), "confirmed" (both
    answers: no record) or "unstable" (the repeat found it: its answer is used)."""
    ok, val, err = _ask(ctx, name, fn_name, *args)
    if not ok or val is not None:
        return ok, val, err, None
    ok2, val2, err2 = _ask(ctx, name, fn_name, *args)
    if not ok2:
        return False, None, f"repeat_failed: {err2}", None
    return True, val2, None, ("confirmed" if val2 is None else "unstable")


def _mark_repeat(check: dict, again: str | None) -> None:
    if again == "confirmed" and check["status"] == NOT_FOUND:
        check["confirmed"] = True
    elif again == "unstable":
        check["unstable_not_found"] = True


# ---- the individual checks -------------------------------------------------------------------
def check_land(dto, parcel: Parcel) -> dict:
    if dto is None:
        return _check(NOT_FOUND, "no_register_record", stored_jimok=parcel.jimok,
                      stored_area=_num(parcel.area_m2))
    diffs = []
    if (parcel.jimok or "").strip() != (dto.jimok or "").strip():
        diffs.append("jimok")
    st, lg = round_area(parcel.area_m2), round_area(dto.area_m2)
    if lg is None:
        diffs.append("ledger_area_blank")
    elif st is None:
        diffs.append("area_missing_in_db")
    elif st != lg:
        diffs.append("area")
    if parcel.address:
        mt, main, sub = _lot_from_jibun(parcel.address)
        if main is not None and (mt, main, sub) != (parcel.pnu[10] == "2", int(parcel.pnu[11:15]),
                                                    int(parcel.pnu[15:19])):
            diffs.append("address_lot")
    return _check(MISMATCH if diffs else OK, ",".join(diffs) or None,
                  stored_jimok=parcel.jimok, ledger_jimok=dto.jimok,
                  stored_area=_num(parcel.area_m2), ledger_area=_num(dto.area_m2))


def check_cadastre(info, parcel: Parcel, ref_area: Decimal | None, jimok: str | None,
                   stored_wkb: bytes | None) -> dict:
    if info is None:
        return _check(NOT_FOUND, "no_polygon")
    if not info.get("geometry"):
        return _check(NOT_FOUND, "feature_without_geometry", jibun=info.get("jibun"))
    flags: list[str] = []
    reasons: list[str] = []
    label = info.get("jibun")
    m = _CBND_JIBUN.match(label or "")
    if not m:
        flags.append("jibun_unreadable")
    else:
        lot = (bool(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
        if lot != (parcel.pnu[10] == "2", int(parcel.pnu[11:15]), int(parcel.pnu[15:19])):
            reasons.append("jibun_differs")
        code = (m.group(4) or "").strip()
        want = JIMOK_CODE.get((jimok or "").strip())
        if code and want and code != want:
            flags.append("jimok_code_differs")
    try:
        g = _validate(info["geometry"])
    except GisError as e:
        reasons.append(f"invalid_geometry:{e.code}")
        return _check(MISMATCH, ",".join(reasons), jibun=label, flags=flags)
    poly = _area_m2(g)
    rel = None
    if ref_area is not None and float(ref_area) > 0:
        rel = abs(poly - float(ref_area)) / float(ref_area)
        if rel > POLYGON_AREA_WARN_REL:
            flags.append("area_diff_over_10pct")
    if stored_wkb is None:
        flags.append("no_stored_geom")
    else:
        try:
            stored = shapely.from_wkb(bytes(stored_wkb))
            if g.area > 0 and stored.symmetric_difference(g).area / g.area > STORED_GEOM_DIFF_REL:
                flags.append("stored_geom_differs")
        except Exception:  # noqa: BLE001 - an unreadable stored geometry is a flag, not a crash
            flags.append("stored_geom_unreadable")
    return _check(MISMATCH if reasons else OK, ",".join(reasons) or None, jibun=label,
                  polygon_area=round(poly, 1),
                  area_diff_pct=None if rel is None else round(rel * 100, 1), flags=flags)


def check_address(items: list, pnu: str, bare: bool | None, bare_basis: str | None) -> dict:
    """``bare`` True: the register shows no building whose main lot is this lot (or the lot is
    marked 나대지) — no juso result is then expected (road-name addresses belong to buildings)."""
    adm, mt, main, sub = pnu[:10], pnu[10] == "2", int(pnu[11:15]), int(pnu[15:19])
    by_fields = [a for a in items if a.adm_cd == adm and a.mountain is mt
                 and a.main_no == main and a.sub_no == sub]
    by_pnu = [a for a in items if a.pnu == pnu]
    other_pnu = [a for a in by_fields if a.pnu and a.pnu != pnu]
    n = {"results": len(items), "lot_hits": len(set(map(id, by_fields + by_pnu)))}
    if by_pnu and not other_pnu:
        return _check(OK, "bdmgtsn_pnu", **n)
    if other_pnu:
        return _check(MISMATCH, "bdmgtsn_pnu_differs", other_pnus=sorted({a.pnu for a in other_pnu}), **n)
    if by_fields:
        return _check(OK, "lot_fields", **n)
    if bare:
        return _check(EXPECTED_NONE, bare_basis or "no_building_on_lot", **n)
    if bare is None:
        return _check(NOT_FOUND, "no_result_building_state_unknown", **n)
    return _check(NOT_FOUND, "no_result_but_lot_has_building", **n)


def compare_buildings(pnu: str, raw: dict | None, raw_error: str | None, ours: set[str],
                      no_building: bool, attached_to: set[str], main_of: dict[str, str],
                      incomplete: bool) -> dict:
    if raw is None:
        return _check(NOT_CHECKED, raw_error or "lookup_failed", db_register_ids=sorted(ours))
    reg = set(raw["main"]) | attached_to
    missing = sorted(reg - ours)
    extra = sorted(ours - reg)
    d = {"register_ids": sorted(reg), "db_register_ids": sorted(ours),
         "missing_in_db": missing, "not_in_register": extra,
         "elsewhere": {rid: main_of[rid] for rid in extra if rid in main_of}}
    if not missing and not extra:
        if reg and no_building:
            return _check(MISMATCH, "marked_bare_but_register_has_building", **d)
        if not reg and not no_building:
            return _check(OK, "bare_lot_not_marked", **d)
        return _check(OK, None, **d)
    if not missing and incomplete and any(rid not in main_of for rid in extra):
        # a lot whose register lookup failed may be the one that explains the link: unknown
        return _check(NOT_CHECKED, "incomplete_run", **d)
    reasons = (["register_building_missing_in_db"] if missing else []) + (
        ["db_building_not_on_lot_in_register"] if extra else [])
    return _check(MISMATCH, ",".join(reasons), **d)


def verdict(checks: dict) -> tuple[str, list[str]]:
    st = {k: v["status"] for k, v in checks.items()}
    why = [f"{k}:{v['reason'] or v['status']}" for k, v in checks.items()
           if v["status"] in (MISMATCH, NOT_FOUND, NOT_CHECKED)]
    land, cad = st.get("land"), st.get("cadastre")
    if land == NOT_FOUND and cad == NOT_FOUND:
        return FILE_ONLY, why
    if NOT_FOUND in (land, cad):
        other = cad if land == NOT_FOUND else land
        return (CHECK_FAILED if other == NOT_CHECKED else SOURCE_CONFLICT), why
    if NOT_CHECKED in st.values():
        return CHECK_FAILED, why
    if (MISMATCH in (land, cad, st.get("address"), st.get("import"))
            or st.get("address") == NOT_FOUND):
        return SOURCE_CONFLICT, why
    if st.get("building") == MISMATCH:
        if checks["building"]["reason"] == "register_building_missing_in_db":
            return API_ONLY, why
        return SOURCE_CONFLICT, why
    return CONSISTENT, why


# ---- import provenance (no external calls) ---------------------------------------------------
def import_provenance(db: Session, district_id: uuid.UUID, links: dict[str, uuid.UUID]) -> tuple[dict, dict]:
    """``links``: pnu -> district_parcel id. Returns (per-pnu check, summary). The approved
    district_parcels batches record the district_parcel ids they created (undo.links) and the
    parcel stubs (undo.fp); the uploaded file's rows themselves are not kept after approval."""
    batches = db.scalars(select(ImportBatch).where(ImportBatch.kind == "district_parcels")
                         .order_by(ImportBatch.created_at)).all()
    by_link: dict[str, dict] = {}
    out_batches = []
    live = {str(v) for v in links.values()}
    for b in batches:
        summ = b.summary or {}
        if summ.get("district_id") != str(district_id):
            continue
        undo = b.undo or {}
        blinks = list((undo.get("links") or {}).keys())
        info = {"batch_id": str(b.id), "status": b.status.value if hasattr(b.status, "value") else str(b.status),
                "approved_at": b.approved_at.isoformat() if b.approved_at else None,
                "rows": summ.get("rows"), "valid": summ.get("valid"),
                "duplicates": summ.get("duplicates"), "error_rows": summ.get("error_rows"),
                "applied": (summ.get("applied") or {}).get("applied"),
                "links_recorded": len(blinks),
                "links_present": sum(1 for x in blinks if x in live)}
        info["links_missing"] = info["links_recorded"] - info["links_present"]
        if info["status"] == "APPROVED":
            for x in blinks:
                by_link[x] = info
        out_batches.append(info)
    per: dict[str, dict] = {}
    for pnu, dp_id in links.items():
        bad = pnu_well_formed(pnu)
        b = by_link.get(str(dp_id))
        if bad:
            per[pnu] = _check(MISMATCH, bad)
        elif b is None:
            per[pnu] = _check(MISMATCH, "not_from_an_import_batch")
        else:
            per[pnu] = _check(OK, None, batch_id=b["batch_id"])
    pnus = list(links)
    summary = {
        "batches": out_batches,
        "district_parcels": len(pnus), "distinct_pnus": len(set(pnus)),
        "not_from_batch": sum(1 for v in per.values() if v["reason"] == "not_from_an_import_batch"),
        "malformed_pnus": sum(1 for p in pnus if pnu_well_formed(p)),
        "mountain_lots": sum(1 for p in pnus if len(p) == 19 and p[10] == "2"),
        "bjdong_codes": sorted({p[:10] for p in pnus}),
        "file_rows_kept": False,  # approval reduces parsed rows: the file itself is not re-read
    }
    return per, summary


# ---- the run ---------------------------------------------------------------------------------
def verify_parcels(
    db: Session,
    district_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    *,
    via: str = "api",
    store: bool = True,
    adapters: dict | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.monotonic,
    max_retries: int = 3,
    base_delay_s: float = RETRY_BASE_S,
    timeout_s: float = 10,
    max_runtime_s: float = 1800,
    jitter: Callable[[], float] = random.random,
    probe_alternatives: bool = True,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    if db.get(District, district_id) is None:
        raise LookupError("district not found")
    started = datetime.now(UTC)
    ctx = _Ctx(secrets=[], sleep=sleep, now=now, deadline=now() + max_runtime_s,
               max_retries=max_retries, base_delay_s=base_delay_s, jitter=jitter)
    rows = db.execute(
        select(Parcel, DistrictParcel.id, func.ST_AsBinary(Parcel.geom))
        .join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == district_id).order_by(Parcel.pnu)
    ).all()
    in_list = {p.pnu for p, _l, _g in rows}
    import_checks, import_summary = import_provenance(db, district_id, {p.pnu: dp for p, dp, _g in rows})
    ours: dict[str, set[str]] = defaultdict(set)
    for pnu, rid in db.execute(
        select(Parcel.pnu, Building.register_id)
        .join(BuildingParcel, BuildingParcel.parcel_id == Parcel.id)
        .join(Building, Building.id == BuildingParcel.building_id)
        .where(Parcel.pnu.in_(in_list) if in_list else False)
    ):
        ours[pnu].add(rid)

    _open_sources(db, ctx, adapters, timeout_s)
    status = "ok"
    results: list[dict] = []
    bld_raw: dict[str, dict | None] = {}
    bld_err: dict[str, str] = {}
    pending_address: list[tuple[dict, Parcel, list | None, str | None]] = []

    for n, (parcel, _dp, wkb) in enumerate(rows, 1):
        pnu = parcel.pnu
        r = {"pnu": pnu, "jibun": jibun_text(parcel.address, pnu), "checks": {}, "hints": []}
        results.append(r)
        if progress:
            progress(n, len(rows))
        r["checks"]["import"] = import_checks[pnu]
        if pnu_well_formed(pnu) or now() > ctx.deadline:
            why = "deadline" if not pnu_well_formed(pnu) else "malformed_pnu"
            if why == "deadline":
                status = "deadline_exceeded"
            for c in ("land", "cadastre", "address", "building"):
                r["checks"][c] = _check(NOT_CHECKED, why)
            bld_raw[pnu], bld_err[pnu] = None, why
            continue

        # a) 토지대장
        ok, dto, err, again = _ask_twice_if_none(ctx, "LAND_REGISTER", "fetch_land", pnu)
        r["checks"]["land"] = check_land(dto, parcel) if ok else _check(NOT_CHECKED, err)
        _mark_repeat(r["checks"]["land"], again)
        ledger_area = dto.area_m2 if ok and dto is not None else None

        # b) 연속지적도
        ok_c, info, err, again = _ask_twice_if_none(ctx, "CADASTRE", "fetch_shape_info", pnu)
        r["checks"]["cadastre"] = (
            check_cadastre(info, parcel, ledger_area if ledger_area is not None else parcel.area_m2,
                           (dto.jimok if ok and dto else None) or parcel.jimok, wkb)
            if ok_c else _check(NOT_CHECKED, err))
        _mark_repeat(r["checks"]["cadastre"], again)

        # d) 건축물대장 (raw; compared after every lot is known: 부속지번 cross lots)
        src = ctx.sources["BUILDING_REGISTER"]
        if src.cfg is None or src.disabled:
            bld_raw[pnu], bld_err[pnu] = None, src.error if src.cfg is None else "connection_disabled_for_run"
        else:
            try:
                q = pnu_to_query(pnu)
                args = (q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"])
                titles, trunc1 = _all_pages(ctx.call, src, src.adapter.fetch_title, args)
                attached, trunc2 = ([], False)
                if titles:
                    attached, trunc2 = _all_pages(ctx.call, src, src.adapter.fetch_attached_jibun, args)
                if trunc1 or trunc2:
                    bld_raw[pnu], bld_err[pnu] = None, "page_cap_reached"
                else:
                    att: dict[str, list[str]] = defaultdict(list)
                    for a in attached:
                        if a.attached_pnu:
                            att[a.register_id].append(a.attached_pnu)
                    bld_raw[pnu] = {"main": sorted({t.register_id for t in titles}), "attached": dict(att)}
            except Exception as e:  # noqa: BLE001
                bld_raw[pnu], bld_err[pnu] = None, ctx.error_text(e)

        # c) 주소 API (kept for after the register: "expected none" needs the building state)
        keyword = parcel.address or (dto.address if ok and dto else None)
        if not keyword:
            pending_address.append((r, parcel, None, "no_address_to_search"))
        else:
            ok_a, page, err = _ask(ctx, "ADDRESS", "search", keyword, 1, ADDRESS_PAGE)
            pending_address.append((r, parcel, page.items if ok_a else None, None if ok_a else err))

        # FILE_ONLY probe: is a plausible typo variant a real lot?
        if (probe_alternatives and r["checks"]["land"]["status"] == NOT_FOUND):
            for alt, kind in alt_pnus(pnu):
                ok2, d2, _e = _ask(ctx, "LAND_REGISTER", "fetch_land", alt)
                if ok2 and d2 is not None:
                    r["hints"].append({"kind": kind, "alt_pnu": alt, "alt_lot": lot_label(alt),
                                       "alt_in_list": alt in in_list})

    # second pass: 건축물대장 across lots
    main_of: dict[str, str] = {}
    attached_to: dict[str, set[str]] = defaultdict(set)
    api_only: list[dict] = []
    for pnu, raw in bld_raw.items():
        if raw is None:
            continue
        for rid in raw["main"]:
            main_of.setdefault(rid, pnu)
        for rid, aps in raw["attached"].items():
            for ap in aps:
                if ap == pnu:
                    continue
                attached_to[ap].add(rid)
                if ap not in in_list:
                    api_only.append({"kind": "lot", "pnu": ap, "jibun": lot_label(ap),
                                     "register_id": rid, "from_pnu": pnu,
                                     "reason": "attached_lot_not_in_list", "note": API_ONLY_NOTE})
    incomplete = any(raw is None for raw in bld_raw.values())
    by_pnu = {p.pnu: p for p, _d, _g in rows}
    for r in results:
        pnu = r["pnu"]
        if "building" in r["checks"]:
            continue
        r["checks"]["building"] = compare_buildings(
            pnu, bld_raw.get(pnu), bld_err.get(pnu), ours.get(pnu, set()),
            by_pnu[pnu].no_building_at is not None, attached_to.get(pnu, set()), main_of, incomplete)
        for rid in r["checks"]["building"].get("missing_in_db", []):
            api_only.append({"kind": "building", "pnu": pnu, "jibun": r["jibun"], "register_id": rid,
                             "from_pnu": main_of.get(rid), "reason": "register_building_not_in_db",
                             "note": API_ONLY_NOTE})

    for r, parcel, items, err in pending_address:
        if items is None:
            r["checks"]["address"] = _check(NOT_CHECKED, err)
            continue
        raw = bld_raw.get(parcel.pnu)
        if raw is not None:
            bare, basis = (not raw["main"]), "register_no_building_on_lot"
        elif parcel.no_building_at is not None:
            bare, basis = True, "marked_bare_lot"
        elif ours.get(parcel.pnu):
            bare, basis = False, None
        else:
            bare, basis = None, None
        r["checks"]["address"] = check_address(items, parcel.pnu, bare, basis)

    for r in results:
        r["checks"] = {k: r["checks"][k] for k in CHECKS}
        r["verdict"], r["verdict_reasons"] = verdict(r["checks"])
        if r["verdict"] == FILE_ONLY:
            r["note"] = FILE_ONLY_NOTE
        elif r["checks"]["land"]["status"] == NOT_FOUND and r["checks"]["cadastre"]["status"] == OK:
            r["note"] = "연속지적도에만 있음 — 대장 폐쇄(합병·분할) 후 도면 미정리 가능, 구청 자료로 확인"
        elif r["checks"]["cadastre"]["status"] == NOT_FOUND and r["checks"]["land"]["status"] == OK:
            r["note"] = "토지대장에만 있음 — 연속지적도 갱신 지연 가능"

    # dedupe api_only (a building can be reported from two lots)
    seen, uniq = set(), []
    for a in api_only:
        k = (a["kind"], a["pnu"], a["register_id"])
        if k not in seen:
            seen.add(k)
            uniq.append(a)
    api_only = sorted(uniq, key=lambda a: (a["kind"], a["pnu"], a["register_id"]))

    calls = {name: ctx.sources[name].calls for name in SOURCES}
    checks_count = {c: dict(Counter(r["checks"][c]["status"] for r in results)) for c in CHECKS}
    flags = Counter(f for r in results for f in r["checks"]["cadastre"].get("flags") or [])
    flags.update(f"building:{r['checks']['building']['reason']}" for r in results
                 if r["checks"]["building"]["status"] == OK and r["checks"]["building"]["reason"])
    if status == "ok" and any(r["checks"][c]["status"] == NOT_CHECKED for r in results for c in CHECKS):
        status = "partial"
    summary = {
        "status": status, "targets": len(rows),
        "verdicts": {v: sum(1 for r in results if r["verdict"] == v) for v in VERDICTS},
        "checks": checks_count, "flags": dict(flags), "api_only": len(api_only),
        "api_only_by_kind": dict(Counter(a["kind"] for a in api_only)),
        "external_calls": calls, "external_calls_total": sum(calls.values()),
        "sources": {name: {"available": ctx.sources[name].cfg is not None,
                           "disabled": ctx.sources[name].disabled,
                           "error": ctx.sources[name].error} for name in SOURCES},
        "import": import_summary,
        "tolerances": {"land_area_round_m2": str(AREA_STEP),
                       "polygon_area_warn_pct": POLYGON_AREA_WARN_REL * 100,
                       "stored_geom_diff_pct": STORED_GEOM_DIFF_REL * 100},
        "started_at": started.isoformat(), "finished_at": datetime.now(UTC).isoformat(),
    }
    from app.services.parcel_corrections import build_proposal, proposal_hash

    proposal = build_proposal(db, district_id, results, api_only)
    summary["proposal"] = {k: len(v) for k, v in proposal.items()}
    run_id, phash = None, None
    if store:
        run = ParcelVerificationRun(
            district_id=district_id, actor_id=actor_id, via=via, status=status,
            finished_at=datetime.now(UTC), targets=len(rows), external_calls=calls,
            summary=summary, results=results, api_only=api_only, proposal=proposal)
        db.add(run)
        db.flush()
        run_id = str(run.id)
        run.proposal_hash = phash = proposal_hash(run_id, proposal)
        db.flush()
    write_audit(db, actor_id, "parcels.verify", f"district:{district_id}", {
        "via": via, "status": status, "targets": len(rows), "stored": store,
        "verdicts": summary["verdicts"], "api_only": len(api_only),
        "external_calls": summary["external_calls_total"]})
    db.flush()
    return {"run_id": run_id, "district_id": str(district_id), "summary": summary,
            "results": results, "api_only": api_only, "proposal": proposal,
            "proposal_hash": phash}


# ---- reporting -------------------------------------------------------------------------------
CSV_HEADER = [
    "구분", "pnu", "지번", "판정", "판정_근거", "참고",
    "토지대장", "토지대장_사유", "지목_DB", "지목_대장", "면적_DB", "면적_대장",
    "지적도", "지적도_사유", "지적도_지번", "도형면적", "면적차이_pct", "지적도_플래그",
    "주소API", "주소API_사유", "건축물대장", "건축물대장_사유", "대장_건물", "DB_건물",
    "DB에_없는_대장건물", "대장에_없는_DB건물", "가져오기", "가져오기_사유", "대체_PNU_힌트",
]
_ORDER = {FILE_ONLY: 0, API_ONLY: 1, SOURCE_CONFLICT: 2, CHECK_FAILED: 3, CONSISTENT: 4}


def csv_rows(results: list[dict], api_only: list[dict], issues_only: bool = True) -> list[list]:
    """FILE_ONLY and API_ONLY first (the items to check against 구청 자료), then conflicts."""
    out: list[list] = []
    for r in sorted(results, key=lambda r: (_ORDER.get(r["verdict"], 9), r["pnu"])):
        if issues_only and r["verdict"] == CONSISTENT:
            continue
        c = r["checks"]
        la, ca, ad, bu, im = c["land"], c["cadastre"], c["address"], c["building"], c["import"]
        hints = "; ".join(f"{h['kind']}:{h['alt_lot']}({h['alt_pnu']})" for h in r.get("hints") or [])
        out.append([
            "필지", r["pnu"], r["jibun"], r["verdict"], "; ".join(r["verdict_reasons"]), r.get("note"),
            la["status"], la.get("reason"), la.get("stored_jimok"), la.get("ledger_jimok"),
            la.get("stored_area"), la.get("ledger_area"),
            ca["status"], ca.get("reason"), ca.get("jibun"), ca.get("polygon_area"),
            ca.get("area_diff_pct"), ",".join(ca.get("flags") or []),
            ad["status"], ad.get("reason"), bu["status"], bu.get("reason"),
            " ".join(bu.get("register_ids") or []), " ".join(bu.get("db_register_ids") or []),
            " ".join(bu.get("missing_in_db") or []), " ".join(bu.get("not_in_register") or []),
            im["status"], im.get("reason"), hints,
        ])
    for a in api_only:
        via = f" (주지번 PNU {a['from_pnu']})" if a.get("from_pnu") else ""
        out.insert(sum(1 for r in out if r[3] == FILE_ONLY), [
            "대장에만", a["pnu"], a.get("jibun"), API_ONLY, a["reason"], (a.get("note") or "") + via,
            *[None] * 16, a["register_id"], None,
            a["register_id"] if a["kind"] == "building" else None, None, None, None, None,
        ])
    return out
