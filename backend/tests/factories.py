"""Small DB factories shared by API tests (no HTTP)."""
from __future__ import annotations

from sqlalchemy import select

from app.engine.types import Intent, OwnerKind
from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    ConsentPolicy,
    District,
    DistrictParcel,
    HousingType,
    Owner,
    OwnerConsent,
    Ownership,
    Parcel,
    VoterUnitRow,
)


def owner(db, name="갑", kind=OwnerKind.PRIVATE, agency=None, **kw):
    o = Owner(kind=kind, agency_id=agency, display_name=name, **kw)
    db.add(o)
    db.flush()
    return o


def own(db, o, asset_type, asset, verified=True, **kw):
    x = Ownership(owner_id=o.id, asset_type=asset_type, asset_id=asset.id,
                  share_num=1, share_den=1, verified=verified, **kw)
    db.add(x)
    db.flush()
    return x


def parcel(db, pnu, o=None, verified=True, **kw):
    p = Parcel(pnu=pnu, **kw)
    db.add(p)
    db.flush()
    if o is not None:
        own(db, o, AssetType.LAND, p, verified=verified)
    return p


def building(db, reg, *parcels, **kw):
    kw.setdefault("housing_type", HousingType.MULTI_UNIT)
    b = Building(register_id=reg, **kw)
    db.add(b)
    db.flush()
    for p in parcels:
        db.add(BuildingParcel(building_id=b.id, parcel_id=p.id))
    db.flush()
    return b


def unit(db, b, ho, **kw):
    u = BuildingUnit(building_id=b.id, ho=ho, **kw)
    db.add(u)
    db.flush()
    return u


def official_list(db, *parcels, area=None, confirmed=True):
    """Create the district (if needed) and list ``parcels`` as 편입 필지.

    ``confirmed`` (default True: these tests model a list the 구청 has confirmed) records the
    confirmation; pass False to keep the list UNCONFIRMED (blocker OFFICIAL_LIST_UNCONFIRMED)."""
    from datetime import UTC, datetime

    d = db.scalars(select(District).limit(1)).first()
    if d is None:
        d = District(name="신영동 정비구역", boundary_status="UNAVAILABLE")
        db.add(d)
        db.flush()
    if confirmed:
        d.parcel_list_status = "CONFIRMED"
        d.parcel_list_confirmed_at = datetime.now(UTC)
        d.parcel_list_confirm_note = "시험: 구청 확인 공문"
    else:
        d.parcel_list_status = "UNCONFIRMED"
        d.parcel_list_confirmed_at = d.parcel_list_confirm_note = None
    for p in parcels:
        db.add(DistrictParcel(district_id=d.id, parcel_id=p.id, included_area_m2=area))
    db.flush()
    return d


def approve_policy(db, version=1, target=(3, 4), joint=(3, 4), op="GTE", area=False):
    if hasattr(ConsentPolicy, "target_num"):
        ratios = dict(target_num=target[0], target_den=target[1],
                      joint_num=joint[0], joint_den=joint[1])
    else:  # pre-0003 schema (TEMPORARY until the I2 fraction columns land)
        from decimal import Decimal
        ratios = dict(target_ratio=Decimal(target[0]) / Decimal(target[1]),
                      joint_rep_threshold=Decimal(joint[0]) / Decimal(joint[1]))
    db.add(ConsentPolicy(
        version=version, approved=True, target_op=op,
        area_requirement_applies=area, law_refs=["도시정비법 시행령 제33조"], **ratios,
    ))
    db.flush()


def agree_all_verified(db):
    """Every owner of an active unit (both populations): AGREE with a submitted + verified
    document (per-owner consent, 0012). Returns the active voter ids."""
    rows = list(db.scalars(select(VoterUnitRow).where(VoterUnitRow.active.is_(True),
                                                      VoterUnitRow.population.is_not(None))))
    owners = {o for r in rows for o in r.owner_ids}
    for rec in db.scalars(select(OwnerConsent)):
        if str(rec.owner_id) in owners:
            rec.intent = Intent.AGREE
            rec.document_submitted = True
            rec.document_verified = True
    db.flush()
    return [r.voter_id for r in rows]


def set_intent(db, o, intent, verified=False, submitted=None):
    """Directly set ONE owner's consent (no API, no recalculation)."""
    rec = db.scalars(select(OwnerConsent).where(OwnerConsent.owner_id == o.id)).first()
    if rec is None:
        rec = OwnerConsent(owner_id=o.id)
        db.add(rec)
    rec.intent = intent
    rec.document_submitted = verified if submitted is None else submitted
    rec.document_verified = verified
    db.flush()
    return rec


def owner_consent(db, o):
    return db.scalars(select(OwnerConsent).where(OwnerConsent.owner_id == o.id)).first()


def units_of(db, population=None):
    """Active population units (optionally one population), by voter id."""
    stmt = select(VoterUnitRow).where(VoterUnitRow.active.is_(True),
                                      VoterUnitRow.population.is_not(None))
    if population is not None:
        stmt = stmt.where(VoterUnitRow.population == population)
    return list(db.scalars(stmt.order_by(VoterUnitRow.voter_id)))


def approve_policy_land(db, version=1, target=(3, 4), land=(3, 10), land_op="GTE", each=False,
                        joint=(3, 4), op="GTE", building_lots=False):
    """An approved policy WITH a land target (test values only; nothing is seeded in the app)."""
    db.add(ConsentPolicy(
        version=version, approved=True, target_op=op, target_num=target[0], target_den=target[1],
        joint_num=joint[0], joint_den=joint[1], area_requirement_applies=False,
        land_target_num=None if land is None else land[0],
        land_target_den=None if land is None else land[1],
        land_target_op=None if land is None else land_op, land_count_each_coowner=each,
        land_include_building_lots=building_lots,
        law_refs=["도시정비법 시행령 제33조"],
    ))
    db.flush()


def rebuild_and_recalc(db):
    from app.services.consent_service import rebuild_voter_units, recalculate

    rebuild_voter_units(db)
    return recalculate(db)
