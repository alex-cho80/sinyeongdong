"""Admin consent and consent-policy endpoints.

Since migration 0012 consent is entered PER OWNER (``PUT /consents/owners/{owner_id}``) and
counted in both populations (건물 / 토지) the owner belongs to; a voter unit's result is derived
(engine.rates.derive_unit). The legacy per-voter-unit PUT is gone.

Owner contact is never selected here, so it cannot leak into any response.
"""
import uuid
from datetime import UTC, datetime
from fractions import Fraction

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.engine.rates import derive_unit, explain_unit, unit_threshold
from app.engine.types import Intent, Population
from app.models import (
    AssetType,
    AuditLog,
    Building,
    BuildingParcel,
    BuildingUnit,
    ConsentPolicy,
    ConsentRecord,
    Owner,
    OwnerConsent,
    Parcel,
    User,
    VoterUnitRow,
)
from app.schemas.consent import ConsentPatch, LawRef, PolicyIn
from app.security.rbac import Role, require_role
from app.services import consent_service as svc
from app.services import hooks

router = APIRouter(prefix="/api/admin", tags=["admin-consents"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
EDIT = require_role(Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.SUPER_ADMIN)
POLICY_WRITE = require_role(Role.ADMIN, Role.SUPER_ADMIN)

_DATA_ROLES = {Role.ADMIN.value, Role.DATA_ENTRY.value, Role.SUPER_ADMIN.value}
_VERIFY_ROLES = {Role.CONSENT_REVIEWER.value, Role.ADMIN.value, Role.SUPER_ADMIN.value}


# ---- row rendering ----------------------------------------------------------
def _join(values) -> str | None:
    vals = sorted({v for v in values if v})
    return ", ".join(vals) if vals else None


def _by_id(db: Session, model, ids: set) -> dict:
    # Only the display columns are used; contact columns are never rendered.
    return {o.id: o for o in db.scalars(select(model).where(model.id.in_(ids)))}


def _describe(db: Session, rows: list[VoterUnitRow]) -> dict[str, dict]:
    """Location/owner display fields per voter unit, resolved in bulk."""
    keys = {k for r in rows for k in r.asset_ids}
    parsed = [svc.parse_asset_key(k) for k in keys]
    land = {i for t, i in parsed if t is AssetType.LAND}
    bld = {i for t, i in parsed if t is AssetType.BUILDING}
    unit_ids = {i for t, i in parsed if t is AssetType.UNIT}
    units = _by_id(db, BuildingUnit, unit_ids)
    bld_all = bld | {u.building_id for u in units.values()}
    buildings = _by_id(db, Building, bld_all)
    bparcels: dict[uuid.UUID, set[uuid.UUID]] = {}
    for b_id, p_id in db.execute(
        select(BuildingParcel.building_id, BuildingParcel.parcel_id)
        .where(BuildingParcel.building_id.in_(bld_all))
    ):
        bparcels.setdefault(b_id, set()).add(p_id)
    parcels = _by_id(db, Parcel, land | {p for s in bparcels.values() for p in s})
    owner_ids = {uuid.UUID(o) for r in rows for o in r.owner_ids}
    names = {
        i: n for i, n in db.execute(
            select(Owner.id, Owner.display_name).where(Owner.id.in_(owner_ids))
        )
    }

    out: dict[str, dict] = {}
    for r in rows:
        r_land, r_bld, r_units = set(), set(), []
        for k in r.asset_ids:
            t, i = svc.parse_asset_key(k)
            if t is AssetType.LAND:
                r_land.add(i)
            elif t is AssetType.BUILDING:
                r_bld.add(i)
            elif i in units:
                r_units.append(units[i])
                r_bld.add(units[i].building_id)
        # (D') 공유지연명 reference of the unit's own LAND assets (warning hint only)
        co_counts = sorted({parcels[p].parcel_co_owner_count for p in r_land
                            if p in parcels and parcels[p].parcel_co_owner_count is not None})
        for b in r_bld:
            r_land |= bparcels.get(b, set())
        ps = [parcels[p] for p in r_land if p in parcels]
        bs = [buildings[b] for b in r_bld if b in buildings]
        out[r.voter_id] = {
            "jibun": _join(p.address or p.pnu for p in ps),
            "building_name": _join(b.name for b in bs),
            "housing_type": _join(b.housing_type.value for b in bs),
            "dong": _join(u.dong for u in r_units),
            "ho": _join(u.ho for u in r_units),
            "owner_display_name": _join(names.get(uuid.UUID(o)) for o in r.owner_ids),
            "parcel_co_owner_counts": co_counts,
        }
    return out


def owner_consent_json(rec: OwnerConsent | None, owner: Owner | None, owner_id: str) -> dict:
    """One member of a unit: the owner's own consent (entered once, counted in both rates)."""
    base = {
        "owner_id": owner_id,
        "display_name": owner.display_name if owner else None,
        "is_provisional": bool(owner.is_provisional) if owner else False,
        "whereabouts_unknown": bool(owner.whereabouts_unknown) if owner else False,
        "kind": owner.kind.value if owner else None,
    }
    if rec is None:  # not created yet (the next rebuild creates it): never shown as 0
        return {**base, "intent": Intent.UNKNOWN.value, "document_submitted": False,
                "document_verified": False, "confirmed_on": None, "agreed_on": None,
                "method": None, "note": None, "version": None, "updated_at": None,
                "updated_by": None}
    return {
        **base,
        "intent": Intent(rec.intent).value,
        "document_submitted": rec.document_submitted,
        "document_verified": rec.document_verified,
        "confirmed_on": rec.confirmed_on,
        "agreed_on": rec.agreed_on,
        "method": rec.method,
        "note": rec.note,
        "version": rec.version,
        "updated_at": rec.updated_at,
        "updated_by": rec.updated_by,
    }


def _frac_text(f) -> str | None:
    return None if f is None else f"{f.numerator}/{f.denominator}"


def unit_rows(db: Session, rows: list[VoterUnitRow]) -> list[dict]:
    """Unit rows (both populations) with every member's own consent and the DERIVED result."""
    if not rows:
        return []
    desc = _describe(db, rows)
    owner_ids = {o for r in rows for o in r.owner_ids}
    recs = svc.owner_consents_of(db, owner_ids)
    owners = {str(o.id): o for o in db.scalars(
        select(Owner).where(Owner.id.in_([uuid.UUID(o) for o in owner_ids])))}
    policy = svc.current_policy(db)
    kinds = svc._owner_kinds(db)
    out = []
    for r in rows:
        unit = svc.unit_from_row(db, r, kinds)
        th = unit_threshold(unit, policy)
        inputs = {o: svc.owner_consent_input(recs[o]) for o in r.owner_ids if o in recs}
        # live derivation (same rule as the stored read model; the snapshot is the record)
        res = derive_unit(unit, inputs, policy)
        out.append({
            "voter_id": r.voter_id,
            "population": r.population,
            **desc[r.voter_id],
            "excluded": r.excluded,
            "unit_reasons": list(r.reasons or []),
            "owner_count": len(r.owner_ids or []),
            "active": r.active,
            "result": res.result.value,
            "agree_count": res.agree,
            "verified_agree_count": res.verified_agree,
            "official": res.official,
            # the joint threshold this unit's result is derived with (1/1 for one owner)
            "threshold": _frac_text(th),
            "threshold_num": th.numerator,
            "threshold_den": th.denominator,
            "members": [owner_consent_json(recs.get(o), owners.get(o), o) for o in r.owner_ids],
        })
    return out


def _json(payload, status_code: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=jsonable_encoder(payload))


def _keys_for_building(db: Session, building_id: uuid.UUID) -> list[str]:
    return [svc.asset_key(AssetType.BUILDING, building_id)] + [
        svc.asset_key(AssetType.UNIT, u)
        for u in db.scalars(select(BuildingUnit.id).where(BuildingUnit.building_id == building_id))
    ] + [svc.asset_key(AssetType.LAND, p) for p in db.scalars(
        select(BuildingParcel.parcel_id).where(BuildingParcel.building_id == building_id))]


def _keys_for_parcel(db: Session, parcel_id: uuid.UUID) -> list[str]:
    b_ids = list(db.scalars(
        select(BuildingParcel.building_id).where(BuildingParcel.parcel_id == parcel_id)))
    keys = [svc.asset_key(AssetType.LAND, parcel_id)]
    keys += [svc.asset_key(AssetType.BUILDING, b) for b in b_ids]
    if b_ids:
        keys += [svc.asset_key(AssetType.UNIT, u) for u in db.scalars(
            select(BuildingUnit.id).where(BuildingUnit.building_id.in_(b_ids)))]
    return keys


# ---- consents ---------------------------------------------------------------
@router.get("/consents")
def list_consents(
    population: Population | None = None,
    building_id: uuid.UUID | None = None,
    parcel_id: uuid.UUID | None = None,
    owner_id: uuid.UUID | None = None,
    intent: Intent | None = Query(default=None, description="filter on the DERIVED unit result"),
    excluded: bool | None = None,
    joint: bool | None = Query(default=None, description="true: multi-owner units only"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    """Active voter units of both populations (or one), each with its members' own consents and
    the derived unit result. ``counts`` = per population number of matching units."""
    stmt = select(VoterUnitRow).where(VoterUnitRow.active.is_(True),
                                      VoterUnitRow.population.is_not(None))
    if population is not None:
        stmt = stmt.where(VoterUnitRow.population == population.value)
    if intent is not None:
        stmt = stmt.where(VoterUnitRow.result == intent.value)
    if excluded is not None:
        stmt = stmt.where(VoterUnitRow.excluded.is_(excluded))
    if joint is not None:
        n = func.jsonb_array_length(VoterUnitRow.owner_ids)
        stmt = stmt.where(n > 1 if joint else n <= 1)
    if owner_id is not None:
        stmt = stmt.where(VoterUnitRow.owner_ids.contains([str(owner_id)]))
    if building_id is not None:
        stmt = stmt.where(VoterUnitRow.asset_ids.has_any(array(_keys_for_building(db, building_id))))
    if parcel_id is not None:
        stmt = stmt.where(VoterUnitRow.asset_ids.has_any(array(_keys_for_parcel(db, parcel_id))))
    sq = stmt.subquery()
    by_pop = {p.value: 0 for p in Population}
    for pop, n in db.execute(select(sq.c.population, func.count()).group_by(sq.c.population)):
        by_pop[pop] = int(n)
    total = sum(by_pop.values())
    rows = list(db.scalars(
        stmt.order_by(VoterUnitRow.population, VoterUnitRow.voter_id)
        .limit(page_size).offset((page - 1) * page_size)))
    return _json({"items": unit_rows(db, rows), "total": total, "counts": by_pop})


def _legacy_row(desc: dict, unit: VoterUnitRow, rec: ConsentRecord) -> dict:
    return {
        "voter_id": unit.voter_id,
        **desc,
        "excluded": unit.excluded,
        "unit_reasons": list(unit.reasons or []),
        "owner_count": len(unit.owner_ids or []),
        "active": unit.active,
        "legacy": True,
        "intent": Intent(rec.intent).value,
        "document_submitted": rec.document_submitted,
        "document_verified": rec.document_verified,
        "confirmed_on": rec.confirmed_on,
        "agreed_on": rec.agreed_on,
        "method": rec.method,
        "note": rec.note,
        "joint_agree_count": rec.joint_agree_count,
        "joint_total_count": rec.joint_total_count,
        "migrated_to_owners": rec.migrated_to_owners,
        "updated_at": rec.updated_at,
        "version": rec.version,
    }


@router.get("/consents/superseded")
def list_superseded(_: User = Depends(READ), db: Session = Depends(get_session)):
    """LEGACY records (voter units before 0012) that still carry a non-UNKNOWN intent and were
    NOT copied to owner consents by migration 0012 — e.g. 공유 units whose per-owner intents are
    unknown, or units superseded earlier: re-enter per owner, then they can be ignored. Read-only.
    ``superseded_by`` lists the current units (both populations) of the same owners."""
    pairs = db.execute(
        select(VoterUnitRow, ConsentRecord)
        .join(ConsentRecord, ConsentRecord.voter_id == VoterUnitRow.voter_id)
        .where(VoterUnitRow.active.is_(False), ConsentRecord.intent != Intent.UNKNOWN,
               ConsentRecord.migrated_to_owners.is_(False))
        .order_by(VoterUnitRow.voter_id)
    ).all()
    owner_to_active: dict[str, set[str]] = {}
    for vid, owners in db.execute(
        select(VoterUnitRow.voter_id, VoterUnitRow.owner_ids)
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None))
    ):
        for o in owners:
            owner_to_active.setdefault(o, set()).add(vid)
    desc = _describe(db, [u for u, _ in pairs])
    items = []
    for unit, rec in pairs:
        item = _legacy_row(desc[unit.voter_id], unit, rec)
        item["superseded_by"] = sorted({v for o in unit.owner_ids for v in owner_to_active.get(o, ())})
        items.append(item)
    return _json({"items": items, "total": len(items)})


@router.get("/consents/owners/{owner_id}")
def get_owner_consent(owner_id: uuid.UUID, _: User = Depends(READ),
                      db: Session = Depends(get_session)):
    owner = db.get(Owner, owner_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="owner not found")
    rec = svc.owner_consents_of(db, [owner_id]).get(str(owner_id))
    return _json({"consent": owner_consent_json(rec, owner, str(owner_id)),
                  "units": unit_rows(db, svc.owner_unit_rows(db, owner_id))})


@router.get("/consents/{voter_id}/explain")
def explain(voter_id: str, _: User = Depends(READ), db: Session = Depends(get_session)):
    row = db.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == voter_id)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="voter unit not found")
    if row.population is None:  # legacy unit (before 0012): no derived result
        return _json({"voter_id": voter_id, "active": row.active, "legacy": True,
                      "reasons": ["LEGACY_UNIT"], "unit_reasons": list(row.reasons or [])})
    unit = svc.unit_from_row(db, row)
    policy = svc.current_policy(db)
    recs = svc.owner_consents_of(db, row.owner_ids)
    res = derive_unit(unit, {o: svc.owner_consent_input(recs[o]) for o in row.owner_ids if o in recs},
                      policy)
    return _json({
        "voter_id": voter_id, "population": row.population, "active": row.active,
        "reasons": explain_unit(unit, res, policy),
        "unit_reasons": list(row.reasons or []),
        "result": res.result.value, "agree_count": res.agree, "owner_count": res.total,
        "verified_agree_count": res.verified_agree, "threshold": _frac_text(res.threshold),
    })


@router.put("/consents/owners/{owner_id}")
def put_owner_consent(
    owner_id: uuid.UUID,
    patch: ConsentPatch,
    actor: User = Depends(EDIT),
    db: Session = Depends(get_session),
):
    """ONE owner's consent (entered once; counts in the 건물 and/or 토지 rate the owner belongs
    to). Optimistic locking on ``version``; document/verification rules as before."""
    fields = set(patch.model_fields_set) - {"version"}
    if not fields:
        raise HTTPException(status_code=422, detail="no fields to update")
    if "document_verified" in fields and actor.role not in _VERIFY_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    if fields - {"document_verified"} and actor.role not in _DATA_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    try:
        rec = svc.set_owner_consent(db, owner_id, patch, patch.version, actor.id)
        db.commit()
    except svc.StaleVersion as e:
        db.rollback()
        return _json({"detail": "stale_version", "current_version": e.current_version}, 409)
    except svc.ConsentNotFound:
        db.rollback()
        raise HTTPException(status_code=404, detail="owner consent not found") from None
    except svc.ConsentInvalid as e:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(e)) from None
    except svc.ConsentConflict as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=e.code) from None
    except Exception:
        db.rollback()
        raise
    owner = db.get(Owner, owner_id)
    return _json({
        "consent": owner_consent_json(rec, owner, str(owner_id)),
        "units": unit_rows(db, svc.owner_unit_rows(db, owner_id)),
        "summary": svc.summary_of(svc.latest_snapshot(db)),
    })


# ---- policies ---------------------------------------------------------------
def _policy_out(
    p: ConsentPolicy, approver_email: str | None = None, created: dict | None = None
) -> dict:
    created = created or {}
    return {
        "id": p.id,
        "version": p.version,
        "rule_set": p.rule_set,
        "approved": p.approved,
        "approved_by": p.approved_by,
        "approved_by_email": approver_email,
        "approved_at": p.approved_at,
        # exact "num/den" strings plus the integer parts (never a rounded decimal)
        "target_ratio": _frac_text(p.target_fraction),
        "target_num": p.target_num,
        "target_den": p.target_den,
        "target_op": p.target_op,
        # (0017) optional interim (1차) 건물 target; target_* above is the final (2차) one
        "interim_target_ratio": _frac_text(p.interim_target_fraction),
        "interim_target_num": p.interim_target_num,
        "interim_target_den": p.interim_target_den,
        "joint_rep_threshold": _frac_text(p.joint_fraction),
        "joint_num": p.joint_num,
        "joint_den": p.joint_den,
        "area_requirement_applies": p.area_requirement_applies,
        # (0012) 토지 동의율 target (owner count) + the co-owner switch; null = no land target
        "land_target_ratio": _frac_text(p.land_target_fraction),
        "land_target_num": p.land_target_num,
        "land_target_den": p.land_target_den,
        "land_target_op": p.land_target_op,
        "land_count_each_coowner": p.land_count_each_coowner,
        # (0013) False = 토지 동의율 counts only parcels without a building (default)
        "land_include_building_lots": p.land_include_building_lots,
        # (0014) True = 국·공유지 소유자 (kind PUBLIC) excluded from both rates (user decision)
        "exclude_public_owners": p.exclude_public_owners,
        "law_refs": p.law_refs,
        "created_at": p.created_at,
        # from the policy.create audit row (no extra column): who made the version and why
        "created_by_email": created.get("email"),
        "change_reason": created.get("reason"),
        "based_on_version": created.get("based_on"),
    }


def _creation_info(db: Session, versions: list[int]) -> dict[int, dict]:
    """version -> {email, reason, based_on} read from the policy.create audit rows."""
    if not versions:
        return {}
    rows = db.execute(
        select(AuditLog.target, AuditLog.actor_id, AuditLog.detail)
        .where(AuditLog.action == "policy.create",
               AuditLog.target.in_([f"policy:{v}" for v in versions]))
    ).all()
    emails = _emails(db, {a for _, a, _ in rows})
    out: dict[int, dict] = {}
    for target, actor, detail in rows:
        d = detail if isinstance(detail, dict) else {}
        out[int(target.split(":", 1)[1])] = {
            "email": emails.get(actor),
            "reason": d.get("reason") if isinstance(d.get("reason"), str) else None,
            "based_on": d.get("based_on") if isinstance(d.get("based_on"), int) else None,
        }
    return out


@router.get("/policies")
def list_policies(_: User = Depends(READ), db: Session = Depends(get_session)):
    rows = db.scalars(select(ConsentPolicy).order_by(ConsentPolicy.version.desc())).all()
    active = svc.current_policy(db)
    who = _emails(db, {p.approved_by for p in rows})
    made = _creation_info(db, [p.version for p in rows])
    return _json({
        "active": {**svc.policy_json(active), "provisional": not active.approved},
        "items": [_policy_out(p, who.get(p.approved_by), made.get(p.version)) for p in rows],
    })


def _emails(db: Session, ids: set) -> dict:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.email).where(User.id.in_(ids))).all())


def _land(body: PolicyIn) -> dict:
    f: Fraction | None = body.land_target_ratio
    return {
        "land_target_num": None if f is None else f.numerator,
        "land_target_den": None if f is None else f.denominator,
        "land_target_op": None if f is None else body.land_target_op,
        "land_count_each_coowner": body.land_count_each_coowner,
        "land_include_building_lots": body.land_include_building_lots,
        "exclude_public_owners": body.exclude_public_owners,
    }


@router.put("/policies", status_code=201)
def put_policy(
    body: PolicyIn, actor: User = Depends(POLICY_WRITE), db: Session = Depends(get_session)
):
    """Every PUT creates a new immutable version; only SUPER_ADMIN may approve."""
    if body.approved and actor.role != Role.SUPER_ADMIN.value:
        raise HTTPException(status_code=403, detail="forbidden")
    if body.approved and body.area_requirement_applies:
        raise HTTPException(status_code=422, detail=svc.AREA_RULE_NOT_IMPLEMENTED)
    try:
        svc.acquire_lock(db)  # serialise version allocation
        latest = db.scalar(select(func.max(ConsentPolicy.version))) or 0
        if body.expected_latest_version is not None and body.expected_latest_version != latest:
            # someone else saved a version since this form was opened (concurrent edit)
            raise HTTPException(status_code=409, detail="policy changed")
        if body.based_on_version is not None and body.based_on_version > latest:
            raise HTTPException(status_code=422, detail="policy not found")
        version = latest + 1
        p = ConsentPolicy(
            version=version,
            approved=body.approved,
            approved_by=actor.id if body.approved else None,
            approved_at=datetime.now(UTC) if body.approved else None,
            target_num=None if body.target_ratio is None else body.target_ratio.numerator,
            target_den=None if body.target_ratio is None else body.target_ratio.denominator,
            target_op=body.target_op,
            interim_target_num=(None if body.interim_target_ratio is None
                                else body.interim_target_ratio.numerator),
            interim_target_den=(None if body.interim_target_ratio is None
                                else body.interim_target_ratio.denominator),
            joint_num=body.joint_rep_threshold.numerator,
            joint_den=body.joint_rep_threshold.denominator,
            area_requirement_applies=body.area_requirement_applies,
            law_refs=[r.model_dump() if isinstance(r, LawRef) else r for r in body.law_refs],
            **_land(body),
        )
        db.add(p)
        db.flush()
        detail: dict = {"version": version, "approved": body.approved}
        if body.change_reason is not None:  # user-typed reason: the only free text kept here
            detail["reason"] = body.change_reason
        if body.based_on_version is not None:
            detail["based_on"] = body.based_on_version
        write_audit(db, actor.id, "policy.create", f"policy:{version}", detail)
        if body.approved:  # a draft is not a calculation input
            hooks.after_data_change(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    made = {"email": actor.email, "reason": body.change_reason, "based_on": body.based_on_version}
    return _json(_policy_out(p, actor.email if body.approved else None, made), 201)


@router.post("/policies/{version}/approve")
def approve_policy(
    version: int,
    actor: User = Depends(require_role(Role.SUPER_ADMIN)),
    db: Session = Depends(get_session),
):
    """Approve an existing draft as-is (its parameters never change). Refused when
    the draft has no (building) target_ratio, is already approved, or a newer version is
    already approved (the newest approved version is the effective one). A draft WITHOUT a land
    target may be approved: the 토지 rate then has no target and stays provisional."""
    try:
        svc.acquire_lock(db)
        p = db.scalar(
            select(ConsentPolicy).where(ConsentPolicy.version == version).with_for_update()
        )
        if p is None:
            raise HTTPException(status_code=404, detail="policy not found")
        if p.approved:
            raise HTTPException(status_code=409, detail="policy already approved")
        if p.target_fraction is None:
            raise HTTPException(status_code=422, detail="an approved policy requires target_ratio")
        if p.area_requirement_applies:  # the area rule is a Phase-2 gap (spec 7)
            raise HTTPException(status_code=422, detail=svc.AREA_RULE_NOT_IMPLEMENTED)
        newer = svc.latest_approved_policy_row(db)
        if newer is not None and newer.version > p.version:
            raise HTTPException(status_code=409, detail="newer policy already approved")
        p.approved = True
        p.approved_by = actor.id
        p.approved_at = datetime.now(UTC)
        db.flush()
        write_audit(db, actor.id, "policy.approve", f"policy:{version}", {"version": version})
        hooks.after_data_change(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _json(_policy_out(p, actor.email))
