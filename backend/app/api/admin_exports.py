"""Audited report downloads. PDF is out of scope (deferred)."""
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.models import User
from app.security.rbac import Role, require_role
from app.services import export_service as svc

router = APIRouter(prefix="/api/admin/exports", tags=["admin-exports"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
_NAME_ROLES = {Role.ADMIN.value, Role.SUPER_ADMIN.value}


@router.get("/{report}")
def export_report(
    report: str,
    fmt: Literal["xlsx", "csv"] = Query(default="csv", alias="format"),
    actor: User = Depends(READ),
    db: Session = Depends(get_session),
):
    if report not in svc.REPORTS:
        raise HTTPException(status_code=404, detail="unknown report")
    if report in svc.NAME_REPORTS and actor.role not in _NAME_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    try:
        spool, rows = svc.build_export(db, report, fmt)
    except Exception:
        db.rollback()
        raise
    try:
        write_audit(db, actor.id, "export", f"export:{report}",
                    {"report": report, "format": fmt, "rows": rows})
        db.commit()
    except Exception:
        spool.close()
        db.rollback()
        raise
    size = spool.seek(0, 2)
    spool.seek(0)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        svc.stream_file(spool),
        media_type=svc.CSV_MIME if fmt == "csv" else svc.XLSX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{report}-{stamp}.{fmt}"',
            "Content-Length": str(size),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
