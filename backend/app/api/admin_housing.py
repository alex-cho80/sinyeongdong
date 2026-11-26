"""Housing type review: list buildings awaiting confirmation, and confirm a type.

No owner or contact data is ever returned here.
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api._listing import paginate
from app.audit import write_audit
from app.db import get_session
from app.models import Building, BuildingParcel, HousingType, Parcel, User
from app.schemas.admin import Page
from app.security.rbac import Role, require_role
from app.services.consent_service import recalculate

router = APIRouter(prefix="/api/admin", tags=["admin-housing"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
CONFIRM = require_role(Role.ADMIN, Role.SUPER_ADMIN)

NOTE_AUDIT_MAX = 200

SORT = {
    "register_id": Building.register_id,
    "name": Building.name,
    "created_at": Building.created_at,
}


class HousingConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    housing_type: HousingType
    note: str | None = Field(default=None, max_length=2000)


class HousingRow(BaseModel):
    id: uuid.UUID
    name: str | None
    pnus: list[str]
    main_use_name: str | None
    etc_use_text: str | None
    floors: int | None
    total_floor_area_m2: float | None
    household_count: int | None
    housing_type: str
    suggested_type: str | None
    basis: str | None
    warnings: list[str]
    name_hint_villa: bool
    confirmed_at: datetime | None


def _pnus(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    out: dict[uuid.UUID, list[str]] = {i: [] for i in ids}
    if ids:
        rows = db.execute(
            select(BuildingParcel.building_id, Parcel.pnu)
            .join(Parcel, Parcel.id == BuildingParcel.parcel_id)
            .where(BuildingParcel.building_id.in_(ids))
            .order_by(Parcel.pnu)
        )
        for bid, pnu in rows:
            out[bid].append(pnu)
    return out


def _row(b: Building, pnus: list[str]) -> HousingRow:
    return HousingRow(
        id=b.id, name=b.name, pnus=pnus, main_use_name=b.main_use_name,
        etc_use_text=b.etc_use_text, floors=b.floors,
        total_floor_area_m2=(
            float(b.total_floor_area_m2) if b.total_floor_area_m2 is not None else None
        ),
        household_count=b.household_count, housing_type=b.housing_type.value,
        suggested_type=b.housing_type_suggested, basis=b.housing_type_basis,
        warnings=list(b.housing_type_warnings or []), name_hint_villa=b.name_hint_villa,
        confirmed_at=b.housing_type_confirmed_at,
    )


@router.get("/housing/unconfirmed", response_model=Page[HousingRow])
def list_unconfirmed(
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    stmt = select(Building).where(Building.housing_type_confirmed_at.is_(None))
    rows, total = paginate(
        db, stmt, id_col=Building.id, sortable=SORT, sort=sort,
        default_sort=Building.created_at.asc(), page=page, page_size=page_size,
    )
    pnus = _pnus(db, [b.id for b in rows])
    return {"items": [_row(b, pnus[b.id]) for b in rows], "total": total}


@router.put("/buildings/{building_id}/housing-type", response_model=HousingRow)
def confirm_housing_type(
    building_id: uuid.UUID,
    body: HousingConfirm,
    actor: User = Depends(CONFIRM),
    db: Session = Depends(get_session),
):
    b = db.get(Building, building_id)
    if b is None:
        raise HTTPException(status_code=404, detail="building not found")
    before = b.housing_type.value
    try:
        b.housing_type = body.housing_type
        if body.housing_type == HousingType.UNCLASSIFIED:
            b.housing_type_confirmed_by = None
            b.housing_type_confirmed_at = None
        else:
            b.housing_type_confirmed_by = actor.id
            b.housing_type_confirmed_at = datetime.now(UTC)
        db.flush()
        note = body.note or ""
        write_audit(
            db, actor.id, "building.housing_type.confirm", f"building:{b.id}",
            {
                "before": before,
                "after": body.housing_type.value,
                "note": note[:NOTE_AUDIT_MAX],
                "note_length": len(note),
            },
        )
        recalculate(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _row(b, _pnus(db, [b.id])[b.id])
