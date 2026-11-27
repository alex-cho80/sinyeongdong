"""Explicit admin action: fetch the polygon of every 편입 필지 of a district from the V-World 2D 데이터
API (연속지적도, LP_PA_CBND_BUBUN) and store it as ``Parcel.geom`` (geom_source API_VWORLD_CBND).

- Uses the LAND_REGISTER connection (same V-World key + domain) and only when its last
  connection test succeeded; never part of the routine district sync.
- Per parcel: retry with backoff on transient errors, a breaker after BREAKER_THRESHOLD
  consecutive failures, Fatal (key/quota) stops the run. NOT_FOUND = no polygon (not an error).
- Validation = the existing GIS rules (``gis_service.geometry_from_geojson``: Polygon/MultiPolygon,
  closed rings, Korea range, valid) plus an axis-order check (lat,lon pairs are reported as
  ``axis_order_suspected``). Invalid shapes are reported, never stored.
- The polygon's geodesic area is compared with the register area (Parcel.area_m2): a difference
  over AREA_WARN_REL is a WARNING in the report; the register area is never changed.
- A geometry uploaded from a file (geom_source FILE) is never overwritten. Idempotent: an equal
  geometry is "unchanged". ``dry_run`` writes nothing (only the audit row with counts).
- Never creates or changes the official district BOUNDARY. Audit and report carry counts, PNUs
  and fixed codes only — no response properties (공시지가, 주소 …) are stored or logged.
"""
from __future__ import annotations

import time
import uuid
from collections.abc import Callable

import shapely
from pyproj import Geod
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.integrations import net
from app.integrations.base import ConnectionConfig, FatalAdapterError, TransientAdapterError
from app.integrations.cadastral import CadastralAdapter, data_endpoint
from app.integrations.redact import describe_error
from app.integrations.templates import connection_params
from app.models import ApiConnection, District, DistrictParcel, Parcel, ServiceKind
from app.security.crypto import decrypt
from app.services.gis_service import GisError, geometry_from_geojson

GEOM_SOURCE = "API_VWORLD_CBND"
AREA_WARN_REL = 0.10
BREAKER_THRESHOLD = 5
_GEOD = Geod(ellps="WGS84")


def _land_connection(db: Session) -> ApiConnection | None:
    return db.scalars(
        select(ApiConnection)
        .where(ApiConnection.service_kind == ServiceKind.LAND_REGISTER,
               ApiConnection.enabled.is_(True), ApiConnection.key_encrypted.is_not(None),
               ApiConnection.last_test_ok.is_(True))
        .order_by(ApiConnection.updated_at.desc(), ApiConnection.id)
    ).first()


def _validate(geom: dict):
    """-> MultiPolygon (EPSG:4326). Raises GisError with a fixed code."""
    try:
        g, _ = geometry_from_geojson(geom, None)
        return g
    except GisError as e:
        if e.code == "coordinates_out_of_range":
            try:  # the same pairs as lat,lon would be plausible: axis order, not a bad shape
                swapped = shapely.transform(shapely.geometry.shape(geom), lambda a: a[:, ::-1])
                geometry_from_geojson(shapely.geometry.mapping(swapped), None)
                raise GisError(422, "axis_order_suspected") from None
            except GisError as inner:
                if inner.code == "axis_order_suspected":
                    raise
        raise


def _area_m2(g) -> float:
    area, _ = _GEOD.geometry_area_perimeter(g)
    return abs(area)


def fetch_parcel_shapes(
    db: Session,
    district_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    *,
    dry_run: bool = True,
    adapter: CadastralAdapter | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.monotonic,
    max_retries: int = 3,
    base_delay_s: float = 2.0,
    timeout_s: float = 10,
    max_runtime_s: float = 1800,
) -> dict:
    if db.get(District, district_id) is None:
        raise LookupError("district not found")
    rep: dict = {
        "district_id": str(district_id), "dry_run": dry_run, "status": "ok", "targets": 0,
        "processed": 0, "updated": 0, "would_update": 0, "unchanged": 0, "not_found": 0,
        "kept_file": 0, "invalid": [], "area_warnings": [], "errors": [],
    }
    targets = db.execute(
        select(Parcel.id, Parcel.pnu).join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == district_id).order_by(Parcel.pnu)
    ).all()
    rep["targets"] = len(targets)
    row = _land_connection(db)
    if row is None:
        rep["status"] = "connection_not_ready"  # LAND_REGISTER must exist, be enabled and tested OK
        return rep
    try:
        key = decrypt(row.key_encrypted)
        net.validate_outbound_url(data_endpoint(row.endpoint or ""))
    except Exception as e:  # noqa: BLE001 - unreadable key / unsafe endpoint: nothing is called
        rep["status"] = "connection_not_ready"
        rep["errors"].append({"pnu": None, "error": describe_error(e, [])})
        return rep
    secrets = [key]
    cfg = ConnectionConfig(provider=row.provider or "", endpoint=row.endpoint or "", api_key=key,
                           params=connection_params(row, timeout_s))
    adapter = adapter or CadastralAdapter()
    deadline = now() + max_runtime_s
    consecutive = 0

    for parcel_id, pnu in targets:
        if now() > deadline:
            rep["status"] = "deadline_exceeded"
            break
        rep["processed"] += 1
        attempt = 0
        try:
            while True:
                try:
                    geom = adapter.fetch_shape(cfg, pnu)
                    consecutive = 0
                    break
                except Exception as e:
                    if (isinstance(e, TransientAdapterError) and attempt < max_retries):
                        sleep(base_delay_s * (2 ** attempt))  # retries never count (breaker)
                        attempt += 1
                        continue
                    if not isinstance(e, FatalAdapterError):
                        consecutive += 1  # one failed logical call
                    raise
        except Exception as e:  # noqa: BLE001
            rep["errors"].append({"pnu": pnu, "error": describe_error(e, secrets)})
            if isinstance(e, FatalAdapterError) or consecutive >= BREAKER_THRESHOLD:
                rep["status"] = "stopped"
                break
            continue
        if geom is None:
            rep["not_found"] += 1
            continue
        try:
            g = _validate(geom)
        except GisError as e:
            rep["invalid"].append({"pnu": pnu, "code": e.code})
            continue
        parcel = db.get(Parcel, parcel_id)
        if parcel.area_m2 is not None and float(parcel.area_m2) > 0:
            poly = _area_m2(g)
            reg = float(parcel.area_m2)
            if abs(poly - reg) / reg > AREA_WARN_REL:
                rep["area_warnings"].append(
                    {"pnu": pnu, "register_m2": reg, "polygon_m2": round(poly, 2)})
        if parcel.geom_source == "FILE":
            rep["kept_file"] += 1
            continue
        if parcel.geom is not None and db.scalar(select(func.ST_Equals(
                Parcel.geom, func.ST_SetSRID(func.ST_GeomFromWKB(g.wkb), 4326))).where(
                Parcel.id == parcel_id)):
            rep["unchanged"] += 1
            continue
        if dry_run:
            rep["would_update"] += 1
            continue
        parcel.geom = func.ST_SetSRID(func.ST_GeomFromWKB(g.wkb), 4326)
        parcel.geom_source = GEOM_SOURCE
        db.flush()
        rep["updated"] += 1

    if rep["status"] == "ok" and (rep["errors"] or rep["invalid"]):
        rep["status"] = "partial"
    write_audit(db, actor_id, "gis.parcels.fetch_shapes", f"district:{district_id}", {
        "dry_run": dry_run, "status": rep["status"], "targets": rep["targets"],
        "processed": rep["processed"], "updated": rep["updated"],
        "would_update": rep["would_update"], "unchanged": rep["unchanged"],
        "not_found": rep["not_found"], "kept_file": rep["kept_file"],
        "invalid": len(rep["invalid"]), "area_warnings": len(rep["area_warnings"]),
        "errors": len(rep["errors"]),
    })
    db.flush()
    return rep
