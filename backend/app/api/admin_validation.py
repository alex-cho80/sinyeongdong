"""데이터 검증: gap summary and drill-down lists (read roles, never contact)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User
from app.security.rbac import Role, require_role
from app.services import data_checks

router = APIRouter(prefix="/api/admin/validation", tags=["admin-validation"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)


@router.get("/summary")
def validation_summary(_: User = Depends(READ), db: Session = Depends(get_session)) -> dict:
    """`count` is null (and `available` false) when a check does not apply yet,
    e.g. no boundary or no official parcel list: unknown is never shown as 0."""
    return {"items": data_checks.summary(db)}


@router.get("/{check}")
def validation_list(
    check: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
) -> dict:
    if check not in data_checks.CHECKS:
        raise HTTPException(status_code=404, detail="unknown check")
    return data_checks.list_rows(db, check, page, page_size)
