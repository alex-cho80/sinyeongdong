"""SUPER_ADMIN-only: user management and the audit-log viewer.

Safety rules (server-side): nobody can deactivate, demote or reset themselves
here; the last active SUPER_ADMIN can never be removed; deactivation, MFA reset
and password reset revoke every session of the target user. Passwords are never
echoed and never written to the audit log.
"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, false, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api._history_common import date_range, emails, user_id_by_email
from app.api._listing import escape_like, paginate
from app.audit import sanitize_detail, write_audit
from app.db import get_session
from app.models import AuditLog, User
from app.models import Session as DbSession
from app.security.passwords import hash_password
from app.security.rbac import Role, require_role

router = APIRouter(prefix="/api/super", tags=["super"])

SUPER = require_role(Role.SUPER_ADMIN)


class CreateUser(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: Role
    password: str = Field(min_length=12, max_length=128)


class UpdateUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def _something(self) -> "UpdateUser":
        if not self.model_fields_set:
            raise ValueError("nothing to update")
        for n in ("role", "active"):
            if n in self.model_fields_set and getattr(self, n) is None:
                raise ValueError(f"{n} must not be null")
        return self


class ResetPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=12, max_length=128)


def _user_out(u: User) -> dict:
    return {
        "id": str(u.id), "email": u.email, "role": u.role, "active": u.active,
        "mfa_enrolled": u.mfa_enrolled, "created_at": u.created_at.isoformat(),
    }


def _get(db: Session, user_id: uuid.UUID) -> User:
    u = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if u is None:
        raise HTTPException(status_code=404, detail="user not found")
    return u


def _lock_super_admins(db: Session) -> None:
    db.execute(
        select(User.id)
        .where(User.role == Role.SUPER_ADMIN.value, User.active.is_(True))
        .order_by(User.id)
        .with_for_update()
    ).all()


def _revoke_sessions(db: Session, user: User) -> None:
    db.execute(delete(DbSession).where(DbSession.user_id == user.id))


def guard_last_super_admin(db: Session, target: User, *, new_role: str, new_active: bool) -> None:
    """Refuse a change that would leave no active SUPER_ADMIN (rows locked)."""
    was_super = target.role == Role.SUPER_ADMIN.value and target.active
    stays_super = new_role == Role.SUPER_ADMIN.value and new_active
    if not was_super or stays_super:
        return
    others = db.scalars(
        select(User.id)
        .where(User.role == Role.SUPER_ADMIN.value, User.active.is_(True), User.id != target.id)
        .with_for_update()
    ).all()
    if not others:
        raise HTTPException(status_code=409, detail="last super admin")


def _not_self(actor: User, target: User, detail: str) -> None:
    if actor.id == target.id:
        raise HTTPException(status_code=409, detail=detail)


# ---- users ------------------------------------------------------------------------
@router.get("/users")
def list_users(_: User = Depends(SUPER), db: Session = Depends(get_session)) -> dict:
    rows = db.scalars(select(User).order_by(User.created_at, User.email)).all()
    return {"items": [_user_out(u) for u in rows], "total": len(rows)}


@router.post("/users", status_code=201)
def create_user(
    body: CreateUser,
    actor: User = Depends(SUPER),
    db: Session = Depends(get_session),
) -> dict:
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="user already exists")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role=body.role.value,
        mfa_enrolled=False,
        active=True,
        must_change_password=True,  # the SUPER_ADMIN knows this password
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="user already exists") from None
    write_audit(db, actor.id, "user.create", str(user.id), {"email": email, "role": user.role})
    db.commit()
    return {"id": str(user.id), "email": user.email, "role": user.role}


def apply_user_update(db: Session, actor: User, user_id: uuid.UUID, body: UpdateUser) -> User:
    """Role / active change with the last-super-admin guard (caller commits).

    Lock order: every active SUPER_ADMIN row first (ORDER BY id), then the target. Two
    super admins demoting each other concurrently therefore queue on the same first row
    instead of each holding one row and waiting for the other's (deadlock -> 500)."""
    _lock_super_admins(db)
    target = _get(db, user_id)
    new_role = body.role.value if body.role is not None else target.role
    new_active = body.active if body.active is not None else target.active
    if actor.id == target.id:
        if not new_active:
            raise HTTPException(status_code=409, detail="cannot deactivate self")
        if new_role != target.role:
            raise HTTPException(status_code=409, detail="cannot demote self")
    guard_last_super_admin(db, target, new_role=new_role, new_active=new_active)
    detail = {"fields": sorted(body.model_fields_set)}
    if new_role != target.role:
        detail |= {"role_before": target.role, "role_after": new_role}
    if new_active != target.active:
        detail["active"] = new_active
    target.role = new_role
    target.active = new_active
    if not new_active:
        _revoke_sessions(db, target)
        detail["sessions_revoked"] = True
    db.flush()
    write_audit(db, actor.id, "user.update", str(target.id), detail)
    return target


@router.patch("/users/{user_id}")
def update_user(
    user_id: uuid.UUID,
    body: UpdateUser,
    actor: User = Depends(SUPER),
    db: Session = Depends(get_session),
) -> dict:
    target = apply_user_update(db, actor, user_id, body)
    db.commit()
    return _user_out(target)


@router.post("/users/{user_id}/reset-mfa")
def reset_mfa(
    user_id: uuid.UUID, actor: User = Depends(SUPER), db: Session = Depends(get_session)
) -> dict:
    target = _get(db, user_id)
    _not_self(actor, target, "cannot reset self")
    target.mfa_secret_encrypted = None
    target.mfa_enrolled = False
    _revoke_sessions(db, target)
    db.flush()
    write_audit(db, actor.id, "user.mfa_reset", str(target.id), {"sessions_revoked": True})
    db.commit()
    return {"id": str(target.id), "mfa_enrolled": False, "sessions_revoked": True}


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: uuid.UUID,
    body: ResetPassword,
    actor: User = Depends(SUPER),
    db: Session = Depends(get_session),
) -> dict:
    target = _get(db, user_id)
    _not_self(actor, target, "cannot reset self")
    target.password_hash = hash_password(body.password)
    target.must_change_password = True  # the SUPER_ADMIN knows this password
    _revoke_sessions(db, target)
    db.flush()
    write_audit(db, actor.id, "user.password_reset", str(target.id), {"sessions_revoked": True})
    db.commit()
    return {"id": str(target.id), "sessions_revoked": True}


# ---- audit logs ---------------------------------------------------------------------
@router.get("/audit-logs")
def audit_logs(
    action: str | None = Query(default=None, max_length=100),
    actor: str | None = Query(default=None, max_length=320),
    target: str | None = Query(default=None, max_length=200),
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(SUPER),
    db: Session = Depends(get_session),
) -> dict:
    """`action` and `target` are prefix filters; `actor` is an exact email."""
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{escape_like(action)}%", escape="\\"))
    if target:
        stmt = stmt.where(AuditLog.target.like(f"{escape_like(target)}%", escape="\\"))
    if actor:
        uid = user_id_by_email(db, actor)
        stmt = stmt.where(AuditLog.actor_id == uid) if uid else stmt.where(false())
    for c in date_range(AuditLog.at, date_from, date_to):
        stmt = stmt.where(c)
    rows, total = paginate(
        db, stmt, id_col=AuditLog.id, sortable={}, sort=None,
        default_sort=AuditLog.at.desc(), page=page, page_size=page_size,
    )
    who = emails(db, {r.actor_id for r in rows})
    return {
        "items": [
            {"id": str(r.id), "at": r.at.isoformat(), "actor": who.get(r.actor_id),
             "action": r.action, "target": r.target, "detail": sanitize_detail(r.detail)}
            for r in rows
        ],
        "total": total,
    }
