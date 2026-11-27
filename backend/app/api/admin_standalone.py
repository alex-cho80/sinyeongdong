"""(L) 단독·건물 소유자/동의: buildings WITHOUT a 호 list (단독·다가구·근생 …) and parcels with no building
('토지만 있는 필지') get the 세대-list owner + consent flow (F/G):

- GET /api/admin/assets/standalone-buildings, GET /api/admin/assets/land-only-parcels: in-scope,
  cross-building, filters, counts; owner names only (never contact); the consent row of the voter
  unit holding the asset (same shape as /api/admin/consents, so the existing PUT is reused)
- POST …/buildings/{id}/provisional-owner: ONE explicit user action; the stand-in gets the BUILDING
  ownership AND a LAND ownership on each of the building's in-scope parcels that has NO owner yet
  (house + lot = ONE voter unit); an owned lot is untouched. All unverified -> never OFFICIAL.
- POST …/parcels/{id}/provisional-owner: a land-only parcel's stand-in (LAND ownership)
- POST …/buildings/provisional-owners: ADMIN/SUPER_ADMIN explicit list (UI confirms the count)
- POST …/{buildings|parcels}/{id}/replace-provisional-owner: a real owner takes the stand-in's
  ownerships of this asset (and, for a building, its lots); consent is per owner (0012): the
  stand-in's entry is closed in the history, the real owner's own entry counts -> re-enter if needed
Limits (docs/09 §3.4): several buildings on one lot share the lot owner only if a person picks the
same owner; a building on several lots gets every free lot; building owner ≠ land owner is entered
by picking the real owners (소유자 지정), never guessed.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import Field
from sqlalchemy import String, cast, exists, func, literal, or_, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session

from app.api._listing import escape_like, place_clause
from app.api.admin_assets import (
    ADMIN_ONLY,
    CONSENT_EDIT,
    PROVISIONAL_ORIGIN,
    PROVISIONAL_SUFFIX,
    READ,
    WRITE,
    _addresses,
    _building_search,
    _first_address,
    _parcel_ids,
    _short_lot,
)
from app.audit import write_audit
from app.db import get_session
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
from app.schemas.admin import ProvisionalReplace, Strict
from app.services import hooks
from app.services.scope import scope_sql

router = APIRouter(prefix="/api/admin/assets", tags=["admin-assets-standalone"])

INTENTS = "^(AGREE|DISAGREE|PENDING|UNKNOWN|NONE)$"


class BuildingBulk(Strict):
    building_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


# ---- shared: owners + consent of BUILDING / LAND assets ---------------------------------------
def _key(asset_type: AssetType, col):
    return func.concat(literal(f"{asset_type.value}:"), cast(col, String))


def _has_owner(asset_type: AssetType, col):
    return exists().where(Ownership.asset_type == asset_type, Ownership.asset_id == col)


def _intent(asset_type: AssetType, col, intent: str):
    """The asset's unit (BUILDING population for a building, LAND for a parcel — an asset key
    belongs to exactly one population) has this DERIVED result; NONE = no unit yet."""
    base = exists().where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None),
                          VoterUnitRow.asset_ids.has_key(_key(asset_type, col)))
    if intent == "NONE":
        return ~base
    return exists().where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None),
                          VoterUnitRow.asset_ids.has_key(_key(asset_type, col)),
                          VoterUnitRow.result == intent)


def _owners_of(db: Session, asset_type: AssetType, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict]]:
    out: dict[uuid.UUID, list[dict]] = {i: [] for i in ids}
    if ids:
        for aid, oid, name, prov, kind in db.execute(
            select(Ownership.asset_id, Owner.id, Owner.display_name, Owner.is_provisional, Owner.kind)
            .join(Owner, Owner.id == Ownership.owner_id)
            .where(Ownership.asset_type == asset_type, Ownership.asset_id.in_(ids))
            .order_by(Owner.display_name, Owner.id)
        ):
            # (0014) kind: the UI marks a PUBLIC owner '산정 제외(공공)' when the policy excludes them
            out[aid].append({"owner_id": str(oid), "display_name": name, "is_provisional": prov,
                             "kind": getattr(kind, "value", kind)})
    return out


def _consents(db: Session, asset_type: AssetType, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    """asset id -> the unit row (members' own consents + derived result) of the population the
    asset belongs to (BUILDING -> 건물 unit, LAND -> 토지 unit)."""
    from app.api.admin_consents import unit_rows
    from app.services.consent_service import asset_key

    keys = {asset_key(asset_type, i): i for i in ids}
    if not keys:
        return {}
    rows = list(db.scalars(
        select(VoterUnitRow)
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None),
               VoterUnitRow.asset_ids.has_any(array(list(keys))))
        .order_by(VoterUnitRow.voter_id)
    ))
    out: dict[uuid.UUID, dict] = {}
    for unit, row in zip(rows, unit_rows(db, rows), strict=True):
        for k in unit.asset_ids:
            if k in keys:
                out[keys[k]] = jsonable_encoder(row)
    return out


def _page(db: Session, stmt, order, page: int, page_size: int):
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = list(db.scalars(stmt.order_by(*order).limit(page_size).offset((page - 1) * page_size)))
    return rows, total


def _summary(db: Session, base, asset_type: AssetType, col, label: str) -> dict:
    return {
        label: db.scalar(select(func.count()).select_from(base.subquery())) or 0,
        "owner_missing": db.scalar(select(func.count()).select_from(base.where(~_has_owner(asset_type, col)).subquery())) or 0,
        "agree": db.scalar(select(func.count()).select_from(base.where(_intent(asset_type, col, "AGREE")).subquery())) or 0,
    }


def standalone_buildings_where(s=None):
    """In-scope buildings with no 호 list."""
    no_units = ~exists().where(BuildingUnit.building_id == Building.id)
    return no_units if s is None else (no_units & s.building())


def land_only_where(s=None, all_land: bool = False):
    """In-scope parcels with no building; 지목 '대' only unless ``all_land`` (roads / 공공 hidden)."""
    cond = ~exists().where(BuildingParcel.parcel_id == Parcel.id)
    if not all_land:
        cond = cond & (Parcel.jimok == "대")
    return cond if s is None else (cond & s.parcel())


# ---- lists ------------------------------------------------------------------------------------
BUILDING_SORT = {"building": Building.register_id, "name": Building.name, "use": Building.main_use_name}


@router.get("/standalone-buildings")
def list_standalone_buildings(
    owner: str | None = Query(default=None, pattern="^(all|none|assigned)$"),
    intent: str | None = Query(default=None, pattern=INTENTS),
    use: str | None = Query(default=None, max_length=100),
    q: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    s = scope_sql(db)
    base = select(Building).where(standalone_buildings_where(s))
    summary = _summary(db, base, AssetType.BUILDING, Building.id, "buildings")
    stmt = base
    if owner == "none":
        stmt = stmt.where(~_has_owner(AssetType.BUILDING, Building.id))
    elif owner == "assigned":
        stmt = stmt.where(_has_owner(AssetType.BUILDING, Building.id))
    if intent:
        stmt = stmt.where(_intent(AssetType.BUILDING, Building.id, intent))
    if use:
        stmt = stmt.where(Building.main_use_name.ilike(f"%{escape_like(use)}%", escape="\\"))
    cond = _building_search(q)
    if cond is not None:
        stmt = stmt.where(cond)
    col = BUILDING_SORT.get((sort or "building").lstrip("-"))
    if col is None:
        raise HTTPException(status_code=422, detail="invalid sort")
    rows, total = _page(db, stmt, [col.desc() if (sort or "").startswith("-") else col.asc(), Building.id], page, page_size)
    ids = [b.id for b in rows]
    owners, consent = _owners_of(db, AssetType.BUILDING, ids), _consents(db, AssetType.BUILDING, ids)
    pids = _parcel_ids(db, ids)
    addrs = _addresses(db, [p for ps in pids.values() for p in ps])
    lot_owner_rows = _owners_of(db, AssetType.LAND, [p for ps in pids.values() for p in ps])
    lot_units = _consents(db, AssetType.LAND, [p for ps in pids.values() for p in ps])
    items = []
    for b in rows:
        lots = {o["owner_id"]: o for p in pids[b.id] for o in lot_owner_rows.get(p, [])}
        land = {lot_units[p]["voter_id"]: lot_units[p] for p in pids[b.id] if p in lot_units}
        items.append({
            "id": str(b.id), "register_id": b.register_id, "name": b.name,
            "parcel_address": _first_address(pids[b.id], addrs), "main_use_name": b.main_use_name,
            "household_count": b.household_count, "dwelling_count": b.dwelling_count,
            "housing_type": b.housing_type.value, "owners": owners[b.id],
            "consent": consent.get(b.id) if owners[b.id] else None,
            # (0012) the 토지 units of its lots (same owners' consents, derived per land unit)
            "land_consents": sorted(land.values(), key=lambda r: r["voter_id"]),
            # 'same owner as the lot': owners of its lots, offered only while the building has none
            "lot_owners": [] if owners[b.id] else sorted(lots.values(), key=lambda o: o["display_name"]),
        })
    return {"items": items, "total": total, "summary": summary}


@router.get("/land-only-parcels")
def list_land_only_parcels(
    all_land: bool = False,
    owner: str | None = Query(default=None, pattern="^(all|none|assigned)$"),
    intent: str | None = Query(default=None, pattern=INTENTS),
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    s = scope_sql(db)
    base = select(Parcel).where(land_only_where(s, all_land))
    summary = _summary(db, base, AssetType.LAND, Parcel.id, "parcels")
    stmt = base
    if owner == "none":
        stmt = stmt.where(~_has_owner(AssetType.LAND, Parcel.id))
    elif owner == "assigned":
        stmt = stmt.where(_has_owner(AssetType.LAND, Parcel.id))
    if intent:
        stmt = stmt.where(_intent(AssetType.LAND, Parcel.id, intent))
    if q:
        stmt = stmt.where(or_(Parcel.pnu == q.strip(), place_clause(q, Parcel.pnu, Parcel.address)))
    rows, total = _page(db, stmt, [Parcel.pnu.asc(), Parcel.id], page, page_size)
    ids = [p.id for p in rows]
    owners, consent = _owners_of(db, AssetType.LAND, ids), _consents(db, AssetType.LAND, ids)
    items = [{
        "id": str(p.id), "pnu": p.pnu, "address": p.address, "jimok": p.jimok,
        "area_m2": str(p.area_m2) if p.area_m2 is not None else None,
        "parcel_ownership_class": p.parcel_ownership_class, "owners": owners[p.id],
        "consent": consent.get(p.id) if owners[p.id] else None,
    } for p in rows]
    return {"items": items, "total": total, "summary": summary}


# ---- provisional owners -------------------------------------------------------------------------
def _own(db: Session, actor: User, owner_id, asset_type: AssetType, asset_id, verified=False) -> Ownership:
    from app.api.admin_people import _history, _snapshot

    o = Ownership(owner_id=owner_id, asset_type=asset_type, asset_id=asset_id, share_num=1, share_den=1,
                  verified=verified, source=Source.MANUAL)
    db.add(o)
    db.flush()
    _history(db, actor, o.id, None, _snapshot(o))
    return o


def _building_place(db: Session, b: Building) -> str:
    place = (b.name or "").strip()
    if not place:
        pids = _parcel_ids(db, [b.id])[b.id]
        place = _short_lot(_first_address(pids, _addresses(db, pids))) or b.register_id
    return place


def _create_for_building(db: Session, actor: User, b: Building) -> tuple[Owner, int]:
    tail = PROVISIONAL_SUFFIX
    owner = Owner(display_name=(_building_place(db, b)[: 200 - len(tail)] + tail).strip(),
                  is_provisional=True, source=Source.MANUAL)
    db.add(owner)
    db.flush()
    _own(db, actor, owner.id, AssetType.BUILDING, b.id)
    s = scope_sql(db)
    free_lots = db.scalars(
        select(Parcel.id).join(BuildingParcel, BuildingParcel.parcel_id == Parcel.id)
        .where(BuildingParcel.building_id == b.id, s.parcel(), ~_has_owner(AssetType.LAND, Parcel.id))
        .order_by(Parcel.pnu)).all()
    for pid in free_lots:  # house + its free lot(s) = one person = ONE voter unit
        _own(db, actor, owner.id, AssetType.LAND, pid)
    write_audit(db, actor.id, "owner.create_provisional", f"owner:{owner.id}",
                {"building_id": str(b.id), "owner_id": str(owner.id), "lots_added": len(free_lots),
                 "origin": PROVISIONAL_ORIGIN})
    return owner, len(free_lots)


def _check_building(db: Session, b: Building | None) -> Building:
    if b is None:
        raise HTTPException(status_code=404, detail="building not found")
    if db.scalar(select(exists().where(BuildingUnit.building_id == b.id))):
        raise HTTPException(status_code=409, detail="building_has_units")  # use the 호 flow
    if db.scalar(select(_has_owner(AssetType.BUILDING, b.id))):
        raise HTTPException(status_code=409, detail="building_has_owner")
    return b


@router.post("/buildings/{building_id}/provisional-owner", status_code=201)
def create_building_provisional_owner(
    building_id: uuid.UUID, actor: User = Depends(CONSENT_EDIT), db: Session = Depends(get_session),
):
    b = _check_building(db, db.get(Building, building_id))
    owner, lots = _create_for_building(db, actor, b)
    hooks.after_data_change(db)
    db.commit()
    return {"owner_id": str(owner.id), "display_name": owner.display_name, "lots_added": lots,
            "consent": _consents(db, AssetType.BUILDING, [b.id]).get(b.id)}


@router.post("/buildings/provisional-owners")
def create_building_provisional_owners(
    body: BuildingBulk, actor: User = Depends(ADMIN_ONLY), db: Session = Depends(get_session),
):
    created = skipped = 0
    for bid in dict.fromkeys(body.building_ids):
        try:
            b = _check_building(db, db.get(Building, bid))
        except HTTPException:
            skipped += 1
            continue
        _create_for_building(db, actor, b)
        created += 1
    write_audit(db, actor.id, "owner.create_provisional.bulk", "buildings",
                {"created": created, "skipped": skipped, "origin": PROVISIONAL_ORIGIN})
    if created:
        hooks.after_data_change(db)
    db.commit()
    return {"created": created, "skipped": skipped}


@router.post("/parcels/{parcel_id}/provisional-owner", status_code=201)
def create_parcel_provisional_owner(
    parcel_id: uuid.UUID, actor: User = Depends(CONSENT_EDIT), db: Session = Depends(get_session),
):
    p = db.get(Parcel, parcel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="parcel not found")
    if db.scalar(select(exists().where(BuildingParcel.parcel_id == p.id))):
        raise HTTPException(status_code=409, detail="parcel_has_building")  # use the building flow
    if db.scalar(select(_has_owner(AssetType.LAND, p.id))):
        raise HTTPException(status_code=409, detail="parcel_has_owner")
    tail = PROVISIONAL_SUFFIX
    place = _short_lot(p.address) or p.pnu
    owner = Owner(display_name=(place[: 200 - len(tail)] + tail).strip(), is_provisional=True, source=Source.MANUAL)
    db.add(owner)
    db.flush()
    _own(db, actor, owner.id, AssetType.LAND, p.id)
    write_audit(db, actor.id, "owner.create_provisional", f"owner:{owner.id}",
                {"parcel_id": str(p.id), "owner_id": str(owner.id), "origin": PROVISIONAL_ORIGIN})
    hooks.after_data_change(db)
    db.commit()
    return {"owner_id": str(owner.id), "display_name": owner.display_name,
            "consent": _consents(db, AssetType.LAND, [p.id]).get(p.id)}


def _replace(db: Session, actor: User, asset_type: AssetType, asset_id, extra_land: list[uuid.UUID],
             body: ProvisionalReplace) -> dict | None:
    """Move the stand-in's ownerships of this asset (and, for a building, of its lots) to the real
    owner; delete the stand-in (closing its owner consent in the history) when nothing is left.
    Returns the stand-in's OLD consent state (per owner, 0012). No commit."""
    from app.api.admin_people import _history, _snapshot
    from app.models import OwnerConsent
    from app.services.consent_service import owner_consent_state, remove_owner_consent

    real = db.get(Owner, body.owner_id)
    if real is None:
        raise HTTPException(status_code=404, detail="owner not found")
    rows = db.execute(select(Ownership, Owner).join(Owner, Owner.id == Ownership.owner_id)
                      .where(Ownership.asset_type == asset_type, Ownership.asset_id == asset_id)).all()
    if len(rows) != 1 or not rows[0][1].is_provisional or real.is_provisional:
        raise HTTPException(status_code=409, detail="no_provisional_owner")
    _own0, stand_in = rows[0]
    old_rec = db.scalars(select(OwnerConsent).where(OwnerConsent.owner_id == stand_in.id)).first()
    old = {**owner_consent_state(old_rec), "owner_id": str(stand_in.id)} if old_rec is not None \
        else {"intent": "UNKNOWN", "owner_id": str(stand_in.id)}
    moving = [o for o in db.scalars(select(Ownership).where(Ownership.owner_id == stand_in.id))
              if o.asset_id == asset_id or (o.asset_type == AssetType.LAND and o.asset_id in extra_land)]
    for o in moving:
        _history(db, actor, o.id, _snapshot(o), None)
        already = db.scalar(select(exists().where(Ownership.owner_id == real.id, Ownership.asset_type == o.asset_type,
                                                  Ownership.asset_id == o.asset_id)))
        at, aid = o.asset_type, o.asset_id
        db.delete(o)
        db.flush()
        if not already:
            _own(db, actor, real.id, at, aid, verified=body.verified)
    if not db.scalar(select(exists().where(Ownership.owner_id == stand_in.id))):
        remove_owner_consent(db, stand_in, actor.id, "provisional owner replaced", real.id)
        db.delete(stand_in)
    write_audit(db, actor.id, "owner.replace_provisional", f"{asset_type.value.lower()}:{asset_id}",
                {"asset_type": asset_type.value, "asset_id": str(asset_id),
                 "provisional_owner_id": str(stand_in.id), "owner_id": str(real.id), "moved": len(moving)})
    return old


def _replaced(db: Session, asset_type: AssetType, asset_id, old: dict | None) -> dict:
    return {"old_owner_id": old["owner_id"] if old else None,
            "consent_reentry_required": bool(old and old["intent"] != "UNKNOWN"),
            "consent": _consents(db, asset_type, [asset_id]).get(asset_id)}


@router.post("/buildings/{building_id}/replace-provisional-owner")
def replace_building_provisional_owner(
    building_id: uuid.UUID, body: ProvisionalReplace,
    actor: User = Depends(WRITE), db: Session = Depends(get_session),
):
    b = db.get(Building, building_id)
    if b is None:
        raise HTTPException(status_code=404, detail="building not found")
    old = _replace(db, actor, AssetType.BUILDING, b.id, _parcel_ids(db, [b.id])[b.id], body)
    hooks.after_data_change(db)
    db.commit()
    return _replaced(db, AssetType.BUILDING, b.id, old)


@router.post("/parcels/{parcel_id}/replace-provisional-owner")
def replace_parcel_provisional_owner(
    parcel_id: uuid.UUID, body: ProvisionalReplace,
    actor: User = Depends(WRITE), db: Session = Depends(get_session),
):
    if db.get(Parcel, parcel_id) is None:
        raise HTTPException(status_code=404, detail="parcel not found")
    old = _replace(db, actor, AssetType.LAND, parcel_id, [], body)
    hooks.after_data_change(db)
    db.commit()
    return _replaced(db, AssetType.LAND, parcel_id, old)
