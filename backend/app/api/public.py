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
    RATE_KEYS,
    SNAPSHOT_OUTDATED,
    effective_result,
    latest_snapshot,
)
from app.engine.types import Population
from app.services.data_checks import household_units
from app.services.scope import scope_sql

router = APIRouter(prefix="/api/public")

TREND_DAYS = 90
# Public count cells of ONE population (0012): the DERIVED unit results. "agree" is the rate
# numerator; a multi-owner unit whose members' agreement has not reached the joint threshold is
# 미확인/보류 (or 비동의 once unreachable), never 동의. The cells always sum to the denominator.
CELLS = ("agree", "disagree", "pending", "unknown")


def public_cells(rate: dict | None) -> dict[str, int]:
    raw = (rate or {}).get("counts_by_result") or {}
    return {
        "agree": int(raw.get("AGREE", 0)),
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
    "통합 동의율은 토지 또는 건축물의 소유자(토지등소유자)를 한 집단으로 보아, 건축물과 건물 없는 "
    "토지를 사람 단위로 합산합니다(한 사람이 건물과 토지를 함께 가져도 1인). "
    "건물 동의율(건물·호 소유자)과 토지 동의율(토지 소유자 수)은 따로 함께 보여 줍니다. "
    "한 사람의 동의는 한 번 입력되어 그 사람이 속한 두 동의율에 모두 반영됩니다. "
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
    "LAND_TARGET_NOT_SET": "토지 목표 동의율 미설정 (잠정)",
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


def rate_withheld(rate: dict | None, m: int, num_key: str) -> bool:
    """Single rule for the latest summary and every trend day, applied PER POPULATION: True
    when the rate (num_key = intent_agree | official_agree) could reveal a small count."""
    rate = rate or {}
    den = int(rate.get("denominator") or 0)
    if den < m:
        return True
    if any(_small(v, m) for v in public_cells(rate).values()):
        return True
    if rate.get(num_key) is None:
        return True
    num = int(rate[num_key])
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



def policy_target(rate: dict | None, res: dict) -> dict | None:
    """(M) The APPROVED policy target {num, den, op} of ONE population; None without one. The
    target is policy (entered and approved by a SUPER_ADMIN), never a hard-coded default."""
    pol = res.get("policy") or {}
    t = (rate or {}).get("target") or {}
    if pol.get("approved") is not True or not t.get("den") or t.get("op") not in ("GTE", "GT"):
        return None
    return {"num": int(t["num"]), "den": int(t["den"]), "op": t["op"]}


def policy_interim_target(rate: dict | None, res: dict) -> dict | None:
    """(0017) The APPROVED policy's interim (1차) 건물 target {num, den, op}; None without one (and
    always None for the land rate, which never carries it). Only next to a final target."""
    if policy_target(rate, res) is None:
        return None
    t = (rate or {}).get("interim_target") or {}
    if not t.get("den") or t.get("op") not in ("GTE", "GT"):
        return None
    return {"num": int(t["num"]), "den": int(t["den"]), "op": t["op"]}


def _trend(db: Session, m: int, key: str) -> list[dict]:
    since = datetime.now(UTC) - timedelta(days=TREND_DAYS)
    rows = db.execute(
        select(CalculationSnapshot.created_at, CalculationSnapshot.result)
        .where(CalculationSnapshot.created_at >= since)
        .order_by(CalculationSnapshot.created_at)
    )
    per_day: dict[date, dict] = {}
    for created, result in rows:  # ascending: last write per day wins
        per_day[created.astimezone(KST).date()] = result
    out = []
    for d, r in sorted(per_day.items()):
        rate = (r or {}).get(key)  # pre-0012 snapshots have no population rate: skipped
        if not isinstance(rate, dict):
            continue
        # (Item S, full basis) a snapshot that carries unassigned_assets is plotted on the SAME basis as
        # the headline: rate_all = agree / (units + unassigned), each unassigned asset one 미확인 owner
        # (= intent_rate when nothing is unassigned). A day whose rate_all is withheld by the small-cell
        # rule is dropped -- never replaced by the owner-known figure (one line, one basis).
        if rate.get("unassigned_assets") is not None:
            if rate.get("rate_all_float") is None or rate_all_withheld(rate, m):
                continue
            out.append({"date": d, "rate": rate["rate_all_float"], "basis": "ALL"})
            continue
        # a snapshot from before item S: the owner-known figure, explicitly marked (never guessed upward)
        if rate.get("intent_rate_float") is None or rate_withheld(rate, m, "intent_agree"):
            continue
        out.append({"date": d, "rate": rate["intent_rate_float"], "basis": "OWNER_KNOWN"})
    return out


def _ratio_float(frac: dict | None) -> float | None:
    if not frac or not frac.get("den"):
        return None
    return frac["num"] / frac["den"]


def rate_all_withheld(rate: dict, m: int) -> bool:
    """(Item S) The lower bound agree / (units + unassigned) under the same small-cell rule: withheld
    when its denominator, a unit cell, the unassigned count, the numerator or its complement could
    reveal a small count."""
    den_all = int(rate.get("denominator_all") or 0)
    if den_all < m:
        return True
    if any(_small(v, m) for v in public_cells(rate).values()):
        return True
    num = int(rate.get("intent_agree") or 0)
    return _small(int(rate.get("unassigned_assets") or 0), m) or _small(num, m) or _small(den_all - num, m)


def land_basis_of(population: Population, rate: dict | None) -> str | None:
    """(0013) LAND only: "BUILDINGLESS" (parcels without a building) or "ALL_LOTS" (owners of
    the lots under buildings counted too). A land rate stored before 0013 has no key: it WAS
    computed over all lots, so it is described as such (never relabelled)."""
    if population is not Population.LAND or not isinstance(rate, dict):
        return None
    return rate.get("land_basis") or "ALL_LOTS"


def population_summary(db: Session, res: dict, population: Population, has_snap: bool,
                       min_cell: int) -> tuple[dict, bool]:
    """One population's public block (the same small-cell rules as before 0012, applied to this
    population's own cells). Returns (block, suppressed)."""
    rate = res.get(RATE_KEYS[population])
    cells = public_cells(rate)
    hidden = hidden_cells(cells, min_cell)
    counts = {k: (_suppressed(min_cell) if k in hidden else v) for k, v in cells.items()}

    denominator = int((rate or {}).get("denominator") or 0)
    if not has_snap or rate is None or denominator == 0:
        status = "UNAVAILABLE"
    elif rate.get("provisional"):
        status = "PROVISIONAL"
    else:
        status = "OFFICIAL"

    available = status != "UNAVAILABLE"
    intent_rate = rate.get("intent_rate_float") if available else None
    official_rate = rate.get("official_rate_float") if available else None
    if rate_withheld(rate, min_cell, "intent_agree"):
        intent_rate = None
    official_withheld = rate_withheld(rate, min_cell, "official_agree")
    if official_withheld:
        official_rate = None
    official = status == "OFFICIAL"
    target = policy_target(rate, res)
    target_ratio = (target["num"] / target["den"]) if (official and target) else None
    additional = rate.get("additional_needed") if official else None
    if official_withheld or _small(int((rate or {}).get("official_agree") or 0), min_cell):
        additional = None
    trend = _trend(db, min_cell, RATE_KEYS[population]) if has_snap else []
    voter_units = sum(cells.values()) if (has_snap and rate is not None) else None

    band = None
    if hidden:
        voter_units = None
        intent_rate = official_rate = additional = None
        trend = []
        if available and get_settings().public_rate_band_enabled:
            band = intent_rate_band(counts, min_cell)

    # (Item S) owner-unknown assets + the conservative lower bound; None in snapshots written before
    # item S (unknown, never guessed) and never shown over an empty denominator
    unassigned_raw = (rate or {}).get("unassigned_assets") if has_snap else None
    unassigned: int | dict | None = None
    rate_all = None
    if unassigned_raw is not None:
        n = int(unassigned_raw)
        unassigned = _suppressed(min_cell) if _small(n, min_cell) else n
        if not hidden and not rate_all_withheld(rate, min_cell):
            rate_all = rate.get("rate_all_float")

    reasons: list[str] = []
    if status == "PROVISIONAL":
        for b in [*(res.get("blockers") or []), *((rate or {}).get("reasons") or [])]:
            text_ = PROVISIONAL_REASON_TEXT.get(b)
            if text_ and text_ not in reasons:
                reasons.append(text_)
    elif status == "UNAVAILABLE" and SNAPSHOT_OUTDATED in (res.get("blockers") or []):
        reasons.append(PROVISIONAL_REASON_TEXT[SNAPSHOT_OUTDATED])
    return {
        "population": population.value,
        "voter_units": voter_units,
        "counts": counts,
        "intent_rate": intent_rate,
        "official_rate": official_rate,
        "status": status,
        "target_ratio": target_ratio,
        "target": target,
        # (0017) interim (1차) target, a marker only: the public page never shows its verdict
        "interim_target": policy_interim_target(rate, res),
        "additional_needed": additional,
        "intent_rate_band": band,
        "trend": trend,
        "provisional_reasons": reasons,
        "suppressed": bool(hidden),
        "land_basis": land_basis_of(population, rate),
        "unassigned_assets": unassigned,
        "rate_all": rate_all,
    }, bool(hidden)


def unified_summary(db: Session, res: dict, has_snap: bool, min_cell: int) -> tuple[dict | None, bool]:
    """The 통합 (건물 + 순수 토지, 사람 단위) block with the same small-cell rules; None for a
    snapshot written before the unified rate existed (unknown, never guessed)."""
    rate = res.get("unified_rate")
    if not has_snap or not isinstance(rate, dict):
        return None, False
    cells = public_cells(rate)
    hidden = hidden_cells(cells, min_cell)
    counts = {k: (_suppressed(min_cell) if k in hidden else v) for k, v in cells.items()}
    denominator = int(rate.get("denominator") or 0)
    if denominator == 0:
        status = "UNAVAILABLE"
    elif rate.get("provisional"):
        status = "PROVISIONAL"
    else:
        status = "OFFICIAL"
    available = status != "UNAVAILABLE"
    intent_rate = rate.get("intent_rate_float") if available else None
    if rate_withheld(rate, min_cell, "intent_agree"):
        intent_rate = None
    voter_units = sum(cells.values()) if available else None
    n_un = rate.get("unassigned_assets")
    unassigned: int | dict | None = None
    if n_un is not None:
        unassigned = _suppressed(min_cell) if _small(int(n_un), min_cell) else int(n_un)
    withheld = bool(hidden) or rate_all_withheld(rate, min_cell)
    rate_all = None if (withheld or not available) else rate.get("rate_all_float")
    den_all = None if (withheld or not available) else int(rate.get("denominator_all") or 0)
    trend = _trend(db, min_cell, "unified_rate") if (has_snap and not hidden) else []
    if hidden:
        voter_units = intent_rate = None
    reasons: list[str] = []
    if status == "PROVISIONAL":
        for b in [*(res.get("blockers") or []), *(rate.get("reasons") or [])]:
            text_ = PROVISIONAL_REASON_TEXT.get(b)
            if text_ and text_ not in reasons:
                reasons.append(text_)
    return {
        "status": status, "voter_units": voter_units, "counts": counts, "intent_rate": intent_rate,
        "unassigned_assets": unassigned, "denominator_all": den_all, "rate_all": rate_all,
        "trend": trend, "provisional_reasons": reasons,
        "suppressed": bool(hidden),
    }, bool(hidden)


def build_summary(db: Session, min_cell: int | None = None) -> dict:
    """The anonymous public summary. ``min_cell`` overrides PUBLIC_MIN_CELL (the GitHub Pages
    snapshot passes max(PUBLIC_MIN_CELL, 5), docs/21); everything else is identical."""
    if min_cell is None:
        min_cell = get_settings().public_min_cell
    snap = latest_snapshot(db)
    # pre-0012 snapshots (one combined rate) are read as outdated: both rates unavailable
    res = effective_result(snap.result) if snap is not None else {}
    building, hid_b = population_summary(db, res, Population.BUILDING, snap is not None, min_cell)
    land, hid_l = population_summary(db, res, Population.LAND, snap is not None, min_cell)
    unified, hid_u = unified_summary(db, res, snap is not None, min_cell)
    note = BASIS_NOTE + (SUPPRESSION_NOTE if (hid_b or hid_l or hid_u) else "")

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
        building=building,
        land=land,
        unified=unified,
        by_housing_type=_housing(db, min_cell),
        data_source=_data_source(db),
        basis_note=note,
        min_cell=min_cell,
        # (0014) the snapshot's policy left 국·공유지 소유자 out (only a reading-guide note uses it)
        public_agency_excluded=bool((res.get("policy") or {}).get("exclude_public_owners")),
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
