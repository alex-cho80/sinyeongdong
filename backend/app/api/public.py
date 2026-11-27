"""Public, unauthenticated, read-only aggregate endpoint.

Reads ONLY the latest calculation snapshot and aggregate counts. It never
touches ConsentRecord, and never selects Owner/Ownership columns other than
``source``. Small cells are suppressed so no individual's consent is derivable.
"""
from __future__ import annotations

import threading
import time
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, union
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.models import Building, CalculationSnapshot, Owner, Ownership, Parcel
from app.models.base import Source
from app.schemas.public import PublicSummary
from app.security import ratelimit
from app.services.consent_service import (
    KST,
    agree_incomplete_joint_of,
    effective_result,
    latest_snapshot,
)
from app.services.data_checks import household_units
from app.services.scope import scope_sql

router = APIRouter(prefix="/api/public")

TREND_DAYS = 90
# Public count cells. "agree" is the rate numerator (AGREE units whose co-owner consent is
# established); AGREE units of multi-owner units whose co-owner consent is NOT established
# (counts missing / stale / below threshold) are their own cell, "agree_incomplete_joint"
# (shown as 공유자 동의 확인 중). Together the cells always sum to the denominator.
CELLS = ("agree", "agree_incomplete_joint", "disagree", "pending", "unknown")


def public_cells(res: dict) -> dict[str, int]:
    raw = res.get("counts_by_intent") or {}
    incomplete = agree_incomplete_joint_of(res)
    return {
        "agree": max(0, int(raw.get("AGREE", 0)) - incomplete),
        "agree_incomplete_joint": incomplete,
        "disagree": int(raw.get("DISAGREE", 0)),
        "pending": int(raw.get("PENDING", 0)),
        "unknown": int(raw.get("UNKNOWN", 0)),
    }

HOUSING_LABELS = {
    "DETACHED": "단독주택",
    "MULTI_HOUSEHOLD": "다가구",
    "MULTI_UNIT": "다세대",
    "ROW_HOUSE": "연립",
    "APARTMENT": "아파트",
    "NON_RESIDENTIAL": "비주거",
    "OTHER": "기타",
    "UNCLASSIFIED": "미분류",
}

BASIS_NOTE = (
    "의사 확인 기준 동의율 = 동의 의사가 확인된 대상 ÷ 전체 산정 대상"
    "(미확인·보류·비동의 포함). "
    "공식(잠정) 동의율 = 승인된 정책과 검증된 동의서 기준으로 산정하며, "
    "정책 미승인·소유권 미확인 상태이면 산정 불가 또는 잠정 값입니다."
)
# Why a result is 잠정, in words (data-level blockers only; never a count). A status that is
# not established is said as such, never shown as 0% (docs/09).
PROVISIONAL_REASON_TEXT = {
    "OFFICIAL_LIST_MISSING": "편입 필지 목록 없음 (잠정)",
    "OFFICIAL_LIST_UNCONFIRMED": "편입 필지 목록 미확인 (잠정)",
    "MOCK_DATA_PRESENT": "시험 데이터 포함 (잠정)",
    "AREA_RULE_NOT_IMPLEMENTED": "면적 요건 판정 미구현 (잠정)",
    "SNAPSHOT_OUTDATED": "재계산 전 이전 결과 (잠정)",
}
SUPPRESSION_NOTE = " 일부 집계는 개인 식별 방지를 위해 표시하지 않습니다."

_cache: tuple[float, dict] | None = None
_cache_lock = threading.Lock()


def reset_public_cache() -> None:
    global _cache
    with _cache_lock:
        _cache = None


def _suppressed(min_cell: int) -> dict:
    return {"suppressed": True, "lt": min_cell}


def _data_source(db: Session) -> str:
    sources = union(
        select(Parcel.source), select(Building.source),
        select(Owner.source), select(Ownership.source),
    )
    found = {s for (s,) in db.execute(sources)}
    if not found:
        return "NONE"
    has_mock = Source.MOCK in found
    has_real = any(s != Source.MOCK for s in found)
    return "MIXED" if has_mock and has_real else "MOCK" if has_mock else "REAL"


def _housing(db: Session, min_cell: int) -> list[dict]:
    buckets: dict[str, int] = {}
    for htype, n in db.execute(
        select(Building.housing_type, func.count()).group_by(Building.housing_type)
    ):
        label = HOUSING_LABELS.get(getattr(htype, "value", htype), "미분류")
        buckets[label] = buckets.get(label, 0) + n
    other = buckets.pop("기타", 0)
    shown: list[dict] = []
    for label, n in sorted(buckets.items(), key=lambda kv: (kv[1], kv[0])):
        if n < min_cell:
            other += n
        else:
            shown.append({"type": label, "count": n})
    shown.sort(key=lambda b: (-b["count"], b["type"]))
    if other > 0:
        shown.append({"type": "기타",
                      "count": _suppressed(min_cell) if other < min_cell else other})
    return shown


def _small(v: int, m: int) -> bool:
    return 0 < v < m


def rate_withheld(res: dict, m: int, num_key: str) -> bool:
    """Single rule for the latest summary and every trend day: True when the
    rate (num_key = intent_agree | official_agree) could reveal a small count."""
    den = int(res.get("denominator") or 0)
    if den < m:
        return True
    # every public cell, the incomplete-joint one included (AGREE - intent_agree)
    if any(_small(v, m) for v in public_cells(res).values()):
        return True
    if res.get(num_key) is None:
        return True
    num = int(res[num_key])
    if _small(num, m) or _small(den - num, m):
        return True
    return False


def hidden_cells(cells: dict[str, int], min_cell: int) -> set[str]:
    """The cells published as ``{"suppressed": true, "lt": min_cell}``: every cell in
    1..min_cell-1, plus -- because a lone hidden cell is recoverable by subtraction from any
    total or rate -- the smallest remaining positive cell (the *complement*, which is itself
    >= min_cell)."""
    hidden = {k for k, v in cells.items() if _small(v, min_cell)}
    if hidden:
        rest = sorted((v, k) for k, v in cells.items() if v > 0 and k not in hidden)
        if rest:
            hidden.add(rest[0][1])
    return hidden


def intent_rate_band(counts: dict, min_cell: int) -> int | None:
    """(M) Lower bound of the 의사 확인 기준 rate, in whole percent rounded DOWN to a multiple
    of 5, for a summary whose rate is withheld. Computed from the PUBLISHED counts alone (never
    from a hidden value), so it tells a reader nothing the response does not already imply:

    - the visible ``agree`` count is the numerator (no band when it is hidden or 0);
    - every visible cell counts as itself;
    - each hidden cell counts at its public upper bound: ``min_cell - 1`` for the small ones
      ("5 미만") and, for the one complement cell ``hidden_cells`` adds, the smallest visible
      positive count (the complement is the smallest positive cell not already hidden, so it
      can never exceed any visible positive cell). Counting the complement as 4 would overstate
      the bound -- the complement is >= min_cell by construction.

    None unless at least one cell is hidden, the visible agree count is positive, and the bound
    is >= 5%. Integer arithmetic only. docs/12 §3a."""
    hidden = [k for k, v in counts.items() if isinstance(v, dict)]
    agree = counts.get("agree")
    if not hidden or not isinstance(agree, int) or agree <= 0:
        return None
    visible = [v for v in counts.values() if isinstance(v, int)]
    smallest_visible = min(v for v in visible if v > 0)
    hidden_upper = (len(hidden) - 1) * (min_cell - 1) + smallest_visible
    den_upper = sum(visible) + hidden_upper
    pct = (100 * agree) // den_upper
    band = pct - pct % 5
    return band if band >= 5 else None


def policy_target(res: dict) -> dict | None:
    """(M) The snapshot's APPROVED policy target {num, den, op}; None without one. The target
    is policy (entered and approved by a SUPER_ADMIN), never a hard-coded default."""
    pol = res.get("policy") or {}
    frac = pol.get("target_ratio")
    op = pol.get("target_op")
    if pol.get("approved") is not True or not frac or not frac.get("den") or op not in ("GTE", "GT"):
        return None
    return {"num": int(frac["num"]), "den": int(frac["den"]), "op": op}


def _trend(db: Session, m: int) -> list[dict]:
    since = datetime.now(UTC) - timedelta(days=TREND_DAYS)
    rows = db.execute(
        select(CalculationSnapshot.created_at, CalculationSnapshot.result)
        .where(CalculationSnapshot.created_at >= since)
        .order_by(CalculationSnapshot.created_at)
    )
    per_day: dict[date, dict] = {}
    for created, result in rows:  # ascending: last write per day wins
        per_day[created.astimezone(KST).date()] = result
    return [
        {"date": d, "intent_rate": r.get("intent_rate_float")}
        for d, r in sorted(per_day.items())
        if r.get("intent_rate_float") is not None and not rate_withheld(r, m, "intent_agree")
    ]


def _ratio_float(frac: dict | None) -> float | None:
    if not frac or not frac.get("den"):
        return None
    return frac["num"] / frac["den"]


def build_summary(db: Session) -> dict:
    min_cell = get_settings().public_min_cell
    snap = latest_snapshot(db)
    # legacy snapshots (no `blockers` key) are read as provisional, never OFFICIAL (R3)
    res = effective_result(snap.result) if snap is not None else {}

    cells = public_cells(res)
    hidden = hidden_cells(cells, min_cell)
    counts = {k: (_suppressed(min_cell) if k in hidden else v) for k, v in cells.items()}

    denominator = int(res.get("denominator") or 0)
    if snap is None or denominator == 0:
        status = "UNAVAILABLE"
    elif res.get("provisional"):
        status = "PROVISIONAL"
    else:
        status = "OFFICIAL"

    available = status != "UNAVAILABLE"
    intent_rate = res.get("intent_rate_float") if available else None
    official_rate = res.get("official_rate_float") if available else None
    if rate_withheld(res, min_cell, "intent_agree"):
        intent_rate = None
    official_withheld = rate_withheld(res, min_cell, "official_agree")
    if official_withheld:
        official_rate = None
    official = status == "OFFICIAL"
    target_ratio = _ratio_float((res.get("policy") or {}).get("target_ratio")) if official else None
    additional = res.get("additional_needed") if official else None
    if official_withheld or _small(int(res.get("official_agree") or 0), min_cell):
        additional = None
    trend = _trend(db, min_cell) if snap is not None else []
    voter_units = sum(cells.values()) if snap is not None else None
    note = BASIS_NOTE

    band = None
    if hidden:
        voter_units = None
        intent_rate = official_rate = additional = None
        trend = []
        note += SUPPRESSION_NOTE
        if available and get_settings().public_rate_band_enabled:
            band = intent_rate_band(counts, min_cell)

    # Asset counts follow the calculation scope (official 편입 필지 list once it exists).
    scope = scope_sql(db)
    # 세대수 / 가구수: a partial sum is never shown as a total. None when there are no
    # buildings or ANY in-scope building lacks the value (count of those reported).
    hh_sum, hh_missing, dw_sum, dw_missing, buildings = db.execute(
        select(func.sum(Building.household_count),
               func.count().filter(Building.household_count.is_(None)),
               func.sum(Building.dwelling_count),
               func.count().filter(Building.dwelling_count.is_(None)),
               func.count()).where(scope.building())
    ).one()
    households = int(hh_sum) if buildings and not hh_missing and hh_sum is not None else None
    dwellings = int(dw_sum) if buildings and not dw_missing and dw_sum is not None else None
    parcels = db.scalar(select(func.count()).select_from(Parcel).where(scope.parcel())) or 0
    hh_zero = db.scalar(select(func.count()).select_from(Building)
                        .where(scope.building(), Building.household_count == 0)) or 0
    units, unit_buildings = household_units(db, scope)

    # Floored to the minute: second precision makes a single change easier to
    # attribute (D1, together with the 60 s cache).
    updated = snap.created_at.replace(second=0, microsecond=0) if snap is not None else None
    as_of = date.fromisoformat(res["as_of"]) if res.get("as_of") else None
    return PublicSummary(
        as_of=as_of,
        updated_at=updated,
        parcels=parcels,
        buildings=buildings,
        households=households,
        dwellings=dwellings,
        households_unknown_buildings=int(hh_missing or 0),
        dwellings_unknown_buildings=int(dw_missing or 0),
        households_zero_buildings=int(hh_zero),
        exclusive_units=units,
        exclusive_units_buildings=unit_buildings,
        voter_units=voter_units,
        counts=counts,
        intent_rate=intent_rate,
        official_rate=official_rate,
        official_status=status,
        target_ratio=target_ratio,
        target=policy_target(res),
        additional_needed=additional,
        intent_rate_band=band,
        trend=trend,
        by_housing_type=_housing(db, min_cell),
        data_source=_data_source(db),
        basis_note=note,
        min_cell=min_cell,
        provisional_reasons=[PROVISIONAL_REASON_TEXT[b] for b in (res.get("blockers") or [])
                             if b in PROVISIONAL_REASON_TEXT] if status == "PROVISIONAL" else [],
    ).model_dump(mode="json")


def _client_key(request: Request) -> str:
    # request.client is the REAL browser address: uvicorn runs with --proxy-headers and
    # --forwarded-allow-ips=<the Next proxy only>, and the Next server appends the
    # connecting peer to X-Forwarded-For (frontend/server.mjs). An untrusted peer's
    # X-Forwarded-For is ignored by uvicorn.
    return request.client.host if request.client else "unknown"


@router.get("/summary", response_model=PublicSummary)
def public_summary(request: Request, db: Session = Depends(get_session)):
    """Served from a process cache (``PUBLIC_CACHE_SECONDS``, default 60 s). Only cache
    MISSES count against the per-client limit (``PUBLIC_RATE_LIMIT`` per
    ``PUBLIC_RATE_WINDOW_S``); cache hits are free."""
    global _cache
    s = get_settings()
    ttl = max(0, int(s.public_cache_seconds))
    now = time.monotonic()
    with _cache_lock:
        cached = _cache
    if cached is not None and cached[0] > now:
        body = cached[1]
    else:
        key = _client_key(request)
        window = int(s.public_rate_window_s)
        if not ratelimit.public_limiter.hit(key, int(s.public_rate_limit), window):
            retry = ratelimit.public_limiter.retry_after(key, window)
            raise HTTPException(status_code=429, detail="rate_limited",
                                headers={"Retry-After": str(retry)})
        body = build_summary(db)
        with _cache_lock:
            _cache = (now + ttl, body)
    return JSONResponse(body, headers={"Cache-Control": f"public, max-age={ttl}"})


@router.api_route(
    "/{rest:path}",
    methods=["POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    include_in_schema=False,
)
def public_read_only(rest: str) -> Response:
    return Response(status_code=405, headers={"Allow": "GET"})
