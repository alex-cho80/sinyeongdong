"""편입 필지 교차 검증 (docs/22). ADMIN / SUPER_ADMIN only.

POST /districts/{id}/run       read-only check (several hundred external calls), stores the run
GET  /districts/{id}/latest    the stored result (no external call)
GET  /runs/{id}/csv            issues (or scope=all) as CSV, audited
POST /runs/{id}/apply          the explicit correction step: exact proposal hash + backup confirmed
POST /batches/{id}/rollback    undo an applied proposal
"""
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.integrations.runner import SyncInProgressError, sync_guard
from app.models import ImportBatch, Parcel, ParcelVerificationRun, User
from app.schemas.admin import Strict
from app.security.rbac import Role, require_role
from app.services import export_service
from app.services import parcel_corrections as pc
from app.services import parcel_verification as pv
from app.services.sync_service import district_sync_lock_id

router = APIRouter(prefix="/api/admin/parcel-verification", tags=["admin-verification"])
ADMIN = require_role(Role.ADMIN, Role.SUPER_ADMIN)


def applied_lot_pnus(db: Session, run: ParcelVerificationRun) -> list[str]:
    """PNUs of the lots this run's applied proposal added to the 편입 list (from the batch's undo
    record), so the screen can show them as 추가됨. Empty when nothing was applied."""
    if run.applied_batch_id is None:
        return []
    batch = db.get(ImportBatch, run.applied_batch_id)
    ids = [uuid.UUID(x["parcel_id"]) for x in ((batch.undo or {}).get("lots") or [])] if batch else []
    if not ids:
        return []
    return sorted(db.scalars(select(Parcel.pnu).where(Parcel.id.in_(ids))).all())


def view(run: ParcelVerificationRun, db: Session) -> dict:
    """Summary + every non-CONSISTENT parcel + API_ONLY items + the proposal (no external call)."""
    return {
        "run_id": str(run.id), "district_id": str(run.district_id), "created_at": run.created_at.isoformat(),
        "via": run.via, "status": run.status, "targets": run.targets,
        "external_calls": run.external_calls, "summary": run.summary,
        "issues": [r for r in run.results if r["verdict"] != pv.CONSISTENT],
        "api_only": run.api_only, "proposal": run.proposal, "proposal_hash": run.proposal_hash,
        "applied_batch_id": str(run.applied_batch_id) if run.applied_batch_id else None,
        "applied_lots": applied_lot_pnus(db, run),
    }


def _http(e: pc.ProposalError) -> HTTPException:
    return HTTPException(status_code=e.status, detail={"code": e.code, **e.extra})


@router.post("/districts/{district_id}/run")
def run_verification(district_id: uuid.UUID, actor: User = Depends(ADMIN),
                     db: Session = Depends(get_session)):
    try:
        with sync_guard(db, district_sync_lock_id()):
            out = pv.verify_parcels(db, district_id, actor.id, via="api")
            db.commit()
    except SyncInProgressError:
        raise HTTPException(status_code=409, detail="sync_in_progress") from None
    except LookupError:
        db.rollback()
        raise HTTPException(status_code=404, detail="district_not_found") from None
    except BaseException:
        db.rollback()
        raise
    return view(db.get(ParcelVerificationRun, uuid.UUID(out["run_id"])), db)


@router.get("/districts/{district_id}/latest")
def latest(district_id: uuid.UUID, _: User = Depends(ADMIN), db: Session = Depends(get_session)):
    run = db.scalars(select(ParcelVerificationRun).where(ParcelVerificationRun.district_id == district_id)
                     .order_by(ParcelVerificationRun.created_at.desc())).first()
    if run is None:
        raise HTTPException(status_code=404, detail="no_run")
    return view(run, db)


@router.get("/runs/{run_id}/csv")
def run_csv(run_id: uuid.UUID, scope: Literal["issues", "all"] = Query(default="issues"),
            actor: User = Depends(ADMIN), db: Session = Depends(get_session)):
    run = db.get(ParcelVerificationRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    spool, n = export_service.write_csv(
        pv.CSV_HEADER, pv.csv_rows(run.results, run.api_only, issues_only=scope == "issues"))
    write_audit(db, actor.id, "export", "export:parcel_verification",
                {"report": "parcel_verification", "format": "csv", "rows": n, "scope": scope})
    db.commit()
    size = spool.seek(0, 2)
    spool.seek(0)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(export_service.stream_file(spool), media_type=export_service.CSV_MIME, headers={
        "Content-Disposition": f'attachment; filename="parcel-verification-{scope}-{stamp}.csv"',
        "Content-Length": str(size), "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


class ApplyIn(Strict):
    proposal_hash: str = Field(min_length=64, max_length=64)
    add_lots: list[str] = Field(default_factory=list, max_length=500)
    backup_confirmed: bool


@router.post("/runs/{run_id}/apply")
def apply(run_id: uuid.UUID, body: ApplyIn, actor: User = Depends(ADMIN),
          db: Session = Depends(get_session)):
    if not body.backup_confirmed:
        raise HTTPException(status_code=422, detail="backup_not_confirmed")
    try:
        with sync_guard(db, district_sync_lock_id()):
            out = pc.apply_proposal(db, run_id, body.proposal_hash, actor.id, add_lots=body.add_lots)
            db.commit()
    except SyncInProgressError:
        raise HTTPException(status_code=409, detail="sync_in_progress") from None
    except pc.ProposalError as e:
        db.rollback()
        raise _http(e) from None
    except BaseException:
        db.rollback()
        raise
    return out


@router.post("/batches/{batch_id}/rollback")
def rollback(batch_id: uuid.UUID, actor: User = Depends(ADMIN), db: Session = Depends(get_session)):
    try:
        with sync_guard(db, district_sync_lock_id()):
            out = pc.rollback_apply(db, batch_id, actor.id)
            db.commit()
    except SyncInProgressError:
        raise HTTPException(status_code=409, detail="sync_in_progress") from None
    except pc.ProposalError as e:
        db.rollback()
        raise _http(e) from None
    except BaseException:
        db.rollback()
        raise
    return out
