"""Change history readers: consent changes and ownership changes (read roles).

Actors are shown by email, never by user id. Consent history never carries owner
names, notes or contact; ownership history shows the owner's display name (the
same visibility as the owners list) and never contact.
"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import false, or_, select
from sqlalchemy.orm import Session

from app.api._history_common import date_range, emails, user_id_by_email
from app.api._listing import paginate
from app.db import get_session
from app.engine.types import Intent
from app.models import AssetType, ConsentHistory, Owner, OwnershipHistory, User
from app.security.rbac import Role, require_role
from app.services.data_checks import asset_labels

router = APIRouter(prefix="/api/admin/history", tags=["admin-history"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)

_CONSENT_FIELDS = ("intent", "document_submitted", "document_verified", "confirmed_on", "method", "version")


def _consent_state(state: dict | None) -> dict | None:
    if state is None:
        return None
    return {k: state.get(k) for k in _CONSENT_FIELDS}


def _actor_filter(db: Session, column, email: str | None):
    if not email:
        return None
    uid = user_id_by_email(db, email)
    return false() if uid is None else column == uid


@router.get("/consents")
def consent_history(
    voter_id: str | None = Query(default=None, max_length=64),
    owner_id: uuid.UUID | None = None,
    intent: Intent | None = None,
    changed_by: str | None = Query(default=None, max_length=320),
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    stmt = select(ConsentHistory)
    if voter_id:
        stmt = stmt.where(ConsentHistory.voter_id == voter_id)
    if owner_id is not None:  # (0012) per-owner consent history
        stmt = stmt.where(ConsentHistory.owner_id == owner_id)
    if intent is not None:
        stmt = stmt.where(ConsentHistory.after["intent"].astext == intent.value)
    if (cond := _actor_filter(db, ConsentHistory.changed_by, changed_by)) is not None:
        stmt = stmt.where(cond)
    for c in date_range(ConsentHistory.changed_at, date_from, date_to):
        stmt = stmt.where(c)
    rows, total = paginate(
        db, stmt, id_col=ConsentHistory.id, sortable={}, sort=None,
        default_sort=ConsentHistory.changed_at.desc(), page=page, page_size=page_size,
    )
    who = emails(db, {r.changed_by for r in rows})
    items = []
    for r in rows:
        after = r.after or {}
        items.append({
            "id": str(r.id),
            # (0012) owner_id: a per-owner consent row; voter_id alone: a legacy unit row; both:
            # the 0012 migration copy of a legacy record to the owner
            "voter_id": r.voter_id,
            "owner_id": str(r.owner_id) if r.owner_id else None,
            "migrated_from": after.get("migrated_from_voter_id"),
            "removed": bool(after.get("removed")),
            "changed_at": r.changed_at.isoformat(),
            "changed_by": who.get(r.changed_by),
            "before": _consent_state(r.before),
            "after": _consent_state(r.after),
            "superseded": bool(after.get("superseded")),
            "superseded_by": list(after.get("superseded_by") or []),
            "reactivated": bool(after.get("reactivated")),
            "verification_reset": bool(after.get("verification_reset")),
        })
    return {"items": items, "total": total}


def _ownership_state(state: dict | None, labels: dict) -> dict | None:
    if state is None:
        return None
    t = state.get("asset_type")
    try:
        key = (t, uuid.UUID(state["asset_id"]))
    except (KeyError, TypeError, ValueError):
        key = None
    num, den = state.get("share_num"), state.get("share_den")
    return {
        "asset_type": t,
        "asset_id": state.get("asset_id"),
        "asset_label": labels.get(key) if key else None,
        "share": f"{num}/{den}" if num is not None and den is not None else None,
        "verified": state.get("verified"),
    }


def _refs(*states) -> set:
    out = set()
    for s in states:
        if s and s.get("asset_type") and s.get("asset_id"):
            try:
                out.add((s["asset_type"], uuid.UUID(s["asset_id"])))
            except ValueError:
                pass
    return out


@router.get("/ownerships")
def ownership_history(
    owner_id: uuid.UUID | None = None,
    asset_type: AssetType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    stmt = select(OwnershipHistory)
    if owner_id is not None:
        stmt = stmt.where(or_(
            OwnershipHistory.before["owner_id"].astext == str(owner_id),
            OwnershipHistory.after["owner_id"].astext == str(owner_id),
        ))
    if asset_type is not None:
        stmt = stmt.where(or_(
            OwnershipHistory.before["asset_type"].astext == asset_type.value,
            OwnershipHistory.after["asset_type"].astext == asset_type.value,
        ))
    for c in date_range(OwnershipHistory.changed_at, date_from, date_to):
        stmt = stmt.where(c)
    rows, total = paginate(
        db, stmt, id_col=OwnershipHistory.id, sortable={}, sort=None,
        default_sort=OwnershipHistory.changed_at.desc(), page=page, page_size=page_size,
    )
    who = emails(db, {r.changed_by for r in rows})
    labels = asset_labels(db, set().union(*(_refs(r.before, r.after) for r in rows)) if rows else set())
    owner_ids = set()
    for r in rows:
        for s in (r.before, r.after):
            try:
                owner_ids.add(uuid.UUID((s or {}).get("owner_id") or ""))
            except ValueError:
                pass
    # Display name only (same as the owners list); contact is never selected.
    names = dict(db.execute(select(Owner.id, Owner.display_name).where(Owner.id.in_(owner_ids))).all()) \
        if owner_ids else {}
    items = []
    for r in rows:
        action = "create" if r.before is None else "delete" if r.after is None else "update"
        oid = (r.after or r.before or {}).get("owner_id")
        try:
            name = names.get(uuid.UUID(oid)) if oid else None
        except ValueError:
            name = None
        items.append({
            "id": str(r.id),
            "ownership_id": str(r.ownership_id),
            "changed_at": r.changed_at.isoformat(),
            "changed_by": who.get(r.changed_by),
            "action": action,
            "owner_id": oid,
            "owner_display_name": name,
            "before": _ownership_state(r.before, labels),
            "after": _ownership_state(r.after, labels),
        })
    return {"items": items, "total": total}
