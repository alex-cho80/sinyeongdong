"""District management.

The district's notice texts are free text supplied by the operator: nothing is
seeded or defaulted. ``boundary_status`` is server-managed (UNAVAILABLE at
creation, AVAILABLE once a boundary has been imported) and not client-writable.
"""
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.models import District, DistrictParcel, User
from app.models.assets import PARCEL_LIST_CONFIRMED, PARCEL_LIST_UNCONFIRMED
from app.schemas.admin import Strict
from app.security.rbac import Role, require_role
from app.services import hooks

router = APIRouter(prefix="/api/admin/districts", tags=["admin-districts"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
WRITE = require_role(Role.ADMIN, Role.SUPER_ADMIN)
# Recording the 구청's confirmation of the 편입 필지 목록 decides whether ANY result can be
# official: SUPER_ADMIN only.
CONFIRM = require_role(Role.SUPER_ADMIN)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Notice = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class DistrictCreate(Strict):
    name: Name
    designation_notice: Notice | None = None
    change_notice: Notice | None = None


class DistrictUpdate(Strict):
    name: Name | None = None
    designation_notice: Notice | None = None
    change_notice: Notice | None = None

    @model_validator(mode="after")
    def _name_not_null(self) -> "DistrictUpdate":
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name must not be null")
        return self


ConfirmNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
OptionalNote = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class ConfirmBody(Strict):
    """e.g. 구청 공문 번호·일자: what the confirmation is based on (required)."""
    note: ConfirmNote


class UnconfirmBody(Strict):
    note: OptionalNote | None = None


class DistrictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    designation_notice: str | None
    change_notice: str | None
    boundary_status: str
    created_at: datetime
    updated_at: datetime
    # 편입 필지 목록: source, 구청 confirmation, number of listed parcels
    parcel_list_source: str | None
    parcel_list_status: str
    parcel_list_confirmed_by: uuid.UUID | None
    parcel_list_confirmed_by_email: str | None = None
    parcel_list_confirmed_at: datetime | None
    parcel_list_confirm_note: str | None
    parcel_count: int = 0


def _parcel_count(db: Session, district_id: uuid.UUID) -> int:
    return int(db.scalar(select(func.count(DistrictParcel.id))
                         .where(DistrictParcel.district_id == district_id)) or 0)


def _out(db: Session, d: District) -> DistrictOut:
    email = (db.scalar(select(User.email).where(User.id == d.parcel_list_confirmed_by))
             if d.parcel_list_confirmed_by else None)
    return DistrictOut.model_validate(d).model_copy(update={
        "parcel_list_confirmed_by_email": email, "parcel_count": _parcel_count(db, d.id)})


def _get(db: Session, district_id: uuid.UUID, lock: bool = False) -> District:
    stmt = select(District).where(District.id == district_id)
    if lock:
        stmt = stmt.with_for_update()
    d = db.scalar(stmt)
    if d is None:
        raise HTTPException(status_code=404, detail="district not found")
    return d


@router.get("", response_model=list[DistrictOut])
def list_districts(_: User = Depends(READ), db: Session = Depends(get_session)):
    rows = db.scalars(select(District).order_by(District.created_at, District.id)).all()
    return [_out(db, d) for d in rows]


@router.post("", response_model=DistrictOut, status_code=201)
def create_district(
    body: DistrictCreate, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    d = District(**body.model_dump(), boundary_status="UNAVAILABLE")
    db.add(d)
    db.flush()
    write_audit(db, actor.id, "district.create", f"district:{d.id}", {})
    db.commit()
    return _out(db, d)


@router.put("/{district_id}", response_model=DistrictOut)
def update_district(
    district_id: uuid.UUID,
    body: DistrictUpdate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    d = _get(db, district_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(d, k, v)
    db.flush()
    write_audit(
        db, actor.id, "district.update", f"district:{d.id}", {"fields": sorted(changes)}
    )
    db.commit()
    return _out(db, d)


# ---- 편입 필지 목록: 구청 confirmation ---------------------------------------------------------
@router.put("/{district_id}/parcel-list/confirm", response_model=DistrictOut)
def confirm_parcel_list(
    district_id: uuid.UUID,
    body: ConfirmBody,
    actor: User = Depends(CONFIRM),
    db: Session = Depends(get_session),
):
    """Record that the 구청 confirmed THIS list (note = 문서번호/일자). Without it the result
    stays provisional (OFFICIAL_LIST_UNCONFIRMED). A later list import resets it."""
    try:
        d = _get(db, district_id, lock=True)
        n = _parcel_count(db, d.id)
        if n == 0:
            raise HTTPException(status_code=409, detail="parcel_list_empty")
        if d.parcel_list_status == PARCEL_LIST_CONFIRMED:
            raise HTTPException(status_code=409, detail="parcel_list_already_confirmed")
        d.parcel_list_status = PARCEL_LIST_CONFIRMED
        d.parcel_list_confirmed_by = actor.id
        d.parcel_list_confirmed_at = datetime.now(UTC)
        d.parcel_list_confirm_note = body.note
        db.flush()
        write_audit(db, actor.id, "district.parcel_list.confirm", f"district:{d.id}",
                    {"note": body.note, "parcel_count": n, "source": d.parcel_list_source})
        hooks.after_data_change(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _out(db, d)


@router.put("/{district_id}/parcel-list/unconfirm", response_model=DistrictOut)
def unconfirm_parcel_list(
    district_id: uuid.UUID,
    body: UnconfirmBody,
    actor: User = Depends(CONFIRM),
    db: Session = Depends(get_session),
):
    try:
        d = _get(db, district_id, lock=True)
        if d.parcel_list_status != PARCEL_LIST_CONFIRMED:
            raise HTTPException(status_code=409, detail="parcel_list_not_confirmed")
        before = {"confirmed_at": d.parcel_list_confirmed_at.isoformat()
                  if d.parcel_list_confirmed_at else None,
                  "confirm_note": d.parcel_list_confirm_note}
        d.parcel_list_status = PARCEL_LIST_UNCONFIRMED
        d.parcel_list_confirmed_by = None
        d.parcel_list_confirmed_at = None
        d.parcel_list_confirm_note = None
        db.flush()
        write_audit(db, actor.id, "district.parcel_list.unconfirm", f"district:{d.id}",
                    {"note": body.note, "before": before})
        hooks.after_data_change(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _out(db, d)
