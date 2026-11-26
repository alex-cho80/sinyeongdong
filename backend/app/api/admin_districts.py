"""District management.

The district's notice texts are free text supplied by the operator: nothing is
seeded or defaulted. ``boundary_status`` is server-managed (UNAVAILABLE at
creation, AVAILABLE once a boundary has been imported) and not client-writable.
"""
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.models import District, User
from app.schemas.admin import Strict
from app.security.rbac import Role, require_role

router = APIRouter(prefix="/api/admin/districts", tags=["admin-districts"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
WRITE = require_role(Role.ADMIN, Role.SUPER_ADMIN)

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


class DistrictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    designation_notice: str | None
    change_notice: str | None
    boundary_status: str
    created_at: datetime
    updated_at: datetime


@router.get("", response_model=list[DistrictOut])
def list_districts(_: User = Depends(READ), db: Session = Depends(get_session)):
    return db.scalars(select(District).order_by(District.created_at, District.id)).all()


@router.post("", response_model=DistrictOut, status_code=201)
def create_district(
    body: DistrictCreate, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    d = District(**body.model_dump(), boundary_status="UNAVAILABLE")
    db.add(d)
    db.flush()
    write_audit(db, actor.id, "district.create", f"district:{d.id}", {})
    db.commit()
    return d


@router.put("/{district_id}", response_model=DistrictOut)
def update_district(
    district_id: uuid.UUID,
    body: DistrictUpdate,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    d = db.get(District, district_id)
    if d is None:
        raise HTTPException(status_code=404, detail="district not found")
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(d, k, v)
    db.flush()
    write_audit(
        db, actor.id, "district.update", f"district:{d.id}", {"fields": sorted(changes)}
    )
    db.commit()
    return d
