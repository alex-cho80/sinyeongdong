"""GIS endpoints (feature-flagged by FEATURE_MAP; everything is ADMIN-area, never public).

Responses never carry owner contact or voter-identifying data in map properties;
geometry content is never logged or echoed in errors.
"""
import json
import math
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import StringConstraints, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.models import DistrictBoundary, Parcel, User
from app.schemas.admin import Strict
from app.security.rbac import Role, require_role
from app.services import gis_service as gis
from app.services import hooks

MAX_LIMIT = 20_000


def _feature_enabled() -> None:
    if not get_settings().feature_map:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(
    prefix="/api/admin/gis", tags=["admin-gis"], dependencies=[Depends(_feature_enabled)]
)

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
WRITE = require_role(Role.ADMIN, Role.SUPER_ADMIN)


def _http(e: gis.GisError) -> HTTPException:
    detail: dict = {"code": e.code}
    if e.reason:
        detail["reason"] = e.reason
    if isinstance(e, gis.InvalidFeatures):
        detail.update(invalid_count=e.count, errors=e.errors)
    return HTTPException(status_code=e.status, detail=detail)


def _reject_constant(_):
    raise ValueError("non-finite number")


async def _read_json(request: Request) -> object:
    """Stream the body with a hard cap (never trust Content-Length), then parse."""
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > gis.MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="request body too large (max 10 MB)")
    try:
        return json.loads(bytes(buf), parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise HTTPException(status_code=422, detail={"code": "invalid_json"}) from None


def _model(cls, data):
    try:
        return cls.model_validate(data)
    except ValidationError as e:
        # Locations only: never echo values (they may be large geometry).
        raise HTTPException(
            status_code=422,
            detail=[{"loc": list(x["loc"]), "msg": x["msg"]} for x in e.errors()],
        ) from None


Version = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
SourceDoc = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class BoundaryIn(Strict):
    district_id: uuid.UUID | None = None
    geojson: dict
    source_doc: SourceDoc
    version: Version
    declared_epsg: int | None = None


class ParcelsIn(Strict):
    geojson: dict
    declared_epsg: int | None = None
    skip_invalid: bool = False


class IdentifyIn(Strict):
    district_id: uuid.UUID | None = None
    apply_areas: bool = False


# ---- writes --------------------------------------------------------------------------------
@router.post("/boundary", status_code=201)
async def import_boundary(
    request: Request, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    body = _model(BoundaryIn, await _read_json(request))

    def work():
        try:
            d = gis.require_district(db, body.district_id)
            row = gis.import_boundary(
                db, d.id, body.geojson, body.source_doc, body.version,
                declared_epsg=body.declared_epsg, actor_id=actor.id)
            out = {
                "id": str(row.id), "district_id": str(d.id), "version": row.version,
                "version_label": row.version_label, "boundary_status": d.boundary_status,
            }
            db.commit()
            return out
        except BaseException:
            db.rollback()
            raise

    try:
        return await run_in_threadpool(work)
    except gis.GisError as e:
        raise _http(e) from None


@router.post("/parcels-geojson")
async def import_parcel_polygons(
    request: Request, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    body = _model(ParcelsIn, await _read_json(request))

    def work():
        try:
            out = gis.import_parcel_geometries(
                db, body.geojson, body.declared_epsg, body.skip_invalid, actor_id=actor.id)
            hooks.after_data_change(db)  # geometry only today; keeps every write uniform
            db.commit()
            return out
        except BaseException:
            db.rollback()
            raise

    try:
        return await run_in_threadpool(work)
    except gis.GisError as e:
        raise _http(e) from None


@router.post("/identify")
def identify(
    body: IdentifyIn, actor: User = Depends(WRITE), db: Session = Depends(get_session)
):
    try:
        d = gis.require_district(db, body.district_id)
        overlaps = gis.identify_parcels(db, d.id)
        out = {
            "district_id": str(d.id),
            "boundary_version": gis.latest_boundary(db, d.id).version_label,
            "overlaps": [
                {
                    "parcel_id": str(o.parcel_id), "pnu": o.pnu,
                    "parcel_area_m2": str(o.parcel_area_m2),
                    "included_area_m2": str(o.included_area_m2), "partial": o.partial,
                }
                for o in overlaps
            ],
            **gis.compare_with_official(db, d.id, overlaps),
            "areas_applied": None,
        }
        if body.apply_areas:
            out["areas_applied"] = gis.apply_areas(db, d.id, overlaps, actor.id)
            hooks.after_data_change(db)
            db.commit()
        return out
    except gis.GisError as e:
        db.rollback()
        raise _http(e) from None
    except BaseException:
        db.rollback()
        raise


# ---- reads -----------------------------------------------------------------------------------
@router.get("/status")
def status(
    district_id: uuid.UUID | None = None,
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    try:
        d = gis.resolve_district(db, district_id)
    except gis.GisError as e:
        raise _http(e) from None
    if d is None:
        n = db.scalar(
            select(func.count()).select_from(Parcel).where(Parcel.geom.is_not(None))) or 0
        return {
            "boundary": "UNAVAILABLE", "boundary_version": None,
            "parcels_with_geometry": n, "official_parcels": 0, "spatial_matched": 0,
        }
    return gis.status_counts(db, d.id)


def _parse_bbox(raw: str | None) -> tuple[float, float, float, float] | None:
    if raw is None:
        return None
    parts = raw.split(",")
    if len(parts) != 4:
        raise HTTPException(status_code=422, detail={"code": "invalid_bbox"})
    try:
        vals = tuple(float(p) for p in parts)
    except ValueError:
        raise HTTPException(status_code=422, detail={"code": "invalid_bbox"}) from None
    minx, miny, maxx, maxy = vals
    if not all(math.isfinite(v) for v in vals) or minx >= maxx or miny >= maxy:
        raise HTTPException(status_code=422, detail={"code": "invalid_bbox"})
    return minx, miny, maxx, maxy


@router.get("/parcels.geojson")
def parcels_geojson(
    district_id: uuid.UUID | None = None,
    bbox: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=MAX_LIMIT, ge=1, le=MAX_LIMIT),
    simplify: float | None = Query(default=None, gt=0, le=0.01),
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    box = _parse_bbox(bbox)
    try:
        d = gis.resolve_district(db, district_id)
    except gis.GisError as e:
        raise _http(e) from None
    fc = gis.parcels_feature_collection(
        db, d.id if d is not None else None, box, limit, simplify)
    return JSONResponse(fc, headers={"Cache-Control": "no-store"})


@router.get("/boundary.geojson")
def boundary_geojson(
    district_id: uuid.UUID | None = None,
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    """The LATEST imported boundary as-is (never buffered or synthesised), or 404."""
    try:
        d = gis.resolve_district(db, district_id)
    except gis.GisError as e:
        raise _http(e) from None
    b = gis.latest_boundary(db, d.id) if d is not None else None
    if b is None:
        raise HTTPException(status_code=404, detail="boundary_unavailable")
    gj = db.scalar(select(func.ST_AsGeoJSON(DistrictBoundary.geom, 7)).where(
        DistrictBoundary.id == b.id))
    feature = {
        "type": "Feature", "geometry": json.loads(gj),
        "properties": {"version": b.version, "version_label": b.version_label,
                       "source_doc": b.source_doc},
    }
    return JSONResponse(feature, headers={"Cache-Control": "no-store"})


@router.get("/parcels/{pnu}")
def parcel_detail(
    pnu: Annotated[str, Path(pattern=r"^\d{19}$")],
    district_id: uuid.UUID | None = None,
    _: User = Depends(READ),
    db: Session = Depends(get_session),
):
    try:
        d = gis.resolve_district(db, district_id)
    except gis.GisError as e:
        raise _http(e) from None
    out = gis.parcel_detail(db, pnu, d.id if d is not None else None)
    if out is None:
        raise HTTPException(status_code=404, detail="parcel not found")
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.post("/fetch-parcel-shapes/{district_id}")
def fetch_parcel_shapes_endpoint(
    district_id: uuid.UUID,
    apply: bool = Query(default=False),
    actor: User = Depends(WRITE),
    db: Session = Depends(get_session),
):
    """Polygons of the district's 편입 필지 from the V-World 2D 데이터 API (LAND_REGISTER connection,
    tested OK). Dry run unless ``apply=true``. Never touches the official boundary. Audited
    with counts only. Same lock as the district sync."""
    from app.integrations.runner import SyncInProgressError, sync_guard
    from app.services.parcel_shapes import fetch_parcel_shapes
    from app.services.sync_service import district_sync_lock_id

    try:
        with sync_guard(db, district_sync_lock_id()):
            rep = fetch_parcel_shapes(db, district_id, actor.id, dry_run=not apply)
            db.commit()
    except SyncInProgressError:
        raise HTTPException(status_code=409, detail="sync_in_progress") from None
    except LookupError:
        db.rollback()
        raise HTTPException(status_code=404, detail="district_not_found") from None
    except BaseException:
        db.rollback()
        raise
    return rep
