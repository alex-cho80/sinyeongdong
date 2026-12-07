"""Admin dashboard: connection health, data provenance and the latest snapshot.

Status per service kind (best connection of that kind wins):
- CONNECTED       enabled, has a key (MOCK needs none) and its most recent event
                  (connection test or finished sync) succeeded
- ERROR           enabled, has a key and its most recent event failed
- NOT_CONFIGURED  no connection, no key, disabled, or never tested/synced yet
Never returns keys or owner data.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.integrations.redact import scrub
from app.models import (
    ApiConnection,
    AssetType,
    BatchStatus,
    BuildingUnit,
    ImportBatch,
    Ownership,
    ApiSyncLog,
    Building,
    BuildingParcel,
    DistrictBoundary,
    HousingType,
    Owner,
    Parcel,
    ServiceKind,
    Source,
    User,
)
from app.security.crypto import decrypt
from app.security.rbac import Role, require_role
from app.services import data_checks
from app.services.scope import scope_sql
from app.services.consent_service import effective_result, latest_snapshot, official_list_of

router = APIRouter(prefix="/api/admin", tags=["admin-dashboard"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
ALWAYS = (ServiceKind.ADDRESS, ServiceKind.BUILDING_REGISTER, ServiceKind.LAND_REGISTER)
_RANK = {"CONNECTED": 2, "ERROR": 1, "NOT_CONFIGURED": 0}


def _secret(c: ApiConnection) -> list[str]:
    if not c.key_encrypted:
        return []
    try:
        return [decrypt(c.key_encrypted)]
    except Exception:  # noqa: BLE001
        return []


def _conn_status(db: Session, c: ApiConnection) -> dict:
    last_log = db.scalars(
        select(ApiSyncLog)
        .where(ApiSyncLog.connection_id == c.id, ApiSyncLog.finished_at.is_not(None))
        .order_by(ApiSyncLog.finished_at.desc(), ApiSyncLog.id)
        .limit(1)
    ).first()
    events: list[tuple[datetime, bool, str | None]] = []
    if c.last_test_at is not None and c.last_test_ok is not None:
        events.append((c.last_test_at, bool(c.last_test_ok), c.last_test_message))
    if last_log is not None:
        events.append((last_log.finished_at, bool(last_log.ok), last_log.error))
    latest = max(events, key=lambda e: e[0]) if events else None
    keyed = bool(c.key_encrypted) or c.service_kind == ServiceKind.MOCK
    if not (c.enabled and keyed) or latest is None:
        status = "NOT_CONFIGURED"
    else:
        status = "CONNECTED" if latest[1] else "ERROR"
    err = None
    if status == "ERROR" and latest[2]:
        err = scrub(latest[2], _secret(c))[:300]
    return {
        "status": status,
        "last_sync_at": last_log.finished_at if last_log else None,
        "last_error": err,
    }


def _connections(db: Session) -> list[dict]:
    rows = db.scalars(select(ApiConnection)
                      .where(ApiConnection.service_kind != ServiceKind.GITHUB_PAGES)  # not a data source
                      .order_by(ApiConnection.created_at, ApiConnection.id))
    by_kind: dict[ServiceKind, list[dict]] = {k: [] for k in ALWAYS}
    for c in rows:
        by_kind.setdefault(c.service_kind, []).append(_conn_status(db, c))
    out = []
    for kind, states in by_kind.items():
        if not states:
            out.append({"service_kind": kind.value, "status": "NOT_CONFIGURED",
                        "last_sync_at": None, "last_error": None})
            continue
        best = max(states, key=lambda s: _RANK[s["status"]])
        syncs = [s["last_sync_at"] for s in states if s["last_sync_at"] is not None]
        out.append({"service_kind": kind.value, "status": best["status"],
                    "last_sync_at": max(syncs) if syncs else None,
                    "last_error": best["last_error"]})
    return out


def _by_source(db: Session, model) -> dict[str, int]:
    counts = {s.value: 0 for s in (Source.MOCK, Source.IMPORT, Source.API, Source.MANUAL)}
    for src, n in db.execute(select(model.source, func.count()).group_by(model.source)):
        counts[Source(src).value] = int(n)
    return counts


_RATE_FIELDS = (
    "population", "denominator", "voter_units", "excluded_units", "counts_by_result",
    "intent_agree", "intent_rate_float", "official_agree", "official_rate_float",
    "agree_unverified", "provisional", "reasons", "target", "target_reached",
    "additional_needed", "joint_units", "joint_partial", "land_basis",
    # (Item S) owner-unknown assets and the lower bound over units + those assets
    "unassigned_assets", "denominator_all", "rate_all_float",
    # (0014) 재산관리청 units left out by the policy
    "excluded_public_units",
    # (S-4) BUILDING only: how the 동의 대상 is made up (None for LAND and in older snapshots)
    "composition",
    # (0017) BUILDING only: the interim (1차) target, its verdict and gap (official results only)
    "interim_target", "interim_target_reached", "interim_additional_needed",
)


def _rate(rate: dict | None) -> dict | None:
    if not isinstance(rate, dict):
        return None
    out = {k: rate.get(k) for k in _RATE_FIELDS}
    out["intent_rate"] = out.pop("intent_rate_float")
    out["official_rate"] = out.pop("official_rate_float")
    out["rate_all"] = out.pop("rate_all_float")  # None in snapshots written before item S
    if out.get("population") == "LAND" and not out.get("land_basis"):
        out["land_basis"] = "ALL_LOTS"  # stored before 0013: it was computed over all lots
    if out.get("population") != "LAND":
        out.pop("land_basis", None)
    return out


_UNIFIED_FIELDS = (
    "basis", "denominator", "excluded_units", "counts_by_result", "intent_agree", "intent_rate_float",
    "provisional", "reasons", "unassigned_assets", "unassigned_building", "unassigned_land",
    "denominator_all", "rate_all_float", "targets",
)


def _unified(rate: dict | None) -> dict | None:
    """통합 동의율 (토지등소유자 한 집단, 사람 단위); None in a snapshot written before it existed."""
    if not isinstance(rate, dict):
        return None
    out = {k: rate.get(k) for k in _UNIFIED_FIELDS}
    out["intent_rate"] = out.pop("intent_rate_float")
    out["rate_all"] = out.pop("rate_all_float")
    return out


def _latest_snapshot(db: Session) -> dict | None:
    # one definition of "latest" (same tie-break as the consent screen and the public page)
    snap = latest_snapshot(db)
    if snap is None:
        return None
    # pre-0012 snapshots (one combined rate) are read as outdated: both rates None, provisional
    r = effective_result(snap.result)
    ds = r.get("data_source") or {}
    return {
        "as_of": r.get("as_of"),
        "created_at": snap.created_at,
        "policy_version": snap.policy_version,
        # True while EITHER rate is provisional; each rate has its own flag and reasons
        "provisional": r.get("provisional"),
        # (0012) 건물 동의율 / 토지 동의율: {denominator, counts_by_result, intent_*, official_*,
        # provisional, reasons, target, target_reached, additional_needed, joint_*}; None = no
        # current result (outdated snapshot). There is no combined rate.
        "building_rate": _rate(r.get("building_rate")),
        "land_rate": _rate(r.get("land_rate")),
        "unified_rate": _unified(r.get("unified_rate")),
        "unverified_asset_count": ds.get("unverified_asset_count"),
        "blockers": r.get("blockers"),
        "reasons": r.get("reasons"),
        # {present, source, status, confirmed_at}; older snapshots stored only a boolean
        "official_list": official_list_of(ds),
    }


def _coverage(db: Session) -> dict:
    """In-scope data coverage: parcel shapes, building names, imported 호, owners (counts only)."""
    s = scope_sql(db)
    parcels, with_geom = db.execute(
        select(func.count(), func.count().filter(Parcel.geom.is_not(None))).select_from(Parcel)
        .where(s.parcel())).one()
    buildings, named = db.execute(
        select(func.count(), func.count().filter(func.length(func.btrim(Building.name)) > 0))
        .select_from(Building).where(s.building())).one()
    units, unit_buildings = data_checks.household_units(db, s)
    owners, provisional = db.execute(
        select(func.count(), func.count().filter(Owner.is_provisional.is_(True))).select_from(Owner)).one()
    return {"parcels": int(parcels), "parcels_with_geom": int(with_geom), "buildings": int(buildings),
            "buildings_named": int(named), "units": int(units or 0), "unit_buildings": unit_buildings,
            "owners": int(owners), "owners_provisional": int(provisional)}


def _work(db: Session) -> dict:
    """Inputs of the "해야 할 일" checklist; the screen derives the items from these counts."""
    s = scope_sql(db)
    if not s.official_list:
        status = "MISSING"
    else:
        status = "UNCONFIRMED" if db.scalar(select(exists().where(data_checks.unconfirmed_list_where()))) \
            else "CONFIRMED"
    has_owner = exists().where(Ownership.asset_type == AssetType.UNIT, Ownership.asset_id == BuildingUnit.id)
    no_owner = db.scalar(select(func.count()).select_from(BuildingUnit).where(s.unit(), ~has_owner)) or 0
    checks = data_checks.summary(db)
    total = lambda sev: sum(c["count"] or 0 for c in checks if c["severity"] == sev)  # noqa: E731
    # (L) 단독 등 호 목록 없는 건물 / 토지만 있는 '대' 필지 without an owner
    from app.api.admin_standalone import land_only_where, standalone_buildings_where

    no_bld_owner = db.scalar(select(func.count()).select_from(Building).where(
        standalone_buildings_where(s),
        ~exists().where(Ownership.asset_type == AssetType.BUILDING, Ownership.asset_id == Building.id))) or 0
    no_land_owner = db.scalar(select(func.count()).select_from(Parcel).where(
        land_only_where(s), ~exists().where(Ownership.asset_type == AssetType.LAND, Ownership.asset_id == Parcel.id))) or 0
    return {"parcel_list_status": status, "units_without_owner": int(no_owner),
            "buildings_without_owner": int(no_bld_owner), "land_only_without_owner": int(no_land_owner),
            # (P) groups of owners whose normalised names are equal (a person must be ONE owner)
            "duplicate_owner_names": data_checks._total(db, data_checks._q_duplicate_names(db)),
            "validation_warnings": total("warning"), "validation_blockers": total("blocker")}


def _recent_activity(db: Session) -> dict:
    """Last 5 sync runs and imports: kinds, times, outcome and counts — never file names, error
    texts or row values (an import summary may echo cells)."""
    syncs = [
        {"service_kind": kind.value, "started_at": log.started_at, "finished_at": log.finished_at,
         "ok": log.ok, "fetched": log.fetched}
        for log, kind in db.execute(
            select(ApiSyncLog, ApiConnection.service_kind)
            .join(ApiConnection, ApiConnection.id == ApiSyncLog.connection_id)
            .order_by(ApiSyncLog.started_at.desc(), ApiSyncLog.id).limit(5))
    ]
    imports = []
    for b in db.scalars(select(ImportBatch).order_by(ImportBatch.created_at.desc(), ImportBatch.id).limit(5)):
        summ = b.summary if isinstance(b.summary, dict) else {}
        num = lambda k: summ.get(k) if isinstance(summ.get(k), int) else None  # noqa: E731
        imports.append({"kind": b.kind, "status": BatchStatus(b.status).value, "created_at": b.created_at,
                        "rows": num("rows"), "valid": num("valid")})
    return {"syncs": syncs, "imports": imports}


@router.get("/dashboard")
def dashboard(_: User = Depends(READ), db: Session = Depends(get_session)) -> dict:
    parcels, buildings = _by_source(db, Parcel), _by_source(db, Building)
    linked = exists().where(BuildingParcel.parcel_id == Parcel.id)
    unmatched = db.scalar(
        select(func.count()).select_from(Parcel)
        .where(~linked, Parcel.no_building_at.is_(None))
    ) or 0
    unclassified = db.scalar(
        select(func.count()).select_from(Building)
        .where(Building.housing_type == HousingType.UNCLASSIFIED)
    ) or 0
    has_boundary = db.scalar(select(exists().where(DistrictBoundary.id.is_not(None))))
    return {
        "connections": _connections(db),
        "counts_by_source": {k: parcels[k] + buildings[k] for k in parcels},
        "counts_by_source_detail": {"parcels": parcels, "buildings": buildings},
        "unclassified_buildings": int(unclassified),
        "unmatched_parcels": int(unmatched),
        # (G) 임시 소유자 from 세대 동의 입력: confirm the names once the owner register exists
        "provisional_owners": int(db.scalar(
            select(func.count()).select_from(Owner).where(Owner.is_provisional.is_(True))) or 0),
        "boundary": "AVAILABLE" if has_boundary else "UNAVAILABLE",
        "latest_snapshot": _latest_snapshot(db),
        # spec 7 items 2-3; null = unknown (some value missing), never 0
        "area": data_checks.area_metrics(db),
        # (I) register 세대수/가구수 (NOT actual households) + imported 전유 호, same rules as public
        "households": data_checks.household_metrics(db),
        # (J) the dashboard's work queue, data coverage and recent activity (counts only)
        "coverage": _coverage(db),
        "work": _work(db),
        "recent_activity": _recent_activity(db),
    }
