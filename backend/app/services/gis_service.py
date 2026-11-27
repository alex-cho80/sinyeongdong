"""GIS: boundary import, parcel polygons, spatial cross-check, per-parcel status.

Rules (binding, from the controller):
- The system NEVER fabricates, buffers or repairs a boundary. Without an import the
  boundary status is UNAVAILABLE. Invalid geometry is rejected, not ``buffer(0)``-repaired.
- The official list (DistrictParcel) is the authority. Spatial analysis is a
  cross-check only: it never creates DistrictParcel rows and never uses a
  radius / centroid search.
- Error messages are fixed strings: geometry content is never echoed or logged.
"""
from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

import numpy as np
import shapely
from geoalchemy2.shape import from_shape
from pyproj import CRS, Transformer
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.validation import explain_validity
from sqlalchemy import bindparam, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.engine.types import Intent
from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    District,
    DistrictBoundary,
    DistrictParcel,
    Owner,
    Parcel,
    VoterUnitRow,
)
from app.services import consent_service as consent

ALLOWED_EPSG = frozenset({4326, 5186, 5179, 5174, 5181})
MAX_VERTICES = 200_000
MAX_BODY_BYTES = 10 * 1024 * 1024
MAX_FEATURES = 20_000
ERROR_CAP = 200
LON_RANGE = (124.0, 132.0)
LAT_RANGE = (33.0, 39.0)
# Overlap at or below this (m2) is edge contact with a neighbour, not inclusion.
AREA_MARGIN_DEG = 0.2
TOUCH_EPS_M2 = 0.01
PARTIAL_ABS_M2 = 0.5
PARTIAL_REL = 0.005
_CHUNK = 5000
_PNU = re.compile(r"\d{19}")
_CRS_NAME = re.compile(r"(?:EPSG:{1,2}|CRS84)(\d*)", re.IGNORECASE)


class GisError(Exception):
    """A request problem with a fixed code (never carries geometry content)."""

    def __init__(self, status: int, code: str, reason: str | None = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.reason = reason  # sanitized shapely reason (no coordinates), invalid_geometry only


# ---- geometry parsing -----------------------------------------------------------------
@lru_cache(maxsize=8)
def _transformer(epsg: int) -> Transformer:
    return Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _count_positions(coords, depth: int) -> int:
    """Validate the nesting/numbers of GeoJSON coordinates; return the vertex count."""
    if depth == 0:
        if not isinstance(coords, (list, tuple)) or not 2 <= len(coords) <= 3:
            raise GisError(422, "invalid_geometry")
        if not all(_num(c) for c in coords):
            raise GisError(422, "invalid_geometry")
        return 1
    if not isinstance(coords, (list, tuple)):
        raise GisError(422, "invalid_geometry")
    total = 0
    for c in coords:
        total += _count_positions(c, depth - 1)
        if total > MAX_VERTICES:
            raise GisError(422, "too_many_vertices")
    return total


def _extract_geometry(obj, *, single: bool) -> dict:
    """Feature / FeatureCollection(one feature) / bare geometry -> the geometry dict."""
    if not isinstance(obj, dict):
        raise GisError(422, "invalid_geojson")
    t = obj.get("type")
    if t == "FeatureCollection":
        feats = obj.get("features")
        if not isinstance(feats, list) or len(feats) != 1:
            raise GisError(422, "single_feature_required")
        return _extract_geometry(feats[0], single=single)
    if t == "Feature":
        g = obj.get("geometry")
        if not isinstance(g, dict):
            raise GisError(422, "empty_geometry")
        return g
    if t in ("Polygon", "MultiPolygon"):
        return obj
    raise GisError(422, "unsupported_geometry")


def _crs_code(obj) -> int | None:
    """EPSG code of a legacy GeoJSON ``crs`` member, if any."""
    holder = obj
    if isinstance(obj, dict) and obj.get("type") == "FeatureCollection":
        feats = obj.get("features")
        if isinstance(feats, list) and feats and isinstance(feats[0], dict):
            holder = feats[0] if "crs" not in obj else obj
    crs = holder.get("crs") if isinstance(holder, dict) else None
    if crs is None:
        return None
    name = ((crs.get("properties") or {}).get("name") or "") if isinstance(crs, dict) else ""
    if not isinstance(name, str):
        raise GisError(422, "unsupported_crs")
    m = re.search(r"EPSG:+(\d+)", name, re.IGNORECASE)
    if m:
        return int(m.group(1))
    if "CRS84" in name.upper():
        return 4326
    raise GisError(422, "unsupported_crs")


def _reproject(g, epsg: int):
    tr = _transformer(epsg)
    return shapely.transform(g, lambda a: np.column_stack(tr.transform(a[:, 0], a[:, 1])))


@lru_cache(maxsize=8)
def _area_of_use(epsg: int) -> tuple[float, float, float, float]:
    b = CRS.from_epsg(epsg).area_of_use.bounds
    m = AREA_MARGIN_DEG
    return b[0] - m, b[1] - m, b[2] + m, b[3] + m


def _in_range(g, epsg: int) -> bool:
    """Shared by boundary and parcel imports: Korea-wide box AND the CRS area of use."""
    minx, miny, maxx, maxy = g.bounds
    if not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)):
        return False
    if not (LON_RANGE[0] <= minx and maxx <= LON_RANGE[1]
            and LAT_RANGE[0] <= miny and maxy <= LAT_RANGE[1]):
        return False
    if epsg == 4326:
        return True
    ax0, ay0, ax1, ay1 = _area_of_use(epsg)
    return ax0 <= minx and maxx <= ax1 and ay0 <= miny and maxy <= ay1


def geometry_from_geojson(geom: dict, declared_epsg: int | None = None) -> tuple[MultiPolygon, int]:
    """Validate one Polygon/MultiPolygon dict -> (MultiPolygon in EPSG:4326, vertex count)."""
    epsg = 4326 if declared_epsg is None else declared_epsg
    if epsg not in ALLOWED_EPSG:
        raise GisError(422, "unsupported_epsg")
    gtype = geom.get("type")
    if gtype not in ("Polygon", "MultiPolygon"):
        raise GisError(422, "unsupported_geometry")
    coords = geom.get("coordinates")
    if not coords:
        raise GisError(422, "empty_geometry")
    vertices = _count_positions(coords, 2 if gtype == "Polygon" else 3)
    for poly in [coords] if gtype == "Polygon" else coords:
        for ring in poly:  # GeoJSON rings are closed; never auto-closed here
            if len(ring) < 4 or list(ring[0]) != list(ring[-1]):
                raise GisError(422, "invalid_geometry")
    try:
        g = shape({"type": gtype, "coordinates": coords})
    except Exception:
        raise GisError(422, "invalid_geometry") from None
    if g.is_empty:
        raise GisError(422, "empty_geometry")
    if g.has_z:
        g = shapely.force_2d(g)
    if epsg != 4326:
        g0 = g
        g = _reproject(g0, epsg)
        if not _in_range(g, epsg):
            # Would the pair be plausible with northing/easting swapped (EPSG axis order)?
            if _in_range(_reproject(shapely.transform(g0, lambda a: a[:, ::-1]), epsg), epsg):
                raise GisError(422, "axis_order_suspected")
            raise GisError(422, "coordinates_out_of_range")
    elif not _in_range(g, 4326):
        raise GisError(422, "coordinates_out_of_range")
    if not g.is_valid:
        raise GisError(422, "invalid_geometry", invalid_reason(g))
    if isinstance(g, Polygon):
        g = MultiPolygon([g])
    return g, vertices


def invalid_reason(g) -> str:
    """Sanitized shapely reason (no coordinates), for operator diagnostics."""
    return re.sub(r"\[.*?\]", "", explain_validity(g)).strip()


def parse_geojson_geometry(
    geojson: dict, declared_epsg: int | None
) -> tuple[MultiPolygon, int]:
    crs = _crs_code(geojson)
    if crs is not None:
        if declared_epsg is None and crs != 4326:
            raise GisError(422, "crs_requires_declared_epsg")
        if declared_epsg is not None and crs != declared_epsg:
            raise GisError(422, "crs_mismatch")
    return geometry_from_geojson(_extract_geometry(geojson, single=True), declared_epsg)


# ---- district resolution ----------------------------------------------------------------
def resolve_district(db: Session, district_id: uuid.UUID | None) -> District | None:
    """Explicit id -> that district (404 if missing). None -> the only district.

    Returns None when there is no district at all; 422 when several exist.
    """
    if district_id is not None:
        d = db.get(District, district_id)
        if d is None:
            raise GisError(404, "district_not_found")
        return d
    ds = db.scalars(select(District).order_by(District.created_at, District.id).limit(2)).all()
    if len(ds) > 1:
        raise GisError(422, "district_id_required")
    return ds[0] if ds else None


def require_district(db: Session, district_id: uuid.UUID | None) -> District:
    d = resolve_district(db, district_id)
    if d is None:
        raise GisError(404, "district_not_found")
    return d


# ---- boundary -------------------------------------------------------------------------------
def import_boundary(
    db: Session, district_id: uuid.UUID, geojson: dict, source_doc: str, version: str,
    declared_epsg: int | None = None, actor_id: uuid.UUID | None = None,
) -> DistrictBoundary:
    """Store a NEW boundary version (old versions are never overwritten)."""
    version = (version or "").strip()
    source_doc = (source_doc or "").strip()
    if not version or len(version) > 100:
        raise GisError(422, "invalid_version")
    if not source_doc or len(source_doc) > 500:
        raise GisError(422, "invalid_source_doc")
    district = db.scalars(
        select(District).where(District.id == district_id).with_for_update()
    ).first()
    if district is None:
        raise GisError(404, "district_not_found")
    geom, vertices = parse_geojson_geometry(geojson, declared_epsg)
    if db.scalar(select(DistrictBoundary.id).where(
        DistrictBoundary.district_id == district_id, DistrictBoundary.version_label == version
    )):
        raise GisError(409, "version_exists")
    seq = (db.scalar(select(func.max(DistrictBoundary.version)).where(
        DistrictBoundary.district_id == district_id)) or 0) + 1
    row = DistrictBoundary(
        district_id=district_id, geom=from_shape(geom, srid=4326), version=seq,
        version_label=version, source_doc=source_doc)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        raise GisError(409, "version_exists") from None
    district.boundary_status = "AVAILABLE"
    write_audit(
        db, actor_id, "gis.boundary.import", f"district:{district_id}",
        {"seq": seq, "polygons": len(geom.geoms), "vertices": vertices,
         "declared_epsg": declared_epsg or 4326},
    )
    db.flush()
    return row


def latest_boundary(db: Session, district_id: uuid.UUID) -> DistrictBoundary | None:
    return db.scalars(
        select(DistrictBoundary).where(DistrictBoundary.district_id == district_id)
        .order_by(DistrictBoundary.version.desc()).limit(1)
    ).first()


# ---- parcel polygons ----------------------------------------------------------------------------
def import_parcel_geometries(
    db: Session, geojson: dict, declared_epsg: int | None, skip_invalid: bool,
    actor_id: uuid.UUID | None = None,
) -> dict:
    """Set ``Parcel.geom`` for EXISTING parcels only. Never creates parcels.

    Invalid features make the whole request fail (nothing written) unless
    ``skip_invalid``; unknown PNUs are reported and skipped either way.
    """
    if not isinstance(geojson, dict) or geojson.get("type") != "FeatureCollection":
        raise GisError(422, "feature_collection_required")
    feats = geojson.get("features")
    if not isinstance(feats, list) or not feats:
        raise GisError(422, "empty_geometry")
    if len(feats) > MAX_FEATURES:
        raise GisError(422, "too_many_features")
    crs = _crs_code(geojson)
    if crs is not None and (crs != (declared_epsg or 4326)):
        raise GisError(422, "crs_mismatch")
    errors: list[dict] = []
    error_count = 0
    parsed: dict[str, MultiPolygon] = {}
    seen_pnu: set[str] = set()

    def bad(i: int, code: str) -> None:
        nonlocal error_count
        error_count += 1
        if len(errors) < ERROR_CAP:
            errors.append({"index": i, "code": code})

    for i, f in enumerate(feats):
        if not isinstance(f, dict) or f.get("type") != "Feature":
            bad(i, "invalid_feature")
            continue
        props = f.get("properties")
        pnu = props.get("pnu") if isinstance(props, dict) else None
        if not isinstance(pnu, str):
            bad(i, "pnu_must_be_text" if pnu is not None else "pnu_missing")
            continue
        if not _PNU.fullmatch(pnu):
            bad(i, "invalid_pnu")
            continue
        if pnu in seen_pnu:
            bad(i, "duplicate_pnu")
            continue
        seen_pnu.add(pnu)
        g = f.get("geometry")
        try:
            if not isinstance(g, dict):
                raise GisError(422, "empty_geometry")
            parsed[pnu], _ = geometry_from_geojson(g, declared_epsg)
        except GisError as e:
            bad(i, e.code)
    if error_count and not skip_invalid:
        raise InvalidFeatures(errors, error_count)
    existing: dict[str, uuid.UUID] = {}
    pnus = list(parsed)
    for k in range(0, len(pnus), _CHUNK):
        existing.update({p: i for p, i in db.execute(
            select(Parcel.pnu, Parcel.id).where(Parcel.pnu.in_(pnus[k:k + _CHUNK])))})
    unknown = [p for p in pnus if p not in existing]
    rows = [{"b_pnu": p, "b_geom": parsed[p].wkb} for p in pnus if p in existing]
    if rows:
        stmt = (
            update(Parcel.__table__).where(Parcel.__table__.c.pnu == bindparam("b_pnu"))
            .values(geom=func.ST_SetSRID(func.ST_GeomFromWKB(bindparam("b_geom")), 4326),
                    geom_source="FILE")
            .execution_options(synchronize_session=False)
        )
        for k in range(0, len(rows), _CHUNK):
            db.execute(stmt, rows[k:k + _CHUNK])
    write_audit(
        db, actor_id, "gis.parcels.import", "parcels",
        {"features": len(feats), "updated": len(rows), "unknown_pnu": len(unknown),
         "invalid": error_count, "skip_invalid": skip_invalid,
         "declared_epsg": declared_epsg or 4326},
    )
    db.flush()
    return {
        "features": len(feats), "updated": len(rows),
        "unknown_pnu_count": len(unknown), "unknown_pnu": unknown[:ERROR_CAP],
        "invalid_count": error_count, "errors": errors,
        "errors_truncated": error_count > len(errors),
    }


class InvalidFeatures(GisError):
    def __init__(self, errors: list[dict], count: int):
        super().__init__(422, "invalid_features")
        self.errors = errors
        self.count = count


# ---- spatial identification ---------------------------------------------------------------------
@dataclass(frozen=True)
class ParcelOverlap:
    parcel_id: uuid.UUID
    pnu: str
    parcel_area_m2: Decimal
    included_area_m2: Decimal
    partial: bool


def _q2(v) -> Decimal:
    return Decimal(str(round(float(v), 2)))


def is_partial(parcel_area: float, included: float) -> bool:
    return included < parcel_area - max(PARTIAL_ABS_M2, PARTIAL_REL * parcel_area)


_OVERLAP_SQL = text(
    """
    WITH b AS (
        SELECT geom FROM district_boundaries
        WHERE district_id = :district_id ORDER BY version DESC LIMIT 1
    )
    SELECT p.id, p.pnu,
           ST_Area(p.geom::geography) AS parcel_area,
           ST_Area(ST_Intersection(p.geom, b.geom)::geography) AS included
    FROM parcels p, b
    WHERE p.geom IS NOT NULL AND ST_Intersects(p.geom, b.geom)
    ORDER BY p.pnu
    """
)


def identify_parcels(db: Session, district_id: uuid.UUID) -> list[ParcelOverlap]:
    """Parcels whose polygon really overlaps the LATEST boundary version.

    Pure PostGIS intersection (never a radius/centroid search). Edge contact with a
    neighbouring lot is not an overlap. ``partial`` = included area is smaller than
    the parcel's own polygon area by more than max(0.5 m2, 0.5 %).
    """
    if latest_boundary(db, district_id) is None:
        raise GisError(409, "boundary_unavailable")
    out = []
    for pid, pnu, area, inc in db.execute(_OVERLAP_SQL, {"district_id": district_id}):
        if inc is None or inc <= TOUCH_EPS_M2:
            continue
        out.append(ParcelOverlap(
            parcel_id=pid, pnu=pnu, parcel_area_m2=_q2(area), included_area_m2=_q2(inc),
            partial=is_partial(float(area), float(inc))))
    return out


def official_pnus(db: Session, district_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """pnu -> DistrictParcel.id of the official list."""
    return {p: i for p, i in db.execute(
        select(Parcel.pnu, DistrictParcel.id)
        .join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == district_id))}


def compare_with_official(db: Session, district_id: uuid.UUID, overlaps: list[ParcelOverlap]):
    official = set(official_pnus(db, district_id))
    spatial = {o.pnu for o in overlaps}
    return {
        "matched": sorted(official & spatial),
        "only_in_official": sorted(official - spatial),
        "only_in_spatial": sorted(spatial - official),
    }


def apply_areas(
    db: Session, district_id: uuid.UUID, overlaps: list[ParcelOverlap], actor_id: uuid.UUID | None
) -> int:
    """Write included_area_m2 for MATCHED rows only; never creates DistrictParcel rows."""
    links = official_pnus(db, district_id)
    n = 0
    for o in overlaps:
        link_id = links.get(o.pnu)
        if link_id is None:
            continue
        db.execute(
            update(DistrictParcel).where(DistrictParcel.id == link_id)
            .values(included_area_m2=o.included_area_m2))
        n += 1
    write_audit(db, actor_id, "gis.identify.apply_areas", f"district:{district_id}",
                {"updated": n})
    db.flush()
    return n


def status_counts(db: Session, district_id: uuid.UUID) -> dict:
    b = latest_boundary(db, district_id)
    with_geom = db.scalar(select(func.count()).select_from(Parcel).where(
        Parcel.geom.is_not(None))) or 0
    official = db.scalar(select(func.count()).select_from(DistrictParcel).where(
        DistrictParcel.district_id == district_id)) or 0
    matched = 0
    if b is not None:
        matched = db.scalar(text(
            """
            WITH b AS (SELECT geom FROM district_boundaries
                       WHERE district_id = :d ORDER BY version DESC LIMIT 1)
            SELECT count(*) FROM district_parcels dp
            JOIN parcels p ON p.id = dp.parcel_id, b
            WHERE dp.district_id = :d AND p.geom IS NOT NULL
              AND ST_Intersects(p.geom, b.geom)
              AND ST_Area(ST_Intersection(p.geom, b.geom)::geography) > :eps
            """), {"d": district_id, "eps": TOUCH_EPS_M2}) or 0
    return {
        "boundary": "AVAILABLE" if b is not None else "UNAVAILABLE",
        "boundary_version": b.version_label if b is not None else None,
        "parcels_with_geometry": with_geom,
        "official_parcels": official,
        "spatial_matched": matched,
    }


# ---- per-parcel consent status --------------------------------------------------------------------
@dataclass(frozen=True)
class LinkedUnit:
    voter_id: str
    owner_ids: tuple[str, ...]
    excluded: bool
    # (0012) the DERIVED unit result stored by the last recalculation (UNKNOWN until then)
    intent: str
    population: str


def _chunks(seq, n=_CHUNK):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def linked_units(db: Session, parcel_ids: list[uuid.UUID]) -> tuple[
    dict[uuid.UUID, list[LinkedUnit]], dict[uuid.UUID, list[uuid.UUID]]
]:
    """parcel id -> ALL active voter units linked to it, in a bounded number of queries.

    A unit is linked when its asset_ids contain the parcel's LAND asset, a building
    on the parcel (BuildingParcel) or one of those buildings' units (BuildingUnit).
    Also returns parcel id -> building ids.
    """
    bld_of: dict[uuid.UUID, list[uuid.UUID]] = {p: [] for p in parcel_ids}
    for chunk in _chunks(parcel_ids):
        for b, p in db.execute(
            select(BuildingParcel.building_id, BuildingParcel.parcel_id)
            .where(BuildingParcel.parcel_id.in_(chunk))
        ):
            bld_of[p].append(b)
    all_b = {b for bs in bld_of.values() for b in bs}
    units_of_b: dict[uuid.UUID, list[uuid.UUID]] = {}
    for chunk in _chunks(all_b):
        for b, u in db.execute(
            select(BuildingUnit.building_id, BuildingUnit.id)
            .where(BuildingUnit.building_id.in_(chunk))
        ):
            units_of_b.setdefault(b, []).append(u)

    by_asset: dict[str, list[LinkedUnit]] = {}
    for vid, owner_ids, asset_ids, excluded, result, population in db.execute(
        select(
            VoterUnitRow.voter_id, VoterUnitRow.owner_ids, VoterUnitRow.asset_ids,
            VoterUnitRow.excluded, VoterUnitRow.result, VoterUnitRow.population,
        )
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None))
    ):
        lu = LinkedUnit(vid, tuple(owner_ids), bool(excluded),
                        Intent(result or Intent.UNKNOWN.value).value, population)
        for k in asset_ids:
            by_asset.setdefault(k, []).append(lu)

    out: dict[uuid.UUID, list[LinkedUnit]] = {}
    for p in parcel_ids:
        keys = [consent.asset_key(AssetType.LAND, p)]
        for b in bld_of[p]:
            keys.append(consent.asset_key(AssetType.BUILDING, b))
            keys += [consent.asset_key(AssetType.UNIT, u) for u in units_of_b.get(b, [])]
        seen: dict[str, LinkedUnit] = {}
        for k in keys:
            for lu in by_asset.get(k, ()):
                seen[lu.voter_id] = lu
        out[p] = sorted(seen.values(), key=lambda u: u.voter_id)
    return out, bld_of


def parcel_status(units: list[LinkedUnit]) -> str:
    """NONE / EXCLUDED / ALL_<INTENT> / MIXED. Different intents are never collapsed."""
    if not units:
        return "NONE"
    live = [u for u in units if not u.excluded]
    if not live:
        return "EXCLUDED"
    intents = {u.intent for u in live}
    if len(intents) > 1:
        return "MIXED"
    return f"ALL_{next(iter(intents))}"


def owner_names(db: Session, units: list[LinkedUnit]) -> dict[str, str]:
    ids = {uuid.UUID(o) for u in units for o in u.owner_ids}
    return {str(i): n for i, n in db.execute(
        select(Owner.id, Owner.display_name).where(Owner.id.in_(ids)))} if ids else {}


# ---- GeoJSON read ------------------------------------------------------------------------------------
def parcels_feature_collection(
    db: Session, district_id: uuid.UUID | None, bbox: tuple[float, float, float, float] | None,
    limit: int, simplify: float | None,
) -> dict:
    """Parcels with geometry; properties are ``{pnu, address, status, partial}`` only."""
    boundary = latest_boundary(db, district_id) if district_id is not None else None
    geom_expr = "p.geom" if simplify is None else "ST_SimplifyPreserveTopology(p.geom, :tol)"
    where = "p.geom IS NOT NULL"
    params: dict = {"limit": limit}
    if bbox is not None:
        where += " AND p.geom && ST_MakeEnvelope(:x1, :y1, :x2, :y2, 4326)"
        params.update(x1=bbox[0], y1=bbox[1], x2=bbox[2], y2=bbox[3])
    if simplify is not None:
        params["tol"] = simplify
    if boundary is not None:
        params["bid"] = boundary.id
        inc = (
            "(SELECT ST_Area(ST_Intersection(p.geom, b.geom)::geography) "
            "FROM district_boundaries b WHERE b.id = :bid AND ST_Intersects(p.geom, b.geom))"
        )
    else:
        inc = "NULL::float"
    sql = text(
        f"SELECT p.id, p.pnu, p.address, ST_AsGeoJSON({geom_expr}, 7) AS gj, "
        f"ST_Area(p.geom::geography) AS parcel_area, {inc} AS included "
        f"FROM parcels p WHERE {where} ORDER BY p.pnu LIMIT :limit"
    )
    rows = db.execute(sql, params).all()
    by_parcel, _ = linked_units(db, [r.id for r in rows])
    features = []
    for r in rows:
        partial = (
            r.included is not None and r.included > TOUCH_EPS_M2
            and is_partial(float(r.parcel_area), float(r.included))
        )
        features.append({
            "type": "Feature",
            "geometry": json.loads(r.gj),
            "properties": {
                "pnu": r.pnu, "address": r.address,
                "status": parcel_status(by_parcel[r.id]), "partial": bool(partial),
            },
        })
    return {"type": "FeatureCollection", "features": features}


def parcel_detail(db: Session, pnu: str, district_id: uuid.UUID | None) -> dict | None:
    p = db.scalars(select(Parcel).where(Parcel.pnu == pnu)).first()
    if p is None:
        return None
    by_parcel, bld_of = linked_units(db, [p.id])
    units = by_parcel[p.id]
    names = owner_names(db, units)
    bids = bld_of[p.id]
    buildings = []
    if bids:
        units_by_b: dict[uuid.UUID, list[dict]] = {}
        for b, dong, ho in db.execute(
            select(BuildingUnit.building_id, BuildingUnit.dong, BuildingUnit.ho)
            .where(BuildingUnit.building_id.in_(bids))
            .order_by(BuildingUnit.dong, BuildingUnit.ho, BuildingUnit.id)
        ):
            units_by_b.setdefault(b, []).append({"dong": dong, "ho": ho})
        for b in db.scalars(select(Building).where(Building.id.in_(bids))
                            .order_by(Building.register_id)):
            buildings.append({
                "id": str(b.id), "register_id": b.register_id, "name": b.name,
                "housing_type": b.housing_type.value,
                "housing_type_suggested": b.housing_type_suggested,
                "household_count": b.household_count, "dwelling_count": b.dwelling_count,
                "units": units_by_b.get(b.id, []),
            })
    partial = False
    has_geom = db.scalar(select(Parcel.geom.is_not(None)).where(Parcel.id == p.id))
    if district_id is not None and has_geom:
        b = latest_boundary(db, district_id)
        if b is not None:
            area, inc = db.execute(text(
                "SELECT ST_Area(p.geom::geography), "
                "ST_Area(ST_Intersection(p.geom, b.geom)::geography) "
                "FROM parcels p, district_boundaries b WHERE p.id = :p AND b.id = :b"),
                {"p": p.id, "b": b.id}).one()
            partial = bool(inc and inc > TOUCH_EPS_M2 and is_partial(float(area), float(inc)))
    return {
        "pnu": p.pnu, "address": p.address, "jimok": p.jimok,
        "area_m2": None if p.area_m2 is None else str(p.area_m2),
        "has_geometry": bool(has_geom), "status": parcel_status(units), "partial": partial,
        "buildings": buildings,
        # (0012) every linked unit of BOTH populations, in the consent screen's row shape:
        # members with their own consent (edited per owner) and the derived unit result
        "voter_units": _unit_rows(db, [u.voter_id for u in units], names),
    }


def _unit_rows(db: Session, voter_ids: list[str], names: dict[str, str]) -> list[dict]:
    from fastapi.encoders import jsonable_encoder

    from app.api.admin_consents import unit_rows  # same row shape as /api/admin/consents

    if not voter_ids:
        return []
    rows = list(db.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id.in_(voter_ids))
                           .order_by(VoterUnitRow.population, VoterUnitRow.voter_id)))
    out = []
    for r in jsonable_encoder(unit_rows(db, rows)):
        r["owners"] = [m["display_name"] for m in r["members"] if m["display_name"]]
        out.append(r)
    return out
