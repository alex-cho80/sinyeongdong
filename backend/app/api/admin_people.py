import json
import uuid

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api._listing import paginate, search_clause
from app.audit import write_audit
from app.db import get_session
from app.engine.types import OwnerKind
from app.models import (
    AssetType,
    Building,
    BuildingUnit,
    Owner,
    Ownership,
    OwnershipHistory,
    Parcel,
    Source,
    User,
)
from app.schemas.admin import (
    OwnerAdminOut,
    OwnerCreate,
    OwnerOut,
    OwnershipCreate,
    OwnershipOut,
    OwnershipUpdate,
    OwnerUpdate,
    WHEREABOUTS_NOTE_REQUIRED,
    WHEREABOUTS_ROLES,
)
from app.security import crypto
from app.security.rbac import Role, require_role
from app.services import hooks
from app.services.land_share import add_land_shares

router = APIRouter(prefix="/api/admin/people", tags=["admin-people"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
WRITE = require_role(Role.ADMIN, Role.DATA_ENTRY, Role.SUPER_ADMIN)
_CONTACT_ROLES = {Role.ADMIN.value, Role.SUPER_ADMIN.value}

OWNER_SORT = {
    "display_name": Owner.display_name,
    "kind": Owner.kind,
    "agency_id": Owner.agency_id,
    "created_at": Owner.created_at,
}
_ASSET_MODEL = {
    AssetType.LAND: Parcel,
    AssetType.BUILDING: Building,
    AssetType.UNIT: BuildingUnit,
}


def _can_see_contact(user: User) -> bool:
    return user.role in _CONTACT_ROLES


def _read_contact(o: Owner) -> str | None:
    """Decrypted contact, or None when absent OR unreadable. CONNECTION_ENC_KEY also encrypts
    owner contacts: after a key change without re-encryption (``python -m app.cli
    reencrypt-secrets``) the stored token no longer verifies. That must never 500 the owner
    list/detail, and the ciphertext is never returned in its place."""
    if not o.contact_encrypted:
        return None
    try:
        return crypto.decrypt(o.contact_encrypted)
    except InvalidToken:
        return None


def _contact_unreadable(o: Owner) -> bool:
    return bool(o.contact_encrypted) and _read_contact(o) is None


def _owner_payload(
    o: Owner, user: User, ownerships: list[Ownership] | None = None
) -> dict:
    """Plain dict; `contact` key exists only for ADMIN/SUPER_ADMIN (omitted otherwise)."""
    data = dict(
        id=o.id, kind=o.kind, agency_id=o.agency_id, display_name=o.display_name,
        rrn_absent_in_register=o.rrn_absent_in_register, address_mismatch=o.address_mismatch,
        whereabouts_unknown=o.whereabouts_unknown, whereabouts_note=o.whereabouts_note,
        source=o.source.value, is_provisional=o.is_provisional, created_at=o.created_at, updated_at=o.updated_at,
        ownerships=(
            None if ownerships is None
            else [OwnershipOut.model_validate(x) for x in ownerships]
        ),
    )
    if _can_see_contact(user):
        contact = _read_contact(o)
        unreadable = o.contact_encrypted is not None and contact is None
        model = OwnerAdminOut(**data, contact=contact, contact_unreadable=unreadable)
    else:
        model = OwnerOut(**data)
    return model.model_dump(mode="json", exclude=None if ownerships is not None else {"ownerships"})


def _audit_pii_view(db: Session, user: User, target: str, owners: list[Owner]) -> None:
    """Spec 11: reads of personal data are audited. One row per request (so one per LIST PAGE,
    not per owner), only when the caller may see contact AND at least one returned owner
    actually carries one. This GET therefore WRITES and commits an audit row before the body
    is sent. Fail-closed by design: if the audit insert/commit fails the request ends in a
    500 and the contacts are never returned without their audit record."""
    if _can_see_contact(user):
        unreadable = sum(1 for o in owners if _contact_unreadable(o))
        n = sum(1 for o in owners if o.contact_encrypted) - unreadable
        if n:
            write_audit(db, user.id, "owner.view_pii", target, {"owners": len(owners), "with_contact": n})
        if unreadable:
            # type + count only: never the token, never a value (key mismatch, see docs/15 §6)
            write_audit(db, user.id, "owner.contact_unreadable", target, {"owners": unreadable})
        if n or unreadable:
            db.commit()


def _json(payload, status_code: int = 200) -> Response:
    return Response(
        content=json.dumps(payload, ensure_ascii=False),
        status_code=status_code,
        media_type="application/json",
    )


def _set_contact(o: Owner, value: str | None) -> None:
    o.contact_encrypted = crypto.encrypt(value) if value else None


def _require_whereabouts_role(actor: User) -> None:
    """Setting or changing 소재불명 (excluded from the denominator) is ADMIN/SUPER_ADMIN only."""
    if actor.role not in WHEREABOUTS_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")


def _require_contact_role(actor: User) -> None:
    if not _can_see_contact(actor):
        raise HTTPException(status_code=403, detail="forbidden")


# ---- owners -----------------------------------------------------------------
@router.get("/agencies")
def list_agencies(_: User = Depends(READ), db: Session = Depends(get_session)):
    """재산관리청 names already in use (the PUBLIC owners' grouping key), for the owner dialog's
    suggestions so a repeated agency is typed identically. Names only (no owner data)."""
    names = db.scalars(select(Owner.agency_id).where(Owner.agency_id.is_not(None))
                       .distinct().order_by(Owner.agency_id))
    return {"items": [n for n in names if n]}


@router.get("/owners")
def list_owners(
    q: str | None = Query(default=None, max_length=200),
    provisional: bool | None = None,
    same_name: str | None = Query(default=None, max_length=200),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(READ),
    db: Session = Depends(get_session),
):
    stmt = select(Owner)
    if provisional is not None:  # (G) 임시 소유자 filter
        stmt = stmt.where(Owner.is_provisional.is_(provisional))
    cond = search_clause(q, [Owner.display_name, Owner.agency_id])
    if cond is not None:
        stmt = stmt.where(cond)
    key = "".join((same_name or "").split()).lower()
    if key:  # (P) '같은 사람인가요?': normalised exact name match (spaces removed, case-folded)
        from app.services.data_checks import _norm_name

        stmt = stmt.where(_norm_name() == key)
    rows, total = paginate(
        db, stmt, id_col=Owner.id, sortable=OWNER_SORT, sort=sort,
        default_sort=Owner.created_at.desc(), page=page, page_size=page_size,
    )
    payload = {"items": [_owner_payload(o, user) for o in rows], "total": total}
    _audit_pii_view(db, user, "owners:list", list(rows))
    return _json(payload)


def _get_owner(db: Session, owner_id: uuid.UUID) -> Owner:
    o = db.get(Owner, owner_id)
    if o is None:
        raise HTTPException(status_code=404, detail="owner not found")
    return o


@router.get("/owners/{owner_id}")
def get_owner(
    owner_id: uuid.UUID, user: User = Depends(READ), db: Session = Depends(get_session)
):
    o = _get_owner(db, owner_id)
    ownerships = db.scalars(
        select(Ownership)
        .where(Ownership.owner_id == o.id)
        .order_by(Ownership.created_at, Ownership.id)
    ).all()
    payload = _owner_payload(o, user, list(ownerships))
    _audit_pii_view(db, user, f"owner:{o.id}", [o])
    return _json(payload)


@router.post("/owners")
def create_owner(
    body: OwnerCreate, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    data = body.model_dump(exclude={"contact"})
    if "contact" in body.model_fields_set:
        _require_contact_role(actor)
    if body.whereabouts_unknown:
        _require_whereabouts_role(actor)
    owner = Owner(**data, source=Source.MANUAL)
    _set_contact(owner, body.contact)
    db.add(owner)
    db.flush()
    write_audit(
        db, actor.id, "owner.create", f"owner:{owner.id}",
        {"kind": owner.kind.value, "pii_set": body.contact is not None},
    )
    hooks.after_data_change(db)
    db.commit()
    return _json(_owner_payload(owner, actor), 201)


@router.put("/owners/{owner_id}")
def update_owner(
    owner_id: uuid.UUID,
    body: OwnerUpdate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    if "contact" in body.model_fields_set:
        _require_contact_role(actor)
    owner = _get_owner(db, owner_id)
    changes = body.model_dump(exclude_unset=True)
    contact_given = "contact" in changes
    contact = changes.pop("contact", None)
    kind = changes.get("kind", owner.kind)
    agency = changes["agency_id"] if "agency_id" in changes else owner.agency_id
    if kind == OwnerKind.PUBLIC and not agency:
        raise HTTPException(status_code=422, detail="agency_id is required when kind is PUBLIC")
    if "whereabouts_unknown" in changes and changes["whereabouts_unknown"] != owner.whereabouts_unknown:
        _require_whereabouts_role(actor)
    unknown = changes.get("whereabouts_unknown", owner.whereabouts_unknown)
    note = changes["whereabouts_note"] if "whereabouts_note" in changes else owner.whereabouts_note
    if unknown and not (note or "").strip():  # validated on the MERGED state
        raise HTTPException(status_code=422, detail=WHEREABOUTS_NOTE_REQUIRED)
    for k, v in changes.items():
        setattr(owner, k, v)
    if contact_given:
        _set_contact(owner, contact)
    db.flush()
    fields = sorted(changes) + (["pii"] if contact_given else [])
    write_audit(db, actor.id, "owner.update", f"owner:{owner.id}", {"fields": fields})
    hooks.after_data_change(db)
    db.commit()
    return _json(_owner_payload(owner, actor))


# ---- ownerships -------------------------------------------------------------
def _snapshot(o: Ownership) -> dict:
    return {
        "owner_id": str(o.owner_id),
        "asset_type": o.asset_type.value,
        "asset_id": str(o.asset_id),
        "share_num": o.share_num,
        "share_den": o.share_den,
        "verified": o.verified,
    }


def _history(db: Session, actor: User, ownership_id, before, after) -> None:
    db.add(
        OwnershipHistory(
            ownership_id=ownership_id, before=before, after=after, changed_by=actor.id
        )
    )


@router.post("/ownerships", response_model=OwnershipOut, status_code=201)
def create_ownership(
    body: OwnershipCreate, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    if db.get(Owner, body.owner_id) is None:
        raise HTTPException(status_code=404, detail="owner not found")
    # ownerships.asset_id has no FK, so validate the polymorphic reference here.
    if db.get(_ASSET_MODEL[body.asset_type], body.asset_id) is None:
        raise HTTPException(status_code=404, detail="asset not found")
    duplicate = db.scalar(
        select(Ownership.id).where(
            Ownership.owner_id == body.owner_id,
            Ownership.asset_type == body.asset_type,
            Ownership.asset_id == body.asset_id,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="duplicate ownership")
    ownership = Ownership(
        owner_id=body.owner_id,
        asset_type=body.asset_type,
        asset_id=body.asset_id,
        share_num=1 if body.share_num is None else body.share_num,
        share_den=1 if body.share_den is None else body.share_den,
        verified=body.verified,
        source=Source.MANUAL,
    )
    db.add(ownership)
    try:
        db.flush()
    except IntegrityError:  # lost a race with a concurrent identical insert
        db.rollback()
        raise HTTPException(status_code=409, detail="duplicate ownership") from None
    _history(db, actor, ownership.id, None, _snapshot(ownership))
    lots_added = 0
    if body.asset_type == AssetType.UNIT:
        # (0012, user decision d) a 호 owner is a 대지권 holder of the building's lot(s): an
        # UNVERIFIED LAND ownership on each in-scope lot the owner does not hold yet
        unit = db.get(BuildingUnit, body.asset_id)
        lots_added = len(add_land_shares(db, actor.id, body.owner_id, unit.building_id))
    write_audit(
        db, actor.id, "ownership.create", f"ownership:{ownership.id}",
        {"owner_id": str(body.owner_id), "asset_type": body.asset_type.value,
         "asset_id": str(body.asset_id), "lots_added": lots_added},
    )
    hooks.after_data_change(db)
    db.commit()
    return ownership


def _get_ownership(db: Session, ownership_id: uuid.UUID) -> Ownership:
    o = db.get(Ownership, ownership_id)
    if o is None:
        raise HTTPException(status_code=404, detail="ownership not found")
    return o


@router.put("/ownerships/{ownership_id}", response_model=OwnershipOut)
def update_ownership(
    ownership_id: uuid.UUID,
    body: OwnershipUpdate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    o = _get_ownership(db, ownership_id)
    before = _snapshot(o)
    changes = body.model_dump(exclude_unset=True)
    num = changes.get("share_num", o.share_num)
    den = changes.get("share_den", o.share_den)
    if den <= 0 or not (0 <= num <= den):
        raise HTTPException(status_code=422, detail="invalid share")
    for k, v in changes.items():
        setattr(o, k, v)
    db.flush()
    _history(db, actor, o.id, before, _snapshot(o))
    write_audit(db, actor.id, "ownership.update", f"ownership:{o.id}", {"fields": sorted(changes)})
    hooks.after_data_change(db)
    db.commit()
    return o


@router.delete("/ownerships/{ownership_id}", status_code=204)
def delete_ownership(
    ownership_id: uuid.UUID, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    o = _get_ownership(db, ownership_id)
    before = _snapshot(o)
    oid = o.id
    db.delete(o)
    db.flush()
    _history(db, actor, oid, before, None)
    write_audit(db, actor.id, "ownership.delete", f"ownership:{oid}", {})
    hooks.after_data_change(db)
    db.commit()
    return Response(status_code=204)
