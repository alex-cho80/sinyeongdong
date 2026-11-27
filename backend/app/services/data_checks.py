"""Data-quality checks shared by the provisional rule, the data_gaps export and
the 데이터 검증 screen. One definition per gap, so the three never disagree.

Provisional rule v0 (needs 행정기관 확인) — "소유권 미확인" is the sum of, over
the IN-SCOPE assets only (``app.services.scope``: the official 편입 필지 list):
- Ownership rows with ``verified = False``;
- Parcels with no LAND ownership;
- Buildings WITHOUT any units that have no BUILDING ownership;
- Building units that have no UNIT ownership.
A building that has units is judged by its units only, so it is never counted
twice. Any non-zero total keeps the official rate 잠정.

Data blockers (``blocker_codes``) keep it 잠정 as well, independently of counts:
OFFICIAL_LIST_MISSING (no DistrictParcel row yet: everything stored is in scope) and
MOCK_DATA_PRESENT (any IN-SCOPE parcel / building / unit / owner / ownership has source
MOCK: test data never feeds an official result). AREA_RULE_NOT_IMPLEMENTED is added by
``consent_service`` from the policy.

Nothing here selects owner contact.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from decimal import Decimal

from sqlalchemy import String, case, cast, exists, func, literal, select, union_all
from sqlalchemy.orm import Session

from app.engine.types import OwnerKind
from app.models import (
    AssetType,
    BatchStatus,
    Building,
    BuildingParcel,
    BuildingUnit,
    ConsentRecord,
    District,
    DistrictBoundary,
    DistrictParcel,
    HousingType,
    ImportBatch,
    Owner,
    Ownership,
    Parcel,
    Source,
    VoterUnitRow,
)
from app.models.assets import PARCEL_LIST_CONFIRMED, PARCEL_LIST_UNCONFIRMED
from app.services.unit_labels import unit_label
from app.services.scope import (
    OFFICIAL_LIST_MISSING,
    OUTSIDE_DISTRICT,
    ScopeSql,
    has_official_list,
    scope_sql,
)


# ---- shared conditions ------------------------------------------------------------
def parcel_has_land_ownership():
    return exists().where(
        (Ownership.asset_type == AssetType.LAND) & (Ownership.asset_id == Parcel.id)
    )


def building_has_units():
    return exists().where(BuildingUnit.building_id == Building.id)


def building_has_ownership():
    return exists().where(
        (Ownership.asset_type == AssetType.BUILDING) & (Ownership.asset_id == Building.id)
    )


def unit_has_ownership():
    return exists().where(
        (Ownership.asset_type == AssetType.UNIT) & (Ownership.asset_id == BuildingUnit.id)
    )


def parcel_has_building():
    return exists().where(BuildingParcel.parcel_id == Parcel.id)


def land_ownership_on_building_lot():
    """This Ownership is a LAND ownership of a lot UNDER a building (대지권 of a 호 owner, the lot
    of a 단독/근생 owner, …)."""
    return (Ownership.asset_type == AssetType.LAND) & exists().where(
        BuildingParcel.parcel_id == Ownership.asset_id)


def public_owners_excluded(db: Session) -> bool:
    """(0014) The current policy's ``exclude_public_owners``: PUBLIC owners create no unit, so their
    ownership facts (unverified rows) are no calculation input and never keep a rate 잠정."""
    from app.services.consent_service import current_policy

    return current_policy(db).exclude_public_owners


def land_counts_building_lots(db: Session) -> bool:
    """(0013) The current policy's ``land_include_building_lots``. False (default): the lots under
    buildings are not an input of any rate (the 토지 동의율 is over parcels WITHOUT a building and
    the 건물 동의율 over buildings/호), so their LAND ownership facts — a missing lot owner, an
    unverified 대지권 placeholder — neither create units nor keep a rate provisional."""
    from app.services.consent_service import current_policy

    return current_policy(db).land_include_building_lots


def orphan_parcels_where(include_building_lots: bool = True):
    cond = ~parcel_has_land_ownership()
    return cond if include_building_lots else cond & ~parcel_has_building()


def unverified_ownerships_where(include_building_lots: bool = True, exclude_public: bool = False):
    cond = Ownership.verified.is_(False)
    if not include_building_lots:
        cond = cond & ~land_ownership_on_building_lot()
    if exclude_public:  # (0014) an excluded 재산관리청's own rows are no calculation input
        public = (select(Owner.id).where(Owner.id == Ownership.owner_id, Owner.kind == OwnerKind.PUBLIC)
                  .correlate(Ownership))  # only the ownership is outer: the owner is always this subquery's
        cond = cond & ~exists(public)
    return cond


def buildings_without_ownership_where():
    """Only buildings without units: a building with units is judged by its units."""
    return ~building_has_units() & ~building_has_ownership()


def units_without_ownership_where():
    return ~unit_has_ownership()


def _count(db: Session, model, *where) -> int:
    stmt = select(func.count()).select_from(model)
    for w in where:
        stmt = stmt.where(w)
    return int(db.scalar(stmt) or 0)


BLOCKER_KEYS = (
    "unverified_ownerships",
    "parcels_without_ownership",
    "buildings_without_ownership",
    "units_without_ownership",
)


def unassigned_building_split(db: Session, s: ScopeSql) -> dict[str, int]:
    """(Item S) The BUILDING population's owner-unknown assets, split: 호 without a UNIT owner and
    buildings WITHOUT a 호 list and without a BUILDING owner (the sum is ``unassigned_assets``)."""
    return {"units": _count(db, BuildingUnit, units_without_ownership_where(), s.unit()),
            "buildings": _count(db, Building, buildings_without_ownership_where(), s.building())}


def building_population_assets(db: Session, s: ScopeSql) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """The assets of the BUILDING population, in scope: (호 ids, ids of buildings WITHOUT a 호 list).
    A building with a 호 list is represented by its 호 only (as in the provisional rule v0)."""
    units = set(db.scalars(select(BuildingUnit.id).where(s.unit())))
    standalone = set(db.scalars(select(Building.id).where(~building_has_units(), s.building())))
    return units, standalone


def unassigned_assets(db: Session, s: ScopeSql | None = None,
                      include_building_lots: bool | None = None) -> dict[str, int]:
    """(Item S) In-scope assets that belong to a population but have NO owner yet, so they create
    no unit and are missing from the owner-known denominator.

    - BUILDING: 호 without a UNIT owner + buildings WITHOUT a 호 list and without a BUILDING owner
      (exactly the provisional-rule gaps units_without_ownership + buildings_without_ownership).
    - LAND: building-less parcels with 지목 '대' and no LAND owner (the 토지만 tab's default basis).
      Roads / 국공유 (other 지목) are NOT counted per parcel: they follow the PUBLIC-agency rule
      (one agency = one 토지소유자) once an owner is assigned. With the policy switch
      ``land_include_building_lots`` the lots under buildings without a LAND owner count too.
    """
    s = s or scope_sql(db)
    lots = land_counts_building_lots(db) if include_building_lots is None else include_building_lots
    split = unassigned_building_split(db, s)
    building = split["units"] + split["buildings"]
    land =_count(db, Parcel, ~parcel_has_land_ownership(), ~parcel_has_building(),
                  Parcel.jimok == "대", s.parcel())
    if lots:
        land += _count(db, Parcel, ~parcel_has_land_ownership(), parcel_has_building(), s.parcel())
    return {"BUILDING": building, "LAND": land}


def unverified_breakdown(db: Session, s: ScopeSql | None = None,
                         include_building_lots: bool | None = None) -> dict[str, int]:
    """Counts behind the provisional rule v0 (see module docstring), in scope only. (0013) Lots
    under buildings count only when the policy puts them in the 토지 population."""
    s = s or scope_sql(db)
    lots = land_counts_building_lots(db) if include_building_lots is None else include_building_lots
    return {
        "unverified_ownerships": _count(
            db, Ownership, unverified_ownerships_where(lots, public_owners_excluded(db)), s.ownership()),
        "parcels_without_ownership": _count(db, Parcel, orphan_parcels_where(lots), s.parcel()),
        "buildings_without_ownership": _count(
            db, Building, buildings_without_ownership_where(), s.building()),
        "units_without_ownership": _count(
            db, BuildingUnit, units_without_ownership_where(), s.unit()),
    }


MOCK_DATA_PRESENT = "MOCK_DATA_PRESENT"


def _mock_rows(s: ScopeSql):
    """(kind, id, label) of every in-scope MOCK row (assets, owners, ownerships)."""
    mock = Source.MOCK
    return union_all(
        select(literal("PARCEL").label("kind"), cast(Parcel.id, String).label("id"),
               Parcel.pnu.label("label")).where(Parcel.source == mock, s.parcel()),
        select(literal("BUILDING"), cast(Building.id, String), Building.register_id)
        .where(Building.source == mock, s.building()),
        select(literal("UNIT"), cast(BuildingUnit.id, String),
               func.concat_ws(" ", BuildingUnit.dong, BuildingUnit.ho))
        .where(BuildingUnit.source == mock, s.unit()),
        select(literal("OWNER"), cast(Owner.id, String), Owner.display_name)
        .where(Owner.source == mock, s.owner()),
        select(literal("OWNERSHIP"), cast(Ownership.id, String), cast(Ownership.asset_type, String))
        .where(Ownership.source == mock, s.ownership()),
    )


def has_mock_in_scope(db: Session, s: ScopeSql | None = None) -> bool:
    s = s or scope_sql(db)
    return bool(db.scalar(select(exists(_mock_rows(s).subquery().select()))))


OFFICIAL_LIST_UNCONFIRMED = "OFFICIAL_LIST_UNCONFIRMED"


def _listed_districts():
    """Districts that have at least one 편입 필지 (their list exists)."""
    return exists().where(DistrictParcel.district_id == District.id)


def unconfirmed_list_where():
    return _listed_districts() & (District.parcel_list_status != PARCEL_LIST_CONFIRMED)


def official_list_info(db: Session, s: ScopeSql | None = None) -> dict:
    """Snapshot/export view of the list: present?, source, status, confirmed_at. With several
    listed districts the status is CONFIRMED only when every list is confirmed."""
    s = s or scope_sql(db)
    if not s.official_list:
        return {"present": False, "source": None, "status": None, "confirmed_at": None}
    rows = db.execute(
        select(District.parcel_list_source, District.parcel_list_status,
               District.parcel_list_confirmed_at)
        .where(_listed_districts()).order_by(District.created_at, District.id)
    ).all()
    confirmed = all(st == PARCEL_LIST_CONFIRMED for _src, st, _at in rows)
    sources = [src for src, _st, _at in rows if src]
    dates = [at for _src, _st, at in rows if at is not None]
    return {
        "present": True,
        "source": "; ".join(sources) or None,
        "status": PARCEL_LIST_CONFIRMED if confirmed else PARCEL_LIST_UNCONFIRMED,
        "confirmed_at": max(dates).isoformat() if confirmed and dates else None,
    }


def blocker_codes(db: Session, s: ScopeSql | None = None) -> list[str]:
    """Data-level reasons that force the result provisional (never a count)."""
    s = s or scope_sql(db)
    out: list[str] = []
    if not s.official_list:
        out.append(OFFICIAL_LIST_MISSING)
    elif db.scalar(select(exists().where(unconfirmed_list_where()))):
        # the list exists but the 구청 has not confirmed it: never an official result
        out.append(OFFICIAL_LIST_UNCONFIRMED)
    if has_mock_in_scope(db, s):
        out.append(MOCK_DATA_PRESENT)
    return out


def _sum_or_none(db: Session, col, model, *where) -> tuple[Decimal | None, int, int]:
    """(sum, rows missing the value, rows) — the sum is None when ANY row lacks it or
    there is no row: a partial sum is never reported as the total."""
    stmt = select(func.sum(col), func.count().filter(col.is_(None)), func.count()).select_from(model)
    for w in where:
        stmt = stmt.where(w)
    total, missing, n = db.execute(stmt).one()
    missing, n = int(missing or 0), int(n or 0)
    if n == 0 or missing:
        return None, missing, n
    return Decimal(total).quantize(Decimal("0.01")), missing, n


def area_metrics(db: Session, s: ScopeSql | None = None) -> dict:
    """Spec 7 items 2-3: 전체 토지면적 (in-scope Parcel.area_m2) and 정비구역 편입 면적
    (DistrictParcel.included_area_m2). The area-based consent rate is a documented Phase-2
    gap: ``area_consent_rate`` is always None (never shown as 0)."""
    s = s or scope_sql(db)
    land, land_missing, parcels = _sum_or_none(db, Parcel.area_m2, Parcel, s.parcel())
    if s.official_list:
        inc, inc_missing, listed = _sum_or_none(
            db, DistrictParcel.included_area_m2, DistrictParcel)
    else:
        inc, inc_missing, listed = None, 0, 0
    return {
        "official_list": s.official_list,
        "parcels": parcels,
        "land_area_m2": None if land is None else str(land),
        "land_area_missing": land_missing,
        "listed_parcels": listed,
        "included_area_m2": None if inc is None else str(inc),
        "included_area_missing": inc_missing,
        "area_consent_rate": None,
    }


def ownerships_outside_scope_count(db: Session, s: ScopeSql | None = None) -> int | None:
    """None when there is no official list yet (the check does not apply)."""
    s = s or scope_sql(db)
    if not s.official_list:
        return None
    return _count(db, Ownership, s.ownership_outside())


def household_units(db: Session, s: ScopeSql | None = None) -> tuple[int | None, int]:
    """(I) imported 전유 호 in scope and the number of buildings they cover. None when no 호 was
    imported (unknown, never 0). A 호 may be non-residential: this is NOT a household count."""
    s = s or scope_sql(db)
    n, b = db.execute(select(func.count(BuildingUnit.id), func.count(func.distinct(BuildingUnit.building_id)))
                      .where(s.unit())).one()
    return (int(n) if n else None), int(b or 0)


def household_metrics(db: Session, s: ScopeSql | None = None) -> dict:
    """(I) in-scope register 세대수/가구수 (None when any building lacks it — never a partial sum),
    how many say 0, and the imported 전유 호 with the buildings they cover. Not actual households."""
    s = s or scope_sql(db)
    hh, hh_missing, hh_zero, dw, dw_missing, n = db.execute(
        select(func.sum(Building.household_count),
               func.count().filter(Building.household_count.is_(None)),
               func.count().filter(Building.household_count == 0),
               func.sum(Building.dwelling_count),
               func.count().filter(Building.dwelling_count.is_(None)),
               func.count()).where(s.building())).one()
    units, unit_buildings = household_units(db, s)
    return {
        "households": int(hh) if n and not hh_missing and hh is not None else None,
        "households_unknown_buildings": int(hh_missing or 0),
        "households_zero_buildings": int(hh_zero or 0),
        "dwellings": int(dw) if n and not dw_missing and dw is not None else None,
        "dwellings_unknown_buildings": int(dw_missing or 0),
        "exclusive_units": units,
        "exclusive_units_buildings": unit_buildings,
    }


# ---- labels -------------------------------------------------------------------------
def building_label(name: str | None, register_id: str) -> str:
    return f"{name} ({register_id})" if name else register_id


def unit_suffix(dong: str | None, ho: str | None) -> str:
    return unit_label(dong, ho)


def asset_labels(db: Session, refs: set[tuple[str, uuid.UUID]]) -> dict[tuple[str, uuid.UUID], str]:
    """(asset_type, id) -> human label; missing (deleted) assets are absent."""
    by_type: dict[str, set[uuid.UUID]] = {}
    for t, i in refs:
        by_type.setdefault(t, set()).add(i)
    out: dict[tuple[str, uuid.UUID], str] = {}
    if ids := by_type.get("LAND"):
        for i, pnu, addr in db.execute(select(Parcel.id, Parcel.pnu, Parcel.address).where(Parcel.id.in_(ids))):
            out[("LAND", i)] = f"{pnu} · {addr}" if addr else pnu
    if ids := by_type.get("BUILDING"):
        for i, name, reg in db.execute(
            select(Building.id, Building.name, Building.register_id).where(Building.id.in_(ids))
        ):
            out[("BUILDING", i)] = building_label(name, reg)
    if ids := by_type.get("UNIT"):
        rows = db.execute(
            select(BuildingUnit.id, BuildingUnit.dong, BuildingUnit.ho, Building.name, Building.register_id)
            .join(Building, Building.id == BuildingUnit.building_id)
            .where(BuildingUnit.id.in_(ids))
        )
        for i, dong, ho, name, reg in rows:
            suffix = unit_suffix(dong, ho)
            out[("UNIT", i)] = f"{building_label(name, reg)} {suffix}".strip()
    return out


# ---- validation checks --------------------------------------------------------------
@dataclass(frozen=True)
class Check:
    key: str
    label_ko: str
    severity: str  # blocker | warning | info
    description_ko: str
    # (db) -> select statement of rows, or None when the check does not apply yet
    query: Callable[[Session], object | None]
    render: Callable[[Session, list], list[dict]]


def _has_boundary(db: Session) -> bool:
    return bool(db.scalar(select(exists().where(DistrictBoundary.id.is_not(None)))))


def _has_official_list(db: Session) -> bool:
    return has_official_list(db)


def _in_official_list():
    return exists().where(DistrictParcel.parcel_id == Parcel.id)


_PARCEL_COLS = (Parcel.id, Parcel.pnu, Parcel.address, Parcel.source)


def _parcel_rows(_db, rows) -> list[dict]:
    return [{"parcel_id": str(i), "pnu": pnu, "address": addr, "source": Source(src).value}
            for i, pnu, addr, src in rows]


_BUILDING_COLS = (
    Building.id, Building.register_id, Building.name, Building.housing_type,
    Building.housing_type_suggested, Building.housing_type_warnings,
)


def _building_rows(_db, rows) -> list[dict]:
    return [
        {"building_id": str(i), "register_id": reg, "name": name,
         "housing_type": HousingType(ht).value, "suggested_type": sug,
         "warnings": list(w) if isinstance(w, list) else []}
        for i, reg, name, ht, sug, w in rows
    ]


_OWNER_COLS = (Owner.id, Owner.display_name, Owner.kind)


def _owner_rows(_db, rows) -> list[dict]:
    return [{"owner_id": str(i), "display_name": n, "kind": getattr(k, "value", k)} for i, n, k in rows]


def _q_unverified(db):
    return _q_ownerships(unverified_ownerships_where(land_counts_building_lots(db), public_owners_excluded(db)),
                         scope_sql(db).ownership())


def _q_ownerships(*where):
    stmt = (
        select(Ownership.id, Ownership.owner_id, Owner.display_name, Ownership.asset_type,
               Ownership.asset_id, Ownership.share_num, Ownership.share_den)
        .join(Owner, Owner.id == Ownership.owner_id)
    )
    for w in where:
        stmt = stmt.where(w)
    return stmt.order_by(Ownership.created_at, Ownership.id)


def _q_outside(db):
    s = scope_sql(db)
    return _q_ownerships(s.ownership_outside()) if s.official_list else None


def _r_outside(db, rows) -> list[dict]:
    return [{**r, "reason": OUTSIDE_DISTRICT} for r in _r_unverified(db, rows)]


def _q_list_missing(_db):
    return select(literal(OFFICIAL_LIST_MISSING).label("code")).where(
        ~exists().where(DistrictParcel.id.is_not(None)))


def _r_list_missing(_db, rows) -> list[dict]:
    return [{"code": c, "message": "정비구역 편입 필지 목록이 아직 등록되지 않았습니다. "
             "목록이 없으면 저장된 모든 자료를 대상으로 잠정 집계만 합니다."} for (c,) in rows]


def _r_unverified(db, rows) -> list[dict]:
    labels = asset_labels(db, {(AssetType(t).value, a) for _, _, _, t, a, _, _ in rows})
    out = []
    for oid, owner_id, name, t, a, num, den in rows:
        t = AssetType(t).value
        out.append({
            "ownership_id": str(oid), "owner_id": str(owner_id), "owner_display_name": name,
            "asset_type": t, "asset_id": str(a), "asset_label": labels.get((t, a)),
            "share": f"{num}/{den}",
        })
    return out


def _q_units(db):
    return (
        select(BuildingUnit.id, BuildingUnit.building_id, BuildingUnit.dong, BuildingUnit.ho,
               Building.name, Building.register_id)
        .join(Building, Building.id == BuildingUnit.building_id)
        .where(units_without_ownership_where(), scope_sql(db).unit())
        .order_by(Building.register_id, BuildingUnit.dong, BuildingUnit.ho, BuildingUnit.id)
    )


def _r_units(_db, rows) -> list[dict]:
    return [{"unit_id": str(i), "building_id": str(b), "dong": d, "ho": h,
             "building_label": building_label(n, r)} for i, b, d, h, n, r in rows]


def _warnings_nonempty():
    w = Building.housing_type_warnings
    return case((func.jsonb_typeof(w) == "array", func.jsonb_array_length(w)), else_=0) > 0


def _q_same_name(_db):
    return (
        select(Owner.display_name, func.count(Owner.id),
               func.array_agg(cast(Owner.id, String)))
        .group_by(Owner.display_name)
        .having(func.count(Owner.id) > 1)
        .order_by(Owner.display_name)
    )


def _r_same_name(_db, rows) -> list[dict]:
    return [{"display_name": n, "owner_count": int(c), "owner_ids": sorted(ids)} for n, c, ids in rows]


def _q_batches(_db):
    return (
        select(ImportBatch.id, ImportBatch.kind, ImportBatch.filename, ImportBatch.created_at)
        .where(ImportBatch.status == BatchStatus.PREVIEW)
        .order_by(ImportBatch.created_at.desc(), ImportBatch.id)
    )


def _r_batches(_db, rows) -> list[dict]:
    return [{"batch_id": str(i), "kind": k, "filename": f, "created_at": c.isoformat() if c else None}
            for i, k, f, c in rows]


def _parcels(*where, order=Parcel.pnu):
    stmt = select(*_PARCEL_COLS)
    for w in where:
        stmt = stmt.where(w)
    return stmt.order_by(order, Parcel.id)


def _buildings(*where):
    stmt = select(*_BUILDING_COLS)
    for w in where:
        stmt = stmt.where(w)
    return stmt.order_by(Building.register_id, Building.id)


def _owners(*where):
    stmt = select(*_OWNER_COLS)
    for w in where:
        stmt = stmt.where(w)
    return stmt.order_by(Owner.display_name, Owner.id)


_owner_has_ownership = exists().where(Ownership.owner_id == Owner.id)
_not_fetched = (
    Parcel.source.not_in([Source.API, Source.MOCK])
    & (Parcel.jimok.is_(None) | Parcel.area_m2.is_(None))
)

def _q_mock(db):
    return _mock_rows(scope_sql(db)).subquery().select().order_by("kind", "label", "id")


def _r_mock(_db, rows) -> list[dict]:
    return [{"kind": k, "id": i, "label": label} for k, i, label in rows]


# ---- unconfirmed 편입 필지 목록 ----------------------------------------------------------------
def _q_unconfirmed_list(_db):
    n = (select(func.count(DistrictParcel.id))
         .where(DistrictParcel.district_id == District.id).scalar_subquery())
    return (
        select(District.id, District.name, District.parcel_list_source, n.label("parcel_count"))
        .where(unconfirmed_list_where())
        .order_by(District.created_at, District.id)
    )


def _r_unconfirmed_list(_db, rows) -> list[dict]:
    return [{"district_id": str(i), "district_name": name, "parcel_list_source": src,
             "parcel_count": int(n)} for i, name, src, n in rows]


# ---- joint (공유) units with partial agreement (0012) ------------------------------------------
def _names(db, rows_owner_ids) -> dict:
    ids = {uuid.UUID(o) for owners in rows_owner_ids for o in owners}
    return dict(db.execute(select(Owner.id, Owner.display_name).where(Owner.id.in_(ids))).all()) if ids else {}


def _q_joint_partial(_db):
    """Active, non-excluded multi-owner units (either population) where at least one member
    agreed but the DERIVED result is not AGREE (below the joint threshold, still open or no
    longer reachable) — from the read model the last recalculation stored."""
    n = func.jsonb_array_length(VoterUnitRow.owner_ids)
    return (
        select(VoterUnitRow.voter_id, VoterUnitRow.population, VoterUnitRow.owner_ids,
               n.label("owner_count"), VoterUnitRow.agree_count, VoterUnitRow.result)
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None),
               VoterUnitRow.excluded.is_(False), n > 1, VoterUnitRow.agree_count > 0,
               VoterUnitRow.result != "AGREE")
        .order_by(VoterUnitRow.population, VoterUnitRow.voter_id)
    )


def _r_joint_partial(db, rows) -> list[dict]:
    names = _names(db, [r[2] for r in rows])
    return [{
        "voter_id": vid, "population": pop,
        "owner_display_name": ", ".join(sorted(
            {names.get(uuid.UUID(o)) or "" for o in owners} - {""})) or None,
        "owner_count": int(count), "agree_count": agree, "result": result,
    } for vid, pop, owners, count, agree, result in rows]


# ---- legacy multi-owner consent records not migrated (0012) -----------------------------------
def _q_legacy_joint(_db):
    """Legacy (before 0012) voter-unit records with an entered consent that migration 0012 did
    NOT copy to owner consents (공유 units: who agreed is unknown) and that are not superseded
    already: re-enter the consent per owner."""
    return (
        select(VoterUnitRow.voter_id, VoterUnitRow.owner_ids, ConsentRecord.intent,
               ConsentRecord.joint_agree_count, ConsentRecord.joint_total_count)
        .join(ConsentRecord, ConsentRecord.voter_id == VoterUnitRow.voter_id)
        .where(VoterUnitRow.population.is_(None), ConsentRecord.migrated_to_owners.is_(False),
               func.jsonb_array_length(VoterUnitRow.owner_ids) > 1,
               (ConsentRecord.intent != "UNKNOWN") | ConsentRecord.joint_agree_count.is_not(None))
        .order_by(VoterUnitRow.voter_id)
    )


def _r_legacy_joint(db, rows) -> list[dict]:
    names = _names(db, [r[1] for r in rows])
    return [{
        "voter_id": vid,
        "owner_display_name": ", ".join(sorted(
            {names.get(uuid.UUID(o)) or "" for o in owners} - {""})) or None,
        "owner_count": len(owners), "intent": intent,
        "joint_agree_count": agree, "joint_total_count": total,
    } for vid, owners, intent, agree, total in rows]


# ---- (D') 공유지연명 reference (counts only): warnings, never blockers, never a rate input ---------
PUBLIC_OWNERSHIP_CLASSES = ("STATE", "LOCAL_GOV")  # 국유지 / 시·도·군유지(공유지)


def _q_co_owner_mismatch(db):
    """Active, non-excluded 토지 (LAND population) units holding a parcel whose 공유지연명 공유인
    count differs from the number of owners recorded for that PARCEL (the unit's own owner count
    is also reported; it can differ through transitive merging or the co-owner switch)."""
    n = func.jsonb_array_length(VoterUnitRow.owner_ids)
    c = Parcel.parcel_co_owner_count
    land_key = func.concat("LAND:", cast(Parcel.id, String))
    holders = (select(func.count(func.distinct(Ownership.owner_id)))
               .where(Ownership.asset_type == AssetType.LAND, Ownership.asset_id == Parcel.id)
               .scalar_subquery())
    return (
        select(VoterUnitRow.voter_id, Parcel.id, Parcel.pnu, Parcel.address, n.label("owner_count"),
               holders.label("parcel_owner_count"), c)
        .join(Parcel, VoterUnitRow.asset_ids.has_key(land_key))
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population == "LAND",
               VoterUnitRow.excluded.is_(False), c.is_not(None),
               (holders > 1) | (c > 1), holders != c, scope_sql(db).parcel())
        .order_by(VoterUnitRow.voter_id, Parcel.pnu)
    )


def _r_co_owner_mismatch(_db, rows) -> list[dict]:
    return [{"voter_id": vid, "parcel_id": str(pid), "pnu": pnu, "address": addr,
             "owner_count": int(n), "parcel_owner_count": int(h or 0), "co_owner_count": c}
            for vid, pid, pnu, addr, n, h, c in rows]


def _q_public_private(db):
    private_land_owner = (
        select(Ownership.id).join(Owner, Owner.id == Ownership.owner_id)
        .where(Ownership.asset_type == AssetType.LAND, Ownership.asset_id == Parcel.id,
               Owner.kind == "PRIVATE").exists())
    return (select(*_PARCEL_COLS, Parcel.parcel_ownership_class)
            .where(Parcel.parcel_ownership_class.in_(PUBLIC_OWNERSHIP_CLASSES), private_land_owner,
                   scope_sql(db).parcel())
            .order_by(Parcel.pnu, Parcel.id))


def _r_public_private(db, rows) -> list[dict]:
    return [{**r, "ownership_class": cls}
            for r, cls in zip(_parcel_rows(db, [x[:4] for x in rows]), [x[4] for x in rows])]


# ---- (P) duplicate owner names (normalised: spaces removed, case folded) -------------------------
def _norm_name():
    return func.lower(func.regexp_replace(Owner.display_name, r"\s+", "", "g"))


def _q_duplicate_names(_db):
    n = _norm_name()
    return (select(n.label("k"), func.min(Owner.display_name), func.count(Owner.id), func.array_agg(cast(Owner.id, String)))
            .group_by(n).having(func.count(Owner.id) > 1).order_by(n))


def _mask(name: str) -> str:
    c = list("".join(name.split()))
    if len(c) <= 1:
        return "".join(c)
    if len(c) == 2:
        return c[0] + "*"
    return c[0] + "*" * (len(c) - 2) + c[-1]


def _r_duplicate_names(_db, rows) -> list[dict]:
    return [{"display_name": _mask(name), "owner_count": int(cnt), "owner_ids": sorted(ids)}
            for _k, name, cnt, ids in rows]


CHECKS: dict[str, Check] = {c.key: c for c in (
    Check("official_list_missing", "편입 필지 목록 없음", "blocker",
          "정비구역 편입 필지 목록(공식 목록)이 없습니다. 목록이 없으면 저장된 모든 자료로 "
          "잠정 집계만 하며 공식 동의율은 산정하지 않습니다.",
          _q_list_missing, _r_list_missing),
    Check("official_list_unconfirmed", "구청 확인 전 편입 필지 목록", "blocker",
          "편입 필지 목록이 있지만 구청 확인이 기록되지 않았습니다. 확인 전에는 공식 동의율을 "
          "산정하지 않고 잠정으로만 보입니다. 구청 확인 후 슈퍼관리자가 '구청 확인 표시'를 하세요.",
          _q_unconfirmed_list, _r_unconfirmed_list),
    Check("mock_data_present", "시험(MOCK) 데이터 포함", "blocker",
          "산정 대상에 시험용(MOCK) 데이터가 섞여 있습니다. 시험 데이터가 있으면 공식 동의율을 "
          "산정하지 않습니다. 실제 자료로 바꾸거나 지우세요.",
          _q_mock, _r_mock),
    Check("unverified_ownerships", "소유권 미확인(검증 안 됨)", "blocker",
          "검증되지 않은 소유 정보입니다. 등기·대장으로 확인한 뒤 '검증됨'으로 바꾸세요.",
          _q_unverified, _r_unverified),
    Check("parcels_without_ownership", "소유자 없는 토지", "blocker",
          "토지 소유 정보가 하나도 없는 필지입니다.",
          lambda db: _parcels(orphan_parcels_where(land_counts_building_lots(db)),
                              scope_sql(db).parcel()), _parcel_rows),
    Check("buildings_without_ownership", "소유자 없는 건축물(전유부 없음)", "blocker",
          "전유부가 없는 건축물인데 건물 소유 정보가 없습니다. 전유부가 있는 건축물은 전유부 기준으로 봅니다.",
          lambda db: _buildings(buildings_without_ownership_where(), scope_sql(db).building()),
          _building_rows),
    Check("units_without_ownership", "소유자 없는 전유부", "blocker",
          "전유부(세대) 소유 정보가 없습니다.",
          _q_units, _r_units),
    Check("joint_partial", "공유 동의 대상 — 기준 미달(동의율 미반영)", "warning",
          "공유자 일부가 동의했지만 공유자 동의 기준(정책의 공유자 비율)에 아직 못 미치거나 더는 "
          "도달할 수 없는 공유 동의 대상(건물·토지)입니다. 동의율에는 '동의'로 들어가지 않습니다. "
          "동의 대상자 관리 화면에서 공유자 각자의 동의를 확인·입력하세요.",
          _q_joint_partial, _r_joint_partial),
    Check("legacy_joint_consents", "이전 방식 공유 동의 기록 — 소유자별 재입력 필요", "warning",
          "소유자별 동의 입력(0012) 전에 공유 동의 대상 단위로 입력된 동의입니다. 누가 동의했는지 "
          "알 수 없어 자동으로 옮기지 않았습니다(동의율 미반영). 공유자 각자의 동의를 다시 입력하세요. "
          "기록은 지우지 않고 그대로 보관합니다.",
          _q_legacy_joint, _r_legacy_joint),
    Check("co_owner_count_mismatch", "공유자 수 불일치(공유지연명 참고)", "warning",
          "토지 공유지연명정보(V-World, 참고용)의 공유인 수가 토지 동의 대상의 소유자 수(또는 그 "
          "필지의 소유자 수)와 다릅니다. 참고 경고일 뿐 동의율에는 영향이 없습니다. 등기부로 소유자를 확인하세요.",
          _q_co_owner_mismatch, _r_co_owner_mismatch),
    Check("public_land_private_owner", "국·공유지인데 개인 소유자", "warning",
          "공유지연명정보(참고)의 소유구분이 국유지·공유지인데 토지 소유자가 '개인'으로 지정되어 "
          "있습니다. 소유자 종류를 '공공'으로 지정해야 하는지 확인하세요(자동으로 바꾸지 않음).",
          _q_public_private, _r_public_private),
    Check("unclassified_buildings", "주택 유형 미분류", "warning",
          "주택 유형이 확정되지 않은 건축물입니다.",
          lambda db: _buildings(Building.housing_type == HousingType.UNCLASSIFIED,
                                scope_sql(db).building()), _building_rows),
    Check("suggestion_differs_from_confirmed", "제안 유형과 확정 유형 불일치", "warning",
          "자동 제안된 유형과 확정된 유형이 다릅니다. 확정 근거를 다시 확인하세요.",
          lambda db: _buildings(
              scope_sql(db).building(),
              Building.housing_type != HousingType.UNCLASSIFIED,
              Building.housing_type_suggested.is_not(None),
              Building.housing_type_suggested != cast(Building.housing_type, String),
          ), _building_rows),
    Check("housing_type_warnings", "주택 유형 경고", "warning",
          "유형 판정 중 경고가 기록된 건축물입니다.",
          lambda db: _buildings(_warnings_nonempty(), scope_sql(db).building()), _building_rows),
    Check("owners_whereabouts_unknown", "소재불명 소유자", "warning",
          "소재불명으로 표시된 소유자입니다. 산정에서 제외되므로 근거를 확인하세요.",
          lambda db: _owners(Owner.whereabouts_unknown.is_(True), scope_sql(db).owner()),
          _owner_rows),
    Check("provisional_owners", "임시 소유자 — 명부 확보 후 확정", "warning",
          "세대 동의 입력에서 만든 임시 소유자('… 소유자(미확인)')입니다. 소유 정보가 검증되지 않아 동의율은 "
          "잠정입니다. 소유자 명부를 확보하면 이름을 확정하거나 실제 소유자로 바꾸세요.",
          lambda db: _owners(Owner.is_provisional.is_(True)), _owner_rows),
    Check("duplicate_owner_names", "이름이 같은 소유자(중복 의심)", "warning",
          "공백·대소문자를 무시하면 이름이 같은 소유자들입니다. 한 사람이 여러 자산을 가지면 소유자는 한 명이어야 "
          "합니다(다물권자 1인). 같은 사람이면 한 소유자로 정리하세요(소유 정보를 한쪽으로 옮김). 자동으로 합치지 않습니다.",
          _q_duplicate_names, _r_duplicate_names),
    Check("owners_without_ownerships", "소유 정보 없는 소유자", "info",
          "소유 정보가 없어 동의 대상에 포함되지 않는 소유자입니다.",
          lambda _db: _owners(~_owner_has_ownership), _owner_rows),
    Check("same_name_owners", "이름이 같은 소유자", "info",
          "이름이 같지만 서로 다른 소유자로 등록되어 있습니다. 자동으로 합치지 않습니다. 같은 사람인지 확인만 하세요.",
          _q_same_name, _r_same_name),
    Check("parcels_without_geometry", "도형 없는 필지", "warning",
          "정비구역 경계가 있지만 필지 도형이 없습니다. 지도에 표시되지 않습니다.",
          lambda db: _parcels(Parcel.geom.is_(None), scope_sql(db).parcel())
          if _has_boundary(db) else None, _parcel_rows),
    Check("parcels_outside_official_list", "편입 목록 밖 필지", "warning",
          "공식 편입 필지 목록에 없는 필지입니다.",
          lambda db: _parcels(~_in_official_list()) if _has_official_list(db) else None, _parcel_rows),
    Check("ownerships_outside_scope", "편입 목록 밖 소유 정보", "warning",
          "편입 필지 목록 밖의 토지·건축물·전유부에 대한 소유 정보입니다. 동의 대상 산정에서 "
          "제외됩니다(OUTSIDE_DISTRICT).",
          _q_outside, _r_outside),
    Check("official_parcels_not_fetched", "공공데이터 미조회 편입 필지(추정)", "warning",
          "(추정) 편입 필지 목록에 있으나 공공데이터(토지대장)로 조회된 지목·면적이 없는 것으로 보입니다. "
          "직접 입력·가져오기 자료는 출처만으로 판단하므로 실제로는 조회된 필지일 수 있습니다.",
          lambda db: _parcels(_in_official_list(), _not_fetched) if _has_official_list(db) else None,
          _parcel_rows),
    Check("import_batches_preview_pending", "승인 대기 중인 가져오기", "info",
          "미리보기만 하고 승인 또는 폐기하지 않은 가져오기입니다.",
          _q_batches, _r_batches),
)}


def _total(db: Session, stmt) -> int:
    return int(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)


def summary(db: Session) -> list[dict]:
    out = []
    for c in CHECKS.values():
        stmt = c.query(db)
        out.append({
            "check": c.key, "label_ko": c.label_ko, "severity": c.severity,
            "description_ko": c.description_ko,
            "available": stmt is not None,
            "count": None if stmt is None else _total(db, stmt),
        })
    return out


def list_rows(db: Session, key: str, page: int, page_size: int) -> dict:
    c = CHECKS[key]
    stmt = c.query(db)
    if stmt is None:
        return {"check": key, "available": False, "items": [], "total": None}
    total = _total(db, stmt)
    rows = db.execute(stmt.limit(page_size).offset((page - 1) * page_size)).all()
    return {"check": key, "available": True, "items": c.render(db, rows), "total": total}
