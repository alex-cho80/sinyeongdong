"""Import preview / approve / rollback endpoints.

Responses carry batch summaries only: never cell values, never owner contact — except the
owner_roster row table (item U), which shows owner names masked unless ADMIN / SUPER_ADMIN.
"""
import json
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ImportBatch, User
from app.schemas.admin import Strict
from app.security.rbac import Role, require_role
from app.services import export_service as exports
from app.services import import_service as svc
from app.services import roster_import as roster

router = APIRouter(prefix="/api/admin/imports", tags=["admin-imports"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
WRITE = require_role(Role.ADMIN, Role.DATA_ENTRY, Role.SUPER_ADMIN)
APPROVE = require_role(Role.ADMIN, Role.SUPER_ADMIN)
_ADMIN_ROLES = {Role.ADMIN.value, Role.SUPER_ADMIN.value}


class ApproveIn(Strict):
    skip_error_rows: bool = False


class RollbackIn(Strict):
    force_partial: bool = False


def _parse_column_map(raw: str | None) -> dict[str, str] | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail="column_map must be valid JSON") from None
    if (
        not isinstance(value, dict) or len(value) > svc.MAX_COLS
        or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
    ):
        raise HTTPException(
            status_code=422, detail="column_map must be an object of header -> column name")
    return value


async def _read_limited(file: UploadFile) -> bytes:
    """Read in chunks; never trust Content-Length."""
    buf = bytearray()
    while chunk := await file.read(64 * 1024):
        buf += chunk
        if len(buf) > svc.MAX_BYTES:
            raise HTTPException(status_code=413, detail="file too large (max 5 MB)")
    return bytes(buf)


@router.post("", status_code=201)
async def create_import(
    file: UploadFile = File(...),
    kind: str = Form(...),
    column_map: str | None = Form(default=None),
    district_id: uuid.UUID | None = Form(default=None),
    parcel_list_source: str | None = Form(default=None, max_length=2000),
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    if kind not in svc.KINDS:
        raise HTTPException(status_code=422, detail="unknown kind")
    if kind == "consents" and actor.role not in _ADMIN_ROLES:
        raise HTTPException(status_code=403, detail="forbidden")
    cmap = _parse_column_map(column_map)
    data = await _read_limited(file)
    filename = file.filename

    def work():
        try:
            batch = svc.create_preview(
                db, actor, kind, filename, data, cmap, can_contact=actor.role in _ADMIN_ROLES,
                district_id=district_id, parcel_list_source=parcel_list_source)
            db.commit()
            return svc.batch_out(batch)
        except BaseException:
            db.rollback()
            raise

    try:
        return await run_in_threadpool(work)
    except svc.ImportRejected as e:
        raise HTTPException(status_code=e.status, detail=e.message) from None


@router.get("")
def list_imports(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    svc.purge_expired(db)
    total = db.scalar(select(func.count()).select_from(ImportBatch)) or 0
    rows = db.scalars(
        select(ImportBatch).order_by(ImportBatch.created_at.desc(), ImportBatch.id)
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {"items": [svc.batch_out(b, brief=True) for b in rows], "total": total}


def _get(db: Session, batch_id: uuid.UUID) -> ImportBatch:
    b = db.get(ImportBatch, batch_id)
    if b is None:
        raise HTTPException(status_code=404, detail="import not found")
    return b


@router.get("/{batch_id}")
def get_import(batch_id: uuid.UUID, _: User = Depends(READ), db: Session = Depends(get_session)):
    svc.purge_expired(db)
    return svc.batch_out(_get(db, batch_id))


@router.get("/{batch_id}/errors.csv")
def errors_csv(batch_id: uuid.UUID, _: User = Depends(READ), db: Session = Depends(get_session)):
    b = _get(db, batch_id)
    spool, _n = exports.write_csv(["row", "field", "message"], svc.error_rows_for_csv(b))
    size = spool.seek(0, 2)
    spool.seek(0)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        exports.stream_file(spool),
        media_type=exports.CSV_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="import-errors-{stamp}.csv"',
            "Content-Length": str(size),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


def _conflict(e: svc.ImportConflict) -> HTTPException:
    if e.message in ("preview_expired", "rollback_conflict"):
        return HTTPException(status_code=409, detail=e.message)
    return HTTPException(status_code=409, detail={"message": e.message, **e.extra})


@router.post("/{batch_id}/approve")
def approve_import(
    batch_id: uuid.UUID,
    body: ApproveIn = ApproveIn(),
    actor: User = Depends(APPROVE),
    db: Session = Depends(get_session),
):
    try:
        batch = svc.approve_batch(db, batch_id, actor, body.skip_error_rows)
    except svc.ImportNotFound:
        raise HTTPException(status_code=404, detail="import not found") from None
    except svc.ImportConflict as e:
        raise _conflict(e) from None
    return svc.batch_out(batch)


@router.post("/{batch_id}/discard")
def discard_import(
    batch_id: uuid.UUID, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    try:
        batch = svc.discard_batch(db, batch_id, actor)
    except svc.ImportNotFound:
        raise HTTPException(status_code=404, detail="import not found") from None
    except svc.ImportForbidden:
        raise HTTPException(status_code=403, detail="forbidden") from None
    except svc.ImportConflict as e:
        raise _conflict(e) from None
    return svc.batch_out(batch)


class RosterRowDecision(Strict):
    asset: str | None = Field(default=None, max_length=80)
    action: Literal["apply", "skip"] | None = None
    stand_in: bool | None = None


class RosterDecisionsIn(Strict):
    """(item U) owner_roster choices. ``rows``: row number -> decision (null clears it);
    ``groups``: owner group key -> "new" or an existing owner id (null clears it)."""

    rows: dict[str, RosterRowDecision | None] = Field(default_factory=dict, max_length=5000)
    groups: dict[str, str | None] = Field(default_factory=dict, max_length=5000)


@router.get("/{batch_id}/roster-rows")
def roster_rows(
    batch_id: uuid.UUID,
    filter: Literal["all", "review", "ok"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(READ),
    db: Session = Depends(get_session),
):
    """Per-row table of an owner_roster PREVIEW: match status, candidates (asset labels), the
    planned action and choices. Owner names are masked unless ADMIN / SUPER_ADMIN; never
    contact. After approve / discard / expiry the row data is gone (empty list)."""
    b = _get(db, batch_id)
    if b.kind != "owner_roster":
        raise HTTPException(status_code=422, detail="not an owner_roster import")
    entries = b.parsed_rows if b.status.value == "PREVIEW" else []
    return roster.rows_view(db, entries or [], show_names=user.role in _ADMIN_ROLES,
                            flt=filter, page=page, page_size=page_size)


@router.post("/{batch_id}/roster-decisions")
def roster_decisions(
    batch_id: uuid.UUID,
    body: RosterDecisionsIn,
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    for k, v in body.groups.items():
        if len(k) > 32 or (v is not None and v != "new" and not _is_uuid(v)):
            raise HTTPException(status_code=422, detail="invalid group decision")
    for k in body.rows:
        if not k.isdigit():
            raise HTTPException(status_code=422, detail="invalid row number")
    payload = {
        "rows": {k: (v.model_dump(exclude_none=True) if v is not None else None)
                 for k, v in body.rows.items()},
        "groups": body.groups,
    }
    try:
        batch = svc.update_roster_decisions(db, batch_id, actor, payload)
    except svc.ImportNotFound:
        raise HTTPException(status_code=404, detail="import not found") from None
    except svc.ImportForbidden:
        raise HTTPException(status_code=403, detail="forbidden") from None
    except svc.ImportConflict as e:
        raise _conflict(e) from None
    return svc.batch_out(batch)


def _is_uuid(v: str) -> bool:
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


@router.post("/{batch_id}/rollback")
def rollback_import(
    batch_id: uuid.UUID,
    body: RollbackIn = RollbackIn(),
    actor: User = Depends(APPROVE),
    db: Session = Depends(get_session),
):
    try:
        batch, report = svc.rollback_batch(db, batch_id, actor, body.force_partial)
    except svc.ImportNotFound:
        raise HTTPException(status_code=404, detail="import not found") from None
    except svc.ImportConflict as e:
        raise _conflict(e) from None
    return {**svc.batch_out(batch), "rollback": report}
