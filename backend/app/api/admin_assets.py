import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from sqlalchemy import String, cast, delete, exists, func, literal, or_, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api._listing import escape_like, paginate, parse_lot, place_clause, search_clause
from app.audit import write_audit
from app.db import get_session
from app.domain.housing import apply_suggestion, suggest_for_building
from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    Owner,
    Ownership,
    Parcel,
    Source,
    User,
    VoterUnitRow,
)
from app.schemas.admin import (
    BuildingCreate,
    BuildingOut,
    BuildingUpdate,
    Page,
    ParcelCreate,
    ParcelOut,
    ParcelUpdate,
    UnitCreate,
    ProvisionalBulk,
    ProvisionalReplace,
    UnitAcrossPage,
    UnitListOut,
    UnitOut,
    UnitUpdate,
)
from app.security.rbac import Role, require_role
from app.services import hooks
from app.services.land_share import add_land_shares
from app.services.unit_labels import unit_label

router = APIRouter(prefix="/api/admin/assets", tags=["admin-assets"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
WRITE = require_role(Role.ADMIN, Role.DATA_ENTRY, Role.SUPER_ADMIN)
# (G) the roles that may enter a consent INTENT (PUT /api/admin/consents: _DATA_ROLES; the
# CONSENT_REVIEWER only verifies documents) — the same set as WRITE
CONSENT_EDIT = WRITE
ADMIN_ONLY = require_role(Role.ADMIN, Role.SUPER_ADMIN)

PARCEL_SORT = {
    "pnu": Parcel.pnu,
    "address": Parcel.address,
    "jimok": Parcel.jimok,
    "area_m2": Parcel.area_m2,
    "created_at": Parcel.created_at,
}
BUILDING_SORT = {
    "register_id": Building.register_id,
    "name": Building.name,
    "floors": Building.floors,
    "household_count": Building.household_count,
    "created_at": Building.created_at,
}
UNIT_SORT = {
    "dong": BuildingUnit.dong,
    "ho": BuildingUnit.ho,
    "created_at": BuildingUnit.created_at,
}


def _conflict(db: Session, msg: str):
    db.rollback()
    raise HTTPException(status_code=409, detail=msg)


# ---- parcels ----------------------------------------------------------------
@router.get("/parcels", response_model=Page[ParcelOut])
def list_parcels(
    q: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    stmt = select(Parcel)
    # 지번 forms match exactly on the PNU digits; otherwise the PNU / address text
    cond = None
    if q:
        cond = or_(Parcel.pnu.ilike(f"%{escape_like(q)}%", escape="\\"), place_clause(q, Parcel.pnu, Parcel.address)) \
            if parse_lot(q) is None else or_(Parcel.pnu == q.strip(), place_clause(q, Parcel.pnu, Parcel.address))
    if cond is not None:
        stmt = stmt.where(cond)
    rows, total = paginate(
        db, stmt, id_col=Parcel.id, sortable=PARCEL_SORT, sort=sort,
        default_sort=Parcel.created_at.desc(), page=page, page_size=page_size,
    )
    return {"items": rows, "total": total}


@router.post("/parcels", response_model=ParcelOut, status_code=201)
def create_parcel(
    body: ParcelCreate, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    if db.scalar(select(Parcel.id).where(Parcel.pnu == body.pnu)):
        raise HTTPException(status_code=409, detail="pnu already exists")
    parcel = Parcel(**body.model_dump(), source=Source.MANUAL)
    db.add(parcel)
    try:
        db.flush()
    except IntegrityError:
        _conflict(db, "pnu already exists")
    write_audit(db, actor.id, "parcel.create", f"parcel:{parcel.id}", {"pnu": parcel.pnu})
    hooks.after_data_change(db)
    db.commit()
    return parcel


def _get_parcel(db: Session, parcel_id: uuid.UUID) -> Parcel:
    parcel = db.get(Parcel, parcel_id)
    if parcel is None:
        raise HTTPException(status_code=404, detail="parcel not found")
    return parcel


@router.get("/parcels/{parcel_id}", response_model=ParcelOut)
def get_parcel(
    parcel_id: uuid.UUID, _: User = Depends(READ), db: Session = Depends(get_session)
):
    return _get_parcel(db, parcel_id)


@router.put("/parcels/{parcel_id}", response_model=ParcelOut)
def update_parcel(
    parcel_id: uuid.UUID,
    body: ParcelUpdate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    parcel = _get_parcel(db, parcel_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(parcel, k, v)
    db.flush()
    write_audit(
        db, actor.id, "parcel.update", f"parcel:{parcel.id}", {"fields": sorted(changes)}
    )
    hooks.after_data_change(db)
    db.commit()
    return parcel


# ---- buildings --------------------------------------------------------------
def _parcel_ids(db: Session, building_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[uuid.UUID]]:
    out: dict[uuid.UUID, list[uuid.UUID]] = {b: [] for b in building_ids}
    if building_ids:
        rows = db.execute(
            select(BuildingParcel.building_id, BuildingParcel.parcel_id)
            .where(BuildingParcel.building_id.in_(building_ids))
            .order_by(BuildingParcel.created_at, BuildingParcel.id)
        )
        for bid, pid in rows:
            out[bid].append(pid)
    return out


def _addresses(db: Session, parcel_ids) -> dict[uuid.UUID, str]:
    ids = list({p for p in parcel_ids})
    if not ids:
        return {}
    return {i: a for i, a in db.execute(
        select(Parcel.id, Parcel.address).where(Parcel.id.in_(ids), Parcel.address.is_not(None)))}


def _first_address(parcel_ids: list[uuid.UUID], addresses: dict[uuid.UUID, str]) -> str | None:
    return next((addresses[p] for p in parcel_ids if p in addresses), None)


def _building_out(b: Building, parcel_ids: list[uuid.UUID], address: str | None = None) -> BuildingOut:
    return BuildingOut(
        name_source=b.name_source, parcel_address=address,
        id=b.id, register_id=b.register_id, mgmt_bld_no=b.mgmt_bld_no, name=b.name,
        main_use_name=b.main_use_name, etc_use_text=b.etc_use_text, floors=b.floors,
        total_floor_area_m2=b.total_floor_area_m2, household_count=b.household_count,
        dwelling_count=b.dwelling_count, name_hint_villa=b.name_hint_villa,
        housing_type=b.housing_type.value, parcel_ids=parcel_ids, source=b.source.value,
        created_at=b.created_at, updated_at=b.updated_at,
    )


def _check_parcels_exist(db: Session, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    uniq = list(dict.fromkeys(ids))
    if uniq:
        found = set(db.scalars(select(Parcel.id).where(Parcel.id.in_(uniq))))
        if found != set(uniq):
            raise HTTPException(status_code=422, detail="unknown parcel_ids")
    return uniq


@router.get("/buildings", response_model=Page[BuildingOut])
def list_buildings(
    q: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    stmt = select(Building)
    cond = _building_search(q)
    if cond is not None:
        stmt = stmt.where(cond)
    rows, total = paginate(
        db, stmt, id_col=Building.id, sortable=BUILDING_SORT, sort=sort,
        default_sort=Building.created_at.desc(), page=page, page_size=page_size,
    )
    pids = _parcel_ids(db, [b.id for b in rows])
    addrs = _addresses(db, [p for ps in pids.values() for p in ps])
    return {"items": [_building_out(b, pids[b.id], _first_address(pids[b.id], addrs)) for b in rows],
            "total": total}


@router.post("/buildings", response_model=BuildingOut, status_code=201)
def create_building(
    body: BuildingCreate, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    if db.scalar(select(Building.id).where(Building.register_id == body.register_id)):
        raise HTTPException(status_code=409, detail="register_id already exists")
    parcel_ids = _check_parcels_exist(db, body.parcel_ids)
    building = Building(**body.model_dump(exclude={"parcel_ids"}), source=Source.MANUAL)
    building.name_source = "MANUAL" if building.name else None
    apply_suggestion(building, *suggest_for_building(building))
    db.add(building)
    try:
        db.flush()
    except IntegrityError:
        _conflict(db, "register_id already exists")
    db.add_all([BuildingParcel(building_id=building.id, parcel_id=p) for p in parcel_ids])
    db.flush()
    write_audit(
        db, actor.id, "building.create", f"building:{building.id}",
        {"register_id": building.register_id, "parcel_count": len(parcel_ids)},
    )
    hooks.after_data_change(db)
    db.commit()
    return _building_out(building, parcel_ids, _first_address(parcel_ids, _addresses(db, parcel_ids)))


def _get_building(db: Session, building_id: uuid.UUID) -> Building:
    b = db.get(Building, building_id)
    if b is None:
        raise HTTPException(status_code=404, detail="building not found")
    return b


@router.get("/buildings/{building_id}", response_model=BuildingOut)
def get_building(
    building_id: uuid.UUID, _: User = Depends(READ), db: Session = Depends(get_session)
):
    b = _get_building(db, building_id)
    pids = _parcel_ids(db, [b.id])[b.id]
    return _building_out(b, pids, _first_address(pids, _addresses(db, pids)))


@router.put("/buildings/{building_id}", response_model=BuildingOut)
def update_building(
    building_id: uuid.UUID,
    body: BuildingUpdate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    b = _get_building(db, building_id)
    changes = body.model_dump(exclude_unset=True)
    new_parcels = changes.pop("parcel_ids", None)
    if new_parcels is not None:
        new_parcels = _check_parcels_exist(db, new_parcels)
        db.execute(delete(BuildingParcel).where(BuildingParcel.building_id == b.id))
        db.add_all([BuildingParcel(building_id=b.id, parcel_id=p) for p in new_parcels])
    for k, v in changes.items():
        setattr(b, k, v)
    if "name" in changes:  # typed by an admin: no sync may overwrite it
        b.name_source = "MANUAL" if (b.name or "").strip() else None
    apply_suggestion(b, *suggest_for_building(b))
    db.flush()
    fields = sorted(changes) + (["parcel_ids"] if new_parcels is not None else [])
    write_audit(db, actor.id, "building.update", f"building:{b.id}", {"fields": fields})
    hooks.after_data_change(db)
    db.commit()
    pids = _parcel_ids(db, [b.id])[b.id]
    return _building_out(b, pids, _first_address(pids, _addresses(db, pids)))


# ---- units ------------------------------------------------------------------
def _unit_owner_consent(db: Session, units: list[BuildingUnit]) -> list[dict]:
    """Each 호 with its owners (names, never contact) and ``consent``: the BUILDING-population
    unit holding it (same row shape as /api/admin/consents: members with their own consent,
    the derived result and threshold)."""
    from app.api.admin_consents import unit_rows
    from app.services.consent_service import asset_key

    ids = [u.id for u in units]
    owners: dict[uuid.UUID, list[dict]] = {i: [] for i in ids}
    if ids:
        for uid, oid, name, prov, kind in db.execute(
            select(Ownership.asset_id, Owner.id, Owner.display_name, Owner.is_provisional, Owner.kind)
            .join(Owner, Owner.id == Ownership.owner_id)
            .where(Ownership.asset_type == AssetType.UNIT, Ownership.asset_id.in_(ids))
            .order_by(Owner.display_name, Owner.id)
        ):
            owners[uid].append({"owner_id": oid, "display_name": name, "is_provisional": prov,
                                "kind": getattr(kind, "value", kind)})
    keys = {asset_key(AssetType.UNIT, i): i for i in ids}
    rows = list(db.scalars(
        select(VoterUnitRow)
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population == "BUILDING",
               VoterUnitRow.asset_ids.has_any(array(list(keys))))
        .order_by(VoterUnitRow.voter_id)
    )) if keys else []
    consent: dict[uuid.UUID, dict] = {}
    for unit_row, row in zip(rows, unit_rows(db, rows), strict=True):
        for k in unit_row.asset_ids:
            if k in keys:
                consent[keys[k]] = row
    out = []
    for u in units:
        base = UnitOut.model_validate(u).model_dump()
        c = consent.get(u.id) if owners[u.id] else None
        out.append({**base, "owners": owners[u.id], "consent": jsonable_encoder(c) if c else None})
    return out


@router.get("/buildings/{building_id}/units", response_model=Page[UnitListOut])
def list_units(
    building_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    _get_building(db, building_id)
    stmt = select(BuildingUnit).where(BuildingUnit.building_id == building_id)
    cond = search_clause(q, [BuildingUnit.dong, BuildingUnit.ho])
    if cond is not None:
        stmt = stmt.where(cond)
    rows, total = paginate(
        db, stmt, id_col=BuildingUnit.id, sortable=UNIT_SORT, sort=sort,
        default_sort=BuildingUnit.created_at.asc(), page=page, page_size=page_size,
    )
    return {"items": _unit_owner_consent(db, list(rows)), "total": total}


def _building_search(q: str | None):
    """건축물명 / 대장 번호 text, OR a linked parcel matching q as a 지번 (exact PNU digits) or by
    address text. EXISTS, so a building on several matching lots is listed once."""
    if not q:
        return None
    on_lot = exists().where(BuildingParcel.building_id == Building.id, BuildingParcel.parcel_id == Parcel.id,
                            place_clause(q, Parcel.pnu, Parcel.address))
    if parse_lot(q) is not None:
        # a 지번: exact lot digits only — a substring of a name / register id ('B-2140', '…213-20')
        # would bring back exactly the neighbouring lots the user excluded
        return or_(Building.register_id == q.strip(), on_lot)
    return or_(search_clause(q, [Building.register_id, Building.name]), on_lot)


# ---- (F) every 호 across buildings ---------------------------------------------
UNITS_ALL_SORT = {
    "building": (Building.register_id,),
    "dong": (BuildingUnit.dong,),
    "ho": (BuildingUnit.ho,),
    "created_at": (BuildingUnit.created_at,),
}
_INTENTS = ("AGREE", "DISAGREE", "PENDING", "UNKNOWN")


def _unit_has_owner():
    return exists().where(Ownership.asset_type == AssetType.UNIT, Ownership.asset_id == BuildingUnit.id)


def _unit_intent(intent: str):
    """The 호's BUILDING unit has this DERIVED result (stored by the last recalculation)."""
    key = func.concat(literal("UNIT:"), cast(BuildingUnit.id, String))
    return exists().where(VoterUnitRow.active.is_(True), VoterUnitRow.population == "BUILDING",
                          VoterUnitRow.asset_ids.has_key(key), VoterUnitRow.result == intent)


def _unit_any_consent():
    key = func.concat(literal("UNIT:"), cast(BuildingUnit.id, String))
    return exists().where(VoterUnitRow.active.is_(True), VoterUnitRow.population == "BUILDING",
                          VoterUnitRow.asset_ids.has_key(key))


@router.get("/units", response_model=UnitAcrossPage)
def list_all_units(
    building_id: uuid.UUID | None = None,
    owner: str | None = Query(default=None, pattern="^(all|none|assigned)$"),
    intent: str | None = Query(default=None, pattern="^(AGREE|DISAGREE|PENDING|UNKNOWN|NONE)$"),
    q: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    """Every 호 across buildings with its owners (names, never contact) and consent row — the same
    row shape as ``/buildings/{id}/units`` — plus its building's name / register id / lot address.
    Filters: building, owner state (none / assigned), consent intent (NONE = no consent target yet).
    ``summary`` counts the building filter's units: all, without an owner, with 동의."""
    base = select(BuildingUnit).join(Building, Building.id == BuildingUnit.building_id)
    if building_id is not None:
        base = base.where(BuildingUnit.building_id == building_id)
    summary = {
        "units": db.scalar(select(func.count()).select_from(base.subquery())) or 0,
        "owner_missing": db.scalar(select(func.count()).select_from(
            base.where(~_unit_has_owner()).subquery())) or 0,
        "agree": db.scalar(select(func.count()).select_from(
            base.where(_unit_intent("AGREE")).subquery())) or 0,
    }
    stmt = base
    if owner == "none":
        stmt = stmt.where(~_unit_has_owner())
    elif owner == "assigned":
        stmt = stmt.where(_unit_has_owner())
    if intent == "NONE":
        stmt = stmt.where(~_unit_any_consent())
    elif intent is not None:
        stmt = stmt.where(_unit_intent(intent))
    cond = search_clause(q, [BuildingUnit.dong, BuildingUnit.ho])
    if q:  # 지번, 건물명/대장 번호 OR 동·호
        cond = or_(cond, _building_search(q))
    if cond is not None:
        stmt = stmt.where(cond)
    if sort:
        cols = UNITS_ALL_SORT.get(sort.lstrip("-"))
        if cols is None:
            raise HTTPException(status_code=422, detail="invalid sort")
        order = [c.desc() if sort.startswith("-") else c.asc() for c in cols]
    else:
        order = [Building.register_id.asc(), BuildingUnit.dong.asc(), BuildingUnit.ho.asc()]
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = list(db.scalars(stmt.order_by(*order, BuildingUnit.id)
                           .limit(page_size).offset((page - 1) * page_size)))
    bids = list({u.building_id for u in rows})
    buildings = {b.id: b for b in db.scalars(select(Building).where(Building.id.in_(bids)))} if bids else {}
    pids = _parcel_ids(db, bids)
    addrs = _addresses(db, [p for ps in pids.values() for p in ps])
    items = []
    for row in _unit_owner_consent(db, rows):
        b = buildings[row["building_id"]]
        items.append({**row, "building_name": b.name, "building_register_id": b.register_id,
                      "building_parcel_address": _first_address(pids[b.id], addrs)})
    return {"items": items, "total": total, "summary": summary}


@router.post("/buildings/{building_id}/units", response_model=UnitOut, status_code=201)
def create_unit(
    building_id: uuid.UUID,
    body: UnitCreate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    _get_building(db, building_id)
    unit = BuildingUnit(building_id=building_id, **body.model_dump(), source=Source.MANUAL)
    db.add(unit)
    db.flush()
    write_audit(db, actor.id, "unit.create", f"unit:{unit.id}", {"building_id": str(building_id)})
    hooks.after_data_change(db)
    db.commit()
    return unit


@router.get("/units/{unit_id}", response_model=UnitOut)
def get_unit(unit_id: uuid.UUID, _: User = Depends(READ), db: Session = Depends(get_session)):
    """Resolve one unit by id alone (ownerships reference units without their building)."""
    unit = db.get(BuildingUnit, unit_id)
    if unit is None:
        raise HTTPException(status_code=404, detail="unit not found")
    return unit


@router.put("/buildings/{building_id}/units/{unit_id}", response_model=UnitOut)
def update_unit(
    building_id: uuid.UUID,
    unit_id: uuid.UUID,
    body: UnitUpdate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    unit = db.get(BuildingUnit, unit_id)
    if unit is None or unit.building_id != building_id:
        raise HTTPException(status_code=404, detail="unit not found")
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(unit, k, v)
    db.flush()
    write_audit(db, actor.id, "unit.update", f"unit:{unit.id}", {"fields": sorted(changes)})
    hooks.after_data_change(db)
    db.commit()
    return unit


# ---- (G) provisional owners (임시 소유자) from 세대 동의 입력 ---------------------------------------
# Ruling (user): the 동의 select on 세대 및 전유부 관리 must work without an owner. Counting stays
# owner-based, so ONE explicit user action per 호 creates a stand-in owner "<건물/지번> <동·호>
# 소유자(미확인)" (PRIVATE, no contact) with an UNVERIFIED UNIT ownership: a result with one is never
# OFFICIAL. Never automatic; the bulk form is an explicit ADMIN list of 호.
PROVISIONAL_ORIGIN = "provisional (created from 세대 동의 입력)"
PROVISIONAL_SUFFIX = " 소유자(미확인)"


def _short_lot(address: str | None) -> str | None:
    """"서울특별시 종로구 신영동 214-40" -> "신영동 214-40" (동 + 지번)."""
    parts = (address or "").split()
    return " ".join(parts[-2:]) if len(parts) >= 2 else (address or None)


def _provisional_name(db: Session, unit: BuildingUnit) -> str:
    b = db.get(Building, unit.building_id)
    place = (b.name or "").strip() if b else ""
    if not place and b is not None:
        pids = _parcel_ids(db, [b.id])[b.id]
        place = _short_lot(_first_address(pids, _addresses(db, pids))) or b.register_id
    where = unit_label(unit.dong, unit.ho)  # never '호호' / '동동' (register values carry the suffix)
    tail = (f" {where}" if where else "") + PROVISIONAL_SUFFIX
    return (place[: 200 - len(tail)] + tail).strip()


def _unit_has_owner_now(db: Session, unit_id: uuid.UUID) -> bool:
    return db.scalar(select(exists().where(Ownership.asset_type == AssetType.UNIT,
                                           Ownership.asset_id == unit_id))) or False


def _create_provisional(db: Session, actor: User, unit: BuildingUnit) -> Owner:
    from app.api.admin_people import _history, _snapshot

    owner = Owner(display_name=_provisional_name(db, unit), is_provisional=True, source=Source.MANUAL)
    db.add(owner)
    db.flush()
    own = Ownership(owner_id=owner.id, asset_type=AssetType.UNIT, asset_id=unit.id,
                    share_num=1, share_den=1, verified=False, source=Source.MANUAL)
    db.add(own)
    db.flush()
    _history(db, actor, own.id, None, _snapshot(own))
    # (0012) the 호 owner is also a 대지권 holder of the building's lot(s): unverified LAND share
    lots = add_land_shares(db, actor.id, owner.id, unit.building_id)
    write_audit(db, actor.id, "owner.create_provisional", f"owner:{owner.id}",
                {"unit_id": str(unit.id), "owner_id": str(owner.id), "lots_added": len(lots),
                 "origin": PROVISIONAL_ORIGIN})
    return owner


def _unit_consent(db: Session, unit: BuildingUnit):
    (row,) = _unit_owner_consent(db, [unit])
    return row["consent"]


@router.post("/units/{unit_id}/provisional-owner", status_code=201)
def create_provisional_owner(
    unit_id: uuid.UUID, actor: User = Depends(CONSENT_EDIT), db: Session = Depends(get_session),
):
    """One 호 without any owner -> a provisional owner + unverified UNIT ownership, recalculated,
    and the consent row of the new voter unit so the 동의 is saved in the same user action.
    409 when the 호 already has an owner (no second stand-in)."""
    unit = db.get(BuildingUnit, unit_id)
    if unit is None:
        raise HTTPException(status_code=404, detail="unit not found")
    if _unit_has_owner_now(db, unit.id):
        raise HTTPException(status_code=409, detail="unit_has_owner")
    owner = _create_provisional(db, actor, unit)
    hooks.after_data_change(db)
    db.commit()
    return {"owner_id": str(owner.id), "display_name": owner.display_name,
            "consent": _unit_consent(db, unit)}


@router.post("/units/provisional-owners")
def create_provisional_owners(
    body: ProvisionalBulk, actor: User = Depends(ADMIN_ONLY), db: Session = Depends(get_session),
):
    """Explicit bulk form (ADMIN/SUPER_ADMIN, the UI confirms the count first): a provisional owner
    for each listed 호 that has no owner yet; 호 with an owner are skipped. One recalculation."""
    created = skipped = 0
    for uid in dict.fromkeys(body.unit_ids):
        unit = db.get(BuildingUnit, uid)
        if unit is None or _unit_has_owner_now(db, uid):
            skipped += 1
            continue
        _create_provisional(db, actor, unit)
        created += 1
    write_audit(db, actor.id, "owner.create_provisional.bulk", "units",
                {"created": created, "skipped": skipped, "origin": PROVISIONAL_ORIGIN})
    if created:
        hooks.after_data_change(db)
    db.commit()
    return {"created": created, "skipped": skipped}


@router.post("/units/{unit_id}/replace-provisional-owner")
def replace_provisional_owner(
    unit_id: uuid.UUID, body: ProvisionalReplace,
    actor: User = Depends(WRITE), db: Session = Depends(get_session),
):
    """A real owner replaces the 호's provisional owner (its only owner): the UNIT ownership and
    the stand-in's 대지권 (LAND) shares on the building's lots move to the real owner (a lot the
    real owner already holds is not duplicated); the real owner also gets 대지권 shares on any
    other lot of the building. Consent is per OWNER, so the stand-in's consent is NOT carried
    over (the real owner may hold other assets and already have an entry): it is closed in the
    history (``removed``, ``replaced_by_owner``) when the stand-in is deleted, and
    ``consent_reentry_required`` says whether a non-UNKNOWN entry existed."""
    from app.api.admin_people import _history, _snapshot
    from app.services.consent_service import owner_consent_state, remove_owner_consent
    from app.models import OwnerConsent

    unit = db.get(BuildingUnit, unit_id)
    if unit is None:
        raise HTTPException(status_code=404, detail="unit not found")
    real = db.get(Owner, body.owner_id)
    if real is None:
        raise HTTPException(status_code=404, detail="owner not found")
    rows = db.execute(select(Ownership, Owner).join(Owner, Owner.id == Ownership.owner_id)
                      .where(Ownership.asset_type == AssetType.UNIT, Ownership.asset_id == unit.id)).all()
    if len(rows) != 1 or not rows[0][1].is_provisional or real.is_provisional:
        raise HTTPException(status_code=409, detail="no_provisional_owner")
    old_own, stand_in = rows[0]
    old_rec = db.scalars(select(OwnerConsent).where(OwnerConsent.owner_id == stand_in.id)).first()
    old = owner_consent_state(old_rec) if old_rec is not None else None
    lots = set(_parcel_ids(db, [unit.building_id])[unit.building_id])
    moving = [old_own] + [o for o in db.scalars(select(Ownership).where(
        Ownership.owner_id == stand_in.id, Ownership.asset_type == AssetType.LAND))
        if o.asset_id in lots]
    moved = 0
    for o in moving:
        at, aid = o.asset_type, o.asset_id
        _history(db, actor, o.id, _snapshot(o), None)
        db.delete(o)
        db.flush()
        already = db.scalar(select(exists().where(Ownership.owner_id == real.id,
                                                  Ownership.asset_type == at, Ownership.asset_id == aid)))
        if already:
            continue
        # the 호 keeps the user's verified flag; a moved 대지권 share stays unverified
        new = Ownership(owner_id=real.id, asset_type=at, asset_id=aid, share_num=1, share_den=1,
                        verified=body.verified if at == AssetType.UNIT else False, source=Source.MANUAL)
        db.add(new)
        db.flush()
        _history(db, actor, new.id, None, _snapshot(new))
        moved += 1
    add_land_shares(db, actor.id, real.id, unit.building_id)
    if not db.scalar(select(exists().where(Ownership.owner_id == stand_in.id))):
        remove_owner_consent(db, stand_in, actor.id, "provisional owner replaced", real.id)
        db.delete(stand_in)  # the stand-in exists only for this 호
    write_audit(db, actor.id, "owner.replace_provisional", f"unit:{unit.id}",
                {"unit_id": str(unit.id), "provisional_owner_id": str(stand_in.id),
                 "owner_id": str(real.id), "moved": moved})
    hooks.after_data_change(db)
    db.commit()
    return {
        "old_owner_id": str(stand_in.id),
        "consent_reentry_required": bool(old and old["intent"] != "UNKNOWN"),
        "consent": _unit_consent(db, unit),
    }

