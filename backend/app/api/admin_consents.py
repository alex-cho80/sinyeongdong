"""Admin consent and consent-policy endpoints.

Owner contact is never selected here, so it cannot leak into any response.
"""
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.engine.rates import explain_unit
from app.engine.types import Intent
from app.models import (
    AssetType,
    AuditLog,
    Building,
    BuildingParcel,
    BuildingUnit,
    ConsentHistory,
    ConsentPolicy,
    ConsentRecord,
    Owner,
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


def _row(desc: dict, unit: VoterUnitRow, rec: ConsentRecord) -> dict:
    return {
        "voter_id": unit.voter_id,
        **desc,
        "excluded": unit.excluded,
        "unit_reasons": list(unit.reasons or []),
        # expected joint_total_count (owners = persons; D4 persons-vs-shares is open)
        "owner_count": len(unit.owner_ids or []),
        "active": unit.active,
        "intent": Intent(rec.intent).value,
        "document_submitted": rec.document_submitted,
        "document_verified": rec.document_verified,
        "confirmed_on": rec.confirmed_on,
        "agreed_on": rec.agreed_on,
        "method": rec.method,
        "note": rec.note,
        "joint_agree_count": rec.joint_agree_count,
        "joint_total_count": rec.joint_total_count,
        "updated_by": rec.updated_by,
        "updated_at": rec.updated_at,
        "version": rec.version,
    }


def _rows(db: Session, pairs) -> list[dict]:
    pairs = list(pairs)
    desc = _describe(db, [u for u, _ in pairs])
    return [_row(desc[u.voter_id], u, r) for u, r in pairs]


def _json(payload, status_code: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=jsonable_encoder(payload))


def _base():
    return select(VoterUnitRow, ConsentRecord).join(
        ConsentRecord, ConsentRecord.voter_id == VoterUnitRow.voter_id
    )


# ---- consents ---------------------------------------------------------------
@router.get("/consents")
def list_consents(
    building_id: uuid.UUID | None = None,
    parcel_id: uuid.UUID | None = None,
    intent: Intent | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    stmt = _base().where(VoterUnitRow.active.is_(True))
    if intent is not None:
        stmt = stmt.where(ConsentRecord.intent == intent)
    if building_id is not None:
        keys = [svc.asset_key(AssetType.BUILDING, building_id)] + [
            svc.asset_key(AssetType.UNIT, u)
            for u in db.scalars(select(BuildingUnit.id).where(BuildingUnit.building_id == building_id))
        ]
        stmt = stmt.where(VoterUnitRow.asset_ids.has_any(array(keys)))
    if parcel_id is not None:
        b_ids = list(db.scalars(
            select(BuildingParcel.building_id).where(BuildingParcel.parcel_id == parcel_id)
        ))
        keys = [svc.asset_key(AssetType.LAND, parcel_id)]
        keys += [svc.asset_key(AssetType.BUILDING, b) for b in b_ids]
        if b_ids:
            keys += [
                svc.asset_key(AssetType.UNIT, u)
                for u in db.scalars(select(BuildingUnit.id).where(BuildingUnit.building_id.in_(b_ids)))
            ]
        stmt = stmt.where(VoterUnitRow.asset_ids.has_any(array(keys)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    pairs = db.execute(
        stmt.order_by(VoterUnitRow.voter_id).limit(page_size).offset((page - 1) * page_size)
    ).all()
    return _json({"items": _rows(db, pairs), "total": total})


@router.get("/consents/superseded")
def list_superseded(_: User = Depends(READ), db: Session = Depends(get_session)):
    """Inactive (superseded) units that still carry a non-UNKNOWN intent: re-review."""
    pairs = db.execute(
        _base()
        .where(VoterUnitRow.active.is_(False), ConsentRecord.intent != Intent.UNKNOWN)
        .order_by(VoterUnitRow.voter_id)
    ).all()
    owner_to_active = {
        o: vid
        for vid, owners in db.execute(
            select(VoterUnitRow.voter_id, VoterUnitRow.owner_ids)
            .where(VoterUnitRow.active.is_(True))
        )
        for o in owners
    }
    items = _rows(db, pairs)
    for item, (unit, _r) in zip(items, pairs, strict=True):
        item["superseded_by"] = sorted(
            {owner_to_active[o] for o in unit.owner_ids if o in owner_to_active}
        )
    return _json({"items": items, "total": len(items), "reactivated": _reactivated(db)})


def _reactivated(db: Session) -> list[dict]:
    """ACTIVE units whose latest history entry is a system reactivation and that carry a
    prior consent (intent other than UNKNOWN): the old consent came back with the unit and
    must be re-checked before it is trusted again."""
    latest = (
        select(ConsentHistory.voter_id, ConsentHistory.after,
               func.row_number().over(partition_by=ConsentHistory.voter_id,
                                      order_by=(ConsentHistory.created_at.desc(),
                                                ConsentHistory.id.desc())).label("rn"))
        .subquery()
    )
    vids = [vid for vid, after in db.execute(
        select(latest.c.voter_id, latest.c.after).where(latest.c.rn == 1))
        if isinstance(after, dict) and after.get("reactivated")]
    if not vids:
        return []
    pairs = db.execute(
        _base()
        .where(VoterUnitRow.voter_id.in_(vids), VoterUnitRow.active.is_(True),
               ConsentRecord.intent != Intent.UNKNOWN)
        .order_by(VoterUnitRow.voter_id)
    ).all()
    return _rows(db, pairs)


@router.get("/consents/{voter_id}/explain")
def explain(voter_id: str, _: User = Depends(READ), db: Session = Depends(get_session)):
    pair = db.execute(_base().where(VoterUnitRow.voter_id == voter_id)).first()
    if pair is None:
        raise HTTPException(status_code=404, detail="voter unit not found")
    unit_row, rec = pair
    unit = svc.unit_from_row(db, unit_row)
    reasons = explain_unit(unit, svc.consent_input(rec), svc.current_policy(db))
    return _json({
        "voter_id": voter_id, "active": unit_row.active, "reasons": reasons,
        "unit_reasons": list(unit_row.reasons or []),
    })


@router.put("/consents/{voter_id}")
def put_consent(
    voter_id: str,
    patch: ConsentPatch,
    actor: User = Depends(EDIT),
    db: Session = Depends(get_session),
):
    fields = set(patch.model_fields_set) - {"version"}
    if not fields:
        raise HTTPException(status_code=422, detail="no fields to update")
    if "document_verified" in fields and actor.role not in _VERIFY_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    if fields - {"document_verified"} and actor.role not in _DATA_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    try:
        rec = svc.set_consent(db, voter_id, patch, patch.version, actor.id)
        db.commit()
    except svc.StaleVersion as e:
        db.rollback()
        return _json({"detail": "stale_version", "current_version": e.current_version}, 409)
    except svc.ConsentNotFound:
        db.rollback()
        raise HTTPException(status_code=404, detail="voter unit not found") from None
    except svc.JointCountMismatch as e:
        db.rollback()
        return _json({"detail": "joint_total_count_mismatch", "expected_total": e.expected_total}, 422)
    except svc.ConsentInvalid as e:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(e)) from None
    except svc.ConsentConflict as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=e.code) from None
    except Exception:
        db.rollback()
        raise
    unit = db.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == voter_id)).one()
    row = _rows(db, [(unit, rec)])[0]
    return _json({"row": row, "summary": svc.summary_of(svc.latest_snapshot(db))})


# ---- policies ---------------------------------------------------------------
def _frac_text(f) -> str | None:
    return None if f is None else f"{f.numerator}/{f.denominator}"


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
        "joint_rep_threshold": _frac_text(p.joint_fraction),
        "joint_num": p.joint_num,
        "joint_den": p.joint_den,
        "area_requirement_applies": p.area_requirement_applies,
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
            joint_num=body.joint_rep_threshold.numerator,
            joint_den=body.joint_rep_threshold.denominator,
            area_requirement_applies=body.area_requirement_applies,
            law_refs=[r.model_dump() if isinstance(r, LawRef) else r for r in body.law_refs],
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
    the draft has no target_ratio, is already approved, or a newer version is
    already approved (the newest approved version is the effective one)."""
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
