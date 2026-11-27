import json
import uuid
from decimal import Decimal

import pytest
from geoalchemy2.shape import from_shape
from pyproj import Geod, Transformer
from shapely.geometry import MultiPolygon, Polygon, box, mapping
from sqlalchemy import event, func, select

from app.config import get_settings
from app.engine.types import Intent
from app.models import (
    AuditLog,
    Building,
    BuildingParcel,
    BuildingUnit,
    District,
    DistrictBoundary,
    DistrictParcel,
    Owner,
    Ownership,
    Parcel,
    VoterUnitRow,
)
from app.services import gis_service as gis
from app.services.consent_service import rebuild_voter_units

H = "X-CSRF-Token"
G = "/api/admin/gis"
ALL_ROLES = ("ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY", "SUPER_ADMIN")
S = 0.001  # cell size in degrees (~90 x 111 m)
X0, Y0 = 126.97, 37.57  # near Seoul
GEOD = Geod(ellps="WGS84")


# ---- helpers ------------------------------------------------------------------------------
def pnu(k: int) -> str:
    return f"{1111010100100000000 + k:019d}"


def cell(i, j, w=1.0, h=1.0, dx=0.0):
    x = X0 + (i + dx) * S
    return box(x, Y0 + j * S, x + w * S, Y0 + (j + h) * S)


def mp(g):
    return MultiPolygon([g]) if isinstance(g, Polygon) else g


def gj(g) -> dict:
    return mapping(g)


def feature(g, pnu_value=None) -> dict:
    props = {} if pnu_value is None else {"pnu": pnu_value}
    return {"type": "Feature", "properties": props, "geometry": mapping(g)}


def fc(*features) -> dict:
    return {"type": "FeatureCollection", "features": list(features)}


def area(g) -> float:
    return abs(GEOD.geometry_area_perimeter(g)[0])


def reproject(g, epsg):
    import numpy as np
    import shapely

    t = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    return shapely.transform(g, lambda a: np.column_stack(t.transform(a[:, 0], a[:, 1])))


def to_5186(g):
    return reproject(g, 5186)


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


@pytest.fixture
def district(db_session):
    d = District(name="테스트구역", boundary_status="UNAVAILABLE")
    db_session.add(d)
    db_session.commit()
    return d


def add_parcel(db, k, g=None, address=None):
    p = Parcel(pnu=pnu(k), address=address or f"주소 {k}",
               geom=from_shape(mp(g), srid=4326) if g is not None else None)
    db.add(p)
    db.flush()
    return p


def post(sclient, csrf, path, body):
    return sclient.post(f"{G}{path}", json=body, headers={H: csrf})


def set_boundary(db, d, g, version="v1", source="고시 문서"):
    row = gis.import_boundary(db, d.id, gj(g), source, version)
    db.commit()
    return row


@pytest.fixture
def grid(db_session, district):
    """3x3 cells (i,j in 0..2): pnu(3*j+i); boundary covers the lower-left 2x2 block."""
    db = db_session
    cells = {}
    for j in range(3):
        for i in range(3):
            cells[(i, j)] = add_parcel(db, 3 * j + i, cell(i, j))
    cells["partial"] = add_parcel(db, 9, cell(1, 0, dx=0.5))  # half over the east edge
    cells["far"] = add_parcel(db, 10, cell(5, 5))
    cells["nogeom"] = add_parcel(db, 11, None)
    db.commit()
    set_boundary(db, district, box(X0, Y0, X0 + 2 * S, Y0 + 2 * S))
    return cells


# ---- brief tests ----------------------------------------------------------------------------
def test_status_unavailable_without_boundary(sclient, login_as, district, db_session):
    login_as()
    add_parcel(db_session, 1, cell(0, 0))
    db_session.commit()
    r = sclient.get(f"{G}/status")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["boundary"] == "UNAVAILABLE" and b["boundary_version"] is None
    assert b["parcels_with_geometry"] == 1 and b["official_parcels"] == 0
    assert b["spatial_matched"] == 0
    assert db_session.scalar(select(func.count()).select_from(DistrictBoundary)) == 0
    assert db_session.get(District, district.id).boundary_status == "UNAVAILABLE"


def test_status_unavailable_without_any_district(sclient, login_as):
    login_as()
    r = sclient.get(f"{G}/status")
    assert r.status_code == 200
    assert r.json()["boundary"] == "UNAVAILABLE"


def test_import_boundary_from_epsg5186_transforms_to_4326(db_session, district):
    g = box(X0, Y0, X0 + 2 * S, Y0 + 2 * S)
    row = gis.import_boundary(
        db_session, district.id, gj(to_5186(g)), "doc", "v-5186", declared_epsg=5186)
    db_session.flush()
    stored = db_session.scalar(select(func.ST_AsText(DistrictBoundary.geom)))
    from shapely import wkt

    got = wkt.loads(stored)
    assert got.geom_type == "MultiPolygon"
    assert got.symmetric_difference(mp(g)).area < 1e-9  # round-trip within ~1e-5 m
    assert db_session.scalar(select(func.ST_SRID(DistrictBoundary.geom))) == 4326
    assert row.version == 1 and row.version_label == "v-5186"
    assert db_session.get(District, district.id).boundary_status == "AVAILABLE"


def test_5186_known_origin_maps_to_127_38(db_session, district):
    # EPSG:5186 origin: (200000, 600000) == lon 127, lat 38.
    ring = [(200000, 600000), (200100, 600000), (200100, 600100), (200000, 600100),
            (200000, 600000)]
    gis.import_boundary(db_session, district.id,
                        {"type": "Polygon", "coordinates": [ring]}, "d", "v1", declared_epsg=5186)
    got = db_session.scalar(select(func.ST_XMin(DistrictBoundary.geom))), db_session.scalar(
        select(func.ST_YMin(DistrictBoundary.geom)))
    assert got[0] == pytest.approx(127.0, abs=1e-7)
    assert got[1] == pytest.approx(38.0, abs=1e-7)


def test_5179_known_origin_maps_to_127_5_38(db_session, district):
    ring = [(1000000, 2000000), (1000100, 2000000), (1000100, 2000100), (1000000, 2000100),
            (1000000, 2000000)]
    gis.import_boundary(db_session, district.id,
                        {"type": "Polygon", "coordinates": [ring]}, "d", "v1", declared_epsg=5179)
    assert db_session.scalar(select(func.ST_XMin(DistrictBoundary.geom))) == pytest.approx(
        127.5, abs=1e-7)
    assert db_session.scalar(select(func.ST_YMin(DistrictBoundary.geom))) == pytest.approx(
        38.0, abs=1e-7)


# Fixed control points (pyproj/EPSG forward transform of lon 126.978, lat 37.5665, hard-coded).
CONTROL = {
    5174: (197986.7455, 451579.8510),
    5181: (198056.3667, 451885.0305),
    5186: (198056.3667, 551885.0305),
    5179: (953901.1653, 1952032.0810),
}


@pytest.mark.parametrize("epsg", sorted(CONTROL))
def test_control_points_accepted_in_correct_axis_order(db_session, district, epsg):
    x, y = CONTROL[epsg]
    ring = [(x, y), (x + 100, y), (x + 100, y + 100), (x, y + 100), (x, y)]
    gis.import_boundary(db_session, district.id, {"type": "Polygon", "coordinates": [ring]},
                        "d", "v1", declared_epsg=epsg)
    # the SW corner is the control point: within ~1 m (1e-5 deg)
    assert db_session.scalar(select(func.ST_XMin(DistrictBoundary.geom))) == pytest.approx(
        126.978, abs=1e-5)
    assert db_session.scalar(select(func.ST_YMin(DistrictBoundary.geom))) == pytest.approx(
        37.5665, abs=1e-5)


@pytest.mark.parametrize("epsg", sorted(CONTROL))
def test_swapped_axes_in_projected_crs_rejected(sclient, login_as, district, db_session, epsg):
    csrf = login_as()
    x, y = CONTROL[epsg]
    # (northing, easting) as an EPSG-axis-order tool would export
    ring = [(y, x), (y + 100, x), (y + 100, x + 100), (y, x + 100), (y, x)]
    r = post(sclient, csrf, "/boundary", {
        "geojson": {"type": "Polygon", "coordinates": [ring]}, "source_doc": "d",
        "version": "v1", "declared_epsg": epsg})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] in ("coordinates_out_of_range", "axis_order_suspected")
    assert str(int(x)) not in r.text
    assert db_session.scalar(select(func.count()).select_from(DistrictBoundary)) == 0
    assert db_session.get(District, district.id).boundary_status == "UNAVAILABLE"


@pytest.mark.parametrize("epsg", [5186, 5174, 5181])
def test_swapped_northing_first_gets_axis_order_hint(db_session, district, epsg):
    x, y = CONTROL[epsg]
    ring = [(y, x), (y + 100, x), (y + 100, x + 100), (y, x + 100), (y, x)]
    with pytest.raises(gis.GisError) as e:
        gis.import_boundary(db_session, district.id, {"type": "Polygon", "coordinates": [ring]},
                            "d", "v1", declared_epsg=epsg)
    assert e.value.code == "axis_order_suspected"


def test_swapped_projected_feature_in_parcels_geojson(sclient, login_as, db_session):
    csrf = login_as()
    add_parcel(db_session, 1)
    add_parcel(db_session, 2)
    db_session.commit()
    x, y = CONTROL[5186]
    good = [(x, y), (x + 100, y), (x + 100, y + 100), (x, y + 100), (x, y)]
    bad = [(b, a) for a, b in good]
    gj_ = lambda ring: {"type": "Polygon", "coordinates": [ring]}  # noqa: E731
    feats = fc({"type": "Feature", "properties": {"pnu": pnu(1)}, "geometry": gj_(good)},
               {"type": "Feature", "properties": {"pnu": pnu(2)}, "geometry": gj_(bad)})
    r = post(sclient, csrf, "/parcels-geojson", {"geojson": feats, "declared_epsg": 5186})
    assert r.status_code == 422
    assert r.json()["detail"]["errors"] == [{"index": 1, "code": "axis_order_suspected"}]
    assert db_session.scalar(select(func.count()).select_from(Parcel).where(
        Parcel.geom.is_not(None))) == 0
    r = post(sclient, csrf, "/parcels-geojson",
             {"geojson": feats, "declared_epsg": 5186, "skip_invalid": True})
    assert r.status_code == 200 and r.json()["updated"] == 1 and r.json()["invalid_count"] == 1


def test_invalid_polygon_rejected(sclient, login_as, district, db_session):
    csrf = login_as()
    bow = {"type": "Polygon", "coordinates": [[
        [X0, Y0], [X0 + S, Y0 + S], [X0 + S, Y0], [X0, Y0 + S], [X0, Y0]]]}
    r = post(sclient, csrf, "/boundary",
             {"geojson": bow, "source_doc": "d", "version": "v1"})
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "invalid_geometry"
    assert "intersection" in d["reason"].lower()
    assert "[" not in d["reason"] and str(X0)[:6] not in d["reason"]  # no coordinates echoed
    assert db_session.scalar(select(func.count()).select_from(DistrictBoundary)) == 0
    assert db_session.get(District, district.id).boundary_status == "UNAVAILABLE"


def test_identify_parcels_excludes_outside_and_flags_partial(db_session, district, grid):
    res = gis.identify_parcels(db_session, district.id)
    by = {o.pnu: o for o in res}
    inside = {pnu(0), pnu(1), pnu(3), pnu(4)}
    assert set(by) == inside | {pnu(9)}
    # edge-touching neighbours, far parcel and the parcel without geometry are not hits
    for k in (2, 5, 6, 7, 8, 10, 11):
        assert pnu(k) not in by
    for p in inside:
        assert by[p].partial is False
        assert by[p].included_area_m2 == by[p].parcel_area_m2
    full = area(cell(0, 0))
    assert float(by[pnu(0)].parcel_area_m2) == pytest.approx(full, abs=0.01)
    part = by[pnu(9)]
    assert part.partial is True
    assert float(part.included_area_m2) == pytest.approx(area(cell(1, 0, w=0.5, dx=0.5)), abs=0.05)
    assert float(part.parcel_area_m2) == pytest.approx(area(cell(1, 0, dx=0.5)), abs=0.05)
    assert float(part.included_area_m2) < float(part.parcel_area_m2) / 2 + 1


def test_partial_threshold_is_relative_and_absolute():
    assert gis.is_partial(1000.0, 999.4) is False  # < 0.5 m2 and < 0.5%
    assert gis.is_partial(1000.0, 994.0) is True  # 6 m2 > 0.5% (5 m2)
    assert gis.is_partial(10.0, 9.4) is True  # 0.6 m2 > 0.5 m2
    assert gis.is_partial(100000.0, 99600.0) is False  # 400 m2 but < 0.5% (500 m2)


# ---- per-parcel consent status -----------------------------------------------------------------
def _owner(db, name, unknown=False):
    o = Owner(kind="PRIVATE", display_name=name, whereabouts_unknown=unknown,
              contact_encrypted="ENC-SECRET")
    db.add(o)
    db.flush()
    return o


def _own(db, owner, asset_type, asset):
    db.add(Ownership(owner_id=owner.id, asset_type=asset_type, asset_id=asset.id,
                     share_num=1, share_den=1, verified=True))
    db.flush()


def _intent(db, owner, intent):
    """(0012) set the OWNER's consent and recalculate (the map reads the derived unit result
    stored by the last recalculation)."""
    from app.services.consent_service import recalculate
    from tests.factories import set_intent

    set_intent(db, owner, intent)
    recalculate(db)
    return next(v for v, ids in db.execute(
        select(VoterUnitRow.voter_id, VoterUnitRow.owner_ids)
        .where(VoterUnitRow.active.is_(True))) if str(owner.id) in ids)


def _building(db, reg, parcel, name=None, units=()):
    b = Building(register_id=reg, name=name or reg, household_count=2, dwelling_count=2)
    db.add(b)
    db.flush()
    db.add(BuildingParcel(building_id=b.id, parcel_id=parcel.id))
    us = []
    for dong, ho in units:
        u = BuildingUnit(building_id=b.id, dong=dong, ho=ho)
        db.add(u)
        us.append(u)
    db.flush()
    return b, us


@pytest.fixture
def cw(db_session, district):
    """Consent world: one parcel per status case, all with geometry."""
    db = db_session
    P = {}
    names = ["agree", "mixed", "excl", "none", "twob", "unit", "unknown", "disagree"]
    for k, n in enumerate(names):
        P[n] = add_parcel(db, 100 + k, cell(k, 0), address=f"addr-{n}")
    o = {n: _owner(db, f"소유자-{n}") for n in
         ("agree", "mixedland", "mixedbld", "excl", "b2", "b3", "unit", "unknown", "disagree")}
    o["excl"].whereabouts_unknown = True
    _own(db, o["agree"], "LAND", P["agree"])
    _own(db, o["mixedland"], "LAND", P["mixed"])
    b1, _ = _building(db, "R-1", P["mixed"], "혼합빌라")
    _own(db, o["mixedbld"], "BUILDING", b1)
    _own(db, o["excl"], "LAND", P["excl"])
    b2, _ = _building(db, "R-2", P["twob"])
    b3, _ = _building(db, "R-3", P["twob"])
    _own(db, o["b2"], "BUILDING", b2)
    _own(db, o["b3"], "BUILDING", b3)
    b4, (u1,) = _building(db, "R-4", P["unit"], "호실빌라", units=[("A", "101")])
    _own(db, o["unit"], "UNIT", u1)
    _own(db, o["unknown"], "LAND", P["unknown"])
    _own(db, o["disagree"], "LAND", P["disagree"])
    # (0013) "mixed" needs the land owner of a BUILDING lot to be a unit: that is the policy switch
    # land_include_building_lots (by default a building lot's owner is no 토지 동의율 input, see
    # tests/api/test_land_population.py). These tests are about the map's status rules.
    from tests.factories import approve_policy_land

    approve_policy_land(db, building_lots=True)
    rebuild_voter_units(db)
    vids = {
        "agree": _intent(db, o["agree"], Intent.AGREE),
        "mixedland": _intent(db, o["mixedland"], Intent.AGREE),
        "mixedbld": _intent(db, o["mixedbld"], Intent.DISAGREE),
        "b2": _intent(db, o["b2"], Intent.AGREE),
        "b3": _intent(db, o["b3"], Intent.DISAGREE),
        "unit": _intent(db, o["unit"], Intent.PENDING),
        "disagree": _intent(db, o["disagree"], Intent.DISAGREE),
    }
    db.commit()
    return {"P": P, "o": o, "vids": vids}


def _statuses(sclient, **params):
    r = sclient.get(f"{G}/parcels.geojson", params=params)
    assert r.status_code == 200, r.text
    return {f["properties"]["address"]: f["properties"] for f in r.json()["features"]}


def test_parcel_with_two_units_different_intent_is_mixed(sclient, login_as, cw):
    login_as()
    st = _statuses(sclient)
    assert st["addr-mixed"]["status"] == "MIXED"  # land unit AGREE + building unit DISAGREE
    assert st["addr-twob"]["status"] == "MIXED"  # two buildings, one parcel


def test_parcel_statuses_all_values(sclient, login_as, cw):
    login_as()
    st = _statuses(sclient)
    assert {a: p["status"] for a, p in st.items()} == {
        "addr-agree": "ALL_AGREE", "addr-mixed": "MIXED", "addr-excl": "EXCLUDED",
        "addr-none": "NONE", "addr-twob": "MIXED", "addr-unit": "ALL_PENDING",
        "addr-unknown": "ALL_UNKNOWN", "addr-disagree": "ALL_DISAGREE",
    }


def test_same_intent_across_land_and_building_is_not_mixed(sclient, login_as, cw, db_session):
    login_as()
    _intent(db_session, cw["o"]["mixedbld"], Intent.AGREE)
    db_session.commit()
    assert _statuses(sclient)["addr-mixed"]["status"] == "ALL_AGREE"


def test_geojson_properties_never_leak_people(sclient, login_as, cw):
    login_as()
    r = sclient.get(f"{G}/parcels.geojson")
    body = r.text
    for f in r.json()["features"]:
        assert set(f["properties"]) == {"pnu", "address", "status", "partial"}
        assert f["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert "소유자" not in body and "ENC-SECRET" not in body
    for vid in cw["vids"].values():
        assert vid not in body
    assert r.headers["cache-control"] == "no-store"


def test_geojson_requires_admin_role(sclient, login_as, make_user, full_login, cw):
    # anonymous: never reachable
    assert sclient.get(f"{G}/parcels.geojson").status_code == 401
    assert sclient.get(f"{G}/status").status_code == 401
    assert sclient.get(f"{G}/parcels/{pnu(100)}").status_code == 401
    for role in ALL_ROLES:
        full_login(make_user(f"{role.lower()}@example.com", role=role))
        assert sclient.get(f"{G}/parcels.geojson").status_code == 200, role
        assert sclient.get(f"{G}/status").status_code == 200, role
        assert sclient.get(f"{G}/parcels/{pnu(100)}").status_code == 200, role


def test_geojson_not_exposed_publicly(sclient):
    spec = sclient.get("/openapi.json").json()["paths"]
    assert f"{G}/parcels.geojson" in spec
    assert not [p for p in spec if p.startswith("/api/public") and "gis" in p]
    assert not [p for p in spec if p.startswith("/api/public") and "geojson" in p]
    assert not [p for p in spec if "gis" in p and not p.startswith("/api/admin/gis")]
    for path in ("/api/public/parcels.geojson", "/api/public/gis/parcels.geojson"):
        assert sclient.get(path).status_code in (404, 405)


def test_bbox_filter_limit_and_validation(sclient, login_as, cw):
    login_as()
    # only the first two cells
    box_ = f"{X0 - 0.0001},{Y0 - 0.0001},{X0 + 1.6 * S},{Y0 + 2 * S}"
    st = _statuses(sclient, bbox=box_)
    assert set(st) == {"addr-agree", "addr-mixed"}
    assert len(_statuses(sclient, limit=3)) == 3
    for bad in ("1,2,3", "a,b,c,d", "1,2,3,4,5", "5,5,1,1", "nan,1,2,3", "inf,1,2,3"):
        r = sclient.get(f"{G}/parcels.geojson", params={"bbox": bad})
        assert r.status_code == 422, bad
    assert sclient.get(f"{G}/parcels.geojson", params={"limit": 20001}).status_code == 422
    assert sclient.get(f"{G}/parcels.geojson", params={"limit": 0}).status_code == 422


def test_simplify_param(sclient, login_as, cw):
    login_as()
    r = sclient.get(f"{G}/parcels.geojson", params={"simplify": 0.0001})
    assert r.status_code == 200 and len(r.json()["features"]) == 8
    assert sclient.get(f"{G}/parcels.geojson", params={"simplify": 5}).status_code == 422
    assert sclient.get(f"{G}/parcels.geojson", params={"simplify": -1}).status_code == 422


def test_geojson_query_count_is_bounded(sclient, login_as, db_session, district):
    login_as()
    counts = []
    for n in (3, 40):
        for k in range(n):
            p = add_parcel(db_session, 500 + k + 1000 * n, cell(k % 20, 10 + n))
            b, (u,) = _building(db_session, f"RB-{n}-{k}", p, units=[("A", str(k))])
            o = _owner(db_session, f"소유자{n}-{k}")
            _own(db_session, o, "UNIT", u)
        rebuild_voter_units(db_session)
        db_session.commit()
        n_stmt = []

        def hook(conn, cursor, statement, params, context, executemany):
            n_stmt.append(statement)

        eng = db_session.get_bind()
        event.listen(eng, "before_cursor_execute", hook)
        try:
            r = sclient.get(f"{G}/parcels.geojson")
        finally:
            event.remove(eng, "before_cursor_execute", hook)
        assert r.status_code == 200
        counts.append(len(n_stmt))
        # n parcels in this batch plus those from the previous batch
        assert len(r.json()["features"]) == (3 if n == 3 else 43)
    assert counts[0] == counts[1], counts  # no per-parcel queries
    assert counts[1] <= 12


def test_parcel_detail(sclient, login_as, cw, db_session):
    login_as()
    r = sclient.get(f"{G}/parcels/{pnu(101)}")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["pnu"] == pnu(101) and b["address"] == "addr-mixed" and b["status"] == "MIXED"
    assert [x["register_id"] for x in b["buildings"]] == ["R-1"]
    assert b["buildings"][0]["housing_type"] and b["buildings"][0]["household_count"] == 2
    assert {u["result"] for u in b["voter_units"]} == {"AGREE", "DISAGREE"}
    assert {u["population"] for u in b["voter_units"]} == {"LAND", "BUILDING"}
    assert sorted(o for u in b["voter_units"] for o in u["owners"]) == [
        "소유자-mixedbld", "소유자-mixedland"]
    assert "ENC-SECRET" not in r.text and "contact" not in r.text
    for u in b["voter_units"]:
        # (0012) the consent screen's row shape: members carry their own consent + version
        assert {"voter_id", "population", "result", "excluded", "owners", "members",
                "threshold"} <= set(u)
        for m in u["members"]:
            assert isinstance(m["version"], int) and "contact" not in m
    r = sclient.get(f"{G}/parcels/{pnu(105)}")  # building with a unit
    assert r.json()["buildings"][0]["units"] == [{"dong": "A", "ho": "101"}]
    assert sclient.get(f"{G}/parcels/{pnu(999)}").status_code == 404
    assert sclient.get(f"{G}/parcels/abc").status_code == 422


# ---- boundary import: rules ---------------------------------------------------------------------
def test_swapped_axes_rejected(sclient, login_as, district, db_session):
    csrf = login_as()
    swapped = Polygon([(Y0, X0), (Y0, X0 + S), (Y0 + S, X0 + S), (Y0 + S, X0)])
    r = post(sclient, csrf, "/boundary",
             {"geojson": gj(swapped), "source_doc": "d", "version": "v1"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "coordinates_out_of_range"
    assert db_session.scalar(select(func.count()).select_from(DistrictBoundary)) == 0


def test_wrong_crs_for_projected_coordinates_rejected(db_session, district):
    g = to_5186(box(X0, Y0, X0 + S, Y0 + S))
    with pytest.raises(gis.GisError) as e:  # treated as 4326 -> far out of range
        gis.import_boundary(db_session, district.id, gj(g), "d", "v1")
    assert e.value.code == "coordinates_out_of_range"


def test_polygon_promoted_to_multipolygon_and_multipolygon_accepted(db_session, district):
    gis.import_boundary(db_session, district.id, gj(cell(0, 0)), "d", "v1")
    gis.import_boundary(
        db_session, district.id, gj(MultiPolygon([cell(0, 0), cell(3, 3)])), "d", "v2")
    types = db_session.scalars(
        select(func.ST_GeometryType(DistrictBoundary.geom)).order_by(DistrictBoundary.version)
    ).all()
    assert types == ["ST_MultiPolygon", "ST_MultiPolygon"]


def test_feature_and_single_feature_collection_accepted(db_session, district):
    gis.import_boundary(db_session, district.id, feature(cell(0, 0)), "d", "v1")
    gis.import_boundary(db_session, district.id, fc(feature(cell(0, 0))), "d", "v2")
    with pytest.raises(gis.GisError) as e:
        gis.import_boundary(
            db_session, district.id, fc(feature(cell(0, 0)), feature(cell(1, 1))), "d", "v3")
    assert e.value.code == "single_feature_required"


@pytest.mark.parametrize("geom,code", [
    ({"type": "Point", "coordinates": [X0, Y0]}, "unsupported_geometry"),
    ({"type": "Polygon", "coordinates": []}, "empty_geometry"),
    ({"type": "MultiPolygon", "coordinates": []}, "empty_geometry"),
    ({"type": "Polygon", "coordinates": [[[X0, Y0], [X0, Y0], [X0, Y0]]]}, "invalid_geometry"),
    ({"type": "Polygon", "coordinates": [[["a", "b"]]]}, "invalid_geometry"),
    ({"type": "Polygon", "coordinates": "nope"}, "invalid_geometry"),
    ({"type": "Polygon", "coordinates": [[[X0, Y0], [X0 + S, Y0], [X0 + S, Y0 + S]]]},
     "invalid_geometry"),
    ({"type": "GeometryCollection", "geometries": []}, "unsupported_geometry"),
])
def test_malformed_geometries_rejected(db_session, district, geom, code):
    with pytest.raises(gis.GisError) as e:
        gis.import_boundary(db_session, district.id, geom, "d", "v1")
    assert e.value.code == code


def test_unsupported_epsg_and_crs_member(db_session, district):
    with pytest.raises(gis.GisError) as e:
        gis.import_boundary(db_session, district.id, gj(cell(0, 0)), "d", "v1",
                            declared_epsg=3857)
    assert e.value.code == "unsupported_epsg"
    g = {**gj(cell(0, 0)), "crs": {"type": "name", "properties": {"name": "EPSG:5186"}}}
    with pytest.raises(gis.GisError) as e:
        gis.import_boundary(db_session, district.id, g, "d", "v1")
    assert e.value.code == "crs_requires_declared_epsg"
    with pytest.raises(gis.GisError) as e:
        gis.import_boundary(db_session, district.id, g, "d", "v1", declared_epsg=5179)
    assert e.value.code == "crs_mismatch"


def test_too_many_vertices_rejected(db_session, district):
    import math

    n = gis.MAX_VERTICES + 1
    ring = [[X0 + 0.01 * math.cos(2 * math.pi * k / n), Y0 + 0.01 * math.sin(2 * math.pi * k / n)]
            for k in range(n)]
    ring.append(ring[0])
    with pytest.raises(gis.GisError) as e:
        gis.import_boundary(db_session, district.id,
                            {"type": "Polygon", "coordinates": [ring]}, "d", "v1")
    assert e.value.code == "too_many_vertices"


def test_body_over_10mb_rejected(sclient, login_as, district):
    csrf = login_as()
    big = "x" * (11 * 1024 * 1024)
    r = sclient.post(f"{G}/boundary", content=json.dumps({"pad": big}),
                     headers={H: csrf, "content-type": "application/json"})
    assert r.status_code == 413
    r = sclient.post(f"{G}/parcels-geojson", content=json.dumps({"pad": big}),
                     headers={H: csrf, "content-type": "application/json"})
    assert r.status_code == 413


def test_nonfinite_json_and_bad_envelope_rejected(sclient, login_as, district):
    csrf = login_as()
    r = sclient.post(f"{G}/boundary", content='{"geojson": {"x": NaN}}',
                     headers={H: csrf, "content-type": "application/json"})
    assert r.status_code == 422
    r = post(sclient, csrf, "/boundary", {"geojson": gj(cell(0, 0)), "version": "v1"})
    assert r.status_code == 422  # source_doc missing
    r = post(sclient, csrf, "/boundary",
             {"geojson": gj(cell(0, 0)), "source_doc": "d", "version": "v1", "x": 1})
    assert r.status_code == 422


def test_versions_never_overwritten_and_latest_wins(sclient, login_as, district, db_session):
    csrf = login_as()
    first = box(X0, Y0, X0 + S, Y0 + S)
    second = box(X0, Y0, X0 + 5 * S, Y0 + 5 * S)
    r1 = post(sclient, csrf, "/boundary",
              {"geojson": gj(first), "source_doc": "고시1", "version": "2026-1"})
    assert r1.status_code == 201, r1.text
    r2 = post(sclient, csrf, "/boundary",
              {"geojson": gj(second), "source_doc": "고시2", "version": "2026-2"})
    assert r2.status_code == 201
    assert (r1.json()["version"], r2.json()["version"]) == (1, 2)
    dup = post(sclient, csrf, "/boundary",
               {"geojson": gj(first), "source_doc": "x", "version": "2026-1"})
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "version_exists"
    rows = db_session.scalars(select(DistrictBoundary).order_by(DistrictBoundary.version)).all()
    assert [(r.version, r.version_label, r.source_doc) for r in rows] == [
        (1, "2026-1", "고시1"), (2, "2026-2", "고시2")]
    a1 = db_session.scalar(select(func.ST_Area(DistrictBoundary.geom)).where(
        DistrictBoundary.version == 1))
    assert a1 == pytest.approx(S * S, rel=1e-6)  # old version untouched
    assert sclient.get(f"{G}/status").json()["boundary_version"] == "2026-2"
    # identify uses the latest version
    add_parcel(db_session, 1, cell(3, 3))  # only inside the 2nd boundary
    db_session.commit()
    r = post(sclient, csrf, "/identify", {})
    assert [o["pnu"] for o in r.json()["overlaps"]] == [pnu(1)]


def test_boundary_import_audit_has_counts_only(sclient, login_as, district, db_session):
    csrf = login_as()
    post(sclient, csrf, "/boundary",
         {"geojson": gj(cell(0, 0)), "source_doc": "비밀문서명", "version": "v1"})
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "gis.boundary.import")).one()
    assert a.detail["polygons"] == 1 and a.detail["vertices"] == 5
    text_ = json.dumps(a.detail, ensure_ascii=False)
    assert "126.9" not in text_ and "비밀문서명" not in text_
    assert db_session.get(District, district.id).boundary_status == "AVAILABLE"


def test_no_fabricated_geometry_anywhere(sclient, login_as, district, db_session):
    csrf = login_as()
    add_parcel(db_session, 1, cell(0, 0))
    db_session.add(DistrictParcel(
        district_id=district.id, parcel_id=db_session.scalar(select(Parcel.id))))
    db_session.commit()
    assert sclient.get(f"{G}/status").json()["boundary"] == "UNAVAILABLE"
    r = post(sclient, csrf, "/identify", {})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "boundary_unavailable"
    with pytest.raises(gis.GisError):
        gis.identify_parcels(db_session, district.id)
    assert db_session.scalar(select(func.count()).select_from(DistrictBoundary)) == 0
    # parcels never get geometry unless imported
    assert db_session.scalar(select(func.count()).select_from(Parcel).where(
        Parcel.geom.is_not(None))) == 1


def test_district_selection_rules(sclient, login_as, db_session):
    csrf = login_as()
    assert post(sclient, csrf, "/boundary", {
        "geojson": gj(cell(0, 0)), "source_doc": "d", "version": "v"}).status_code == 404
    d1 = District(name="a", boundary_status="UNAVAILABLE")
    d2 = District(name="b", boundary_status="UNAVAILABLE")
    db_session.add_all([d1, d2])
    db_session.commit()
    r = post(sclient, csrf, "/boundary", {
        "geojson": gj(cell(0, 0)), "source_doc": "d", "version": "v"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "district_id_required"
    r = post(sclient, csrf, "/boundary", {
        "district_id": str(d2.id), "geojson": gj(cell(0, 0)), "source_doc": "d", "version": "v"})
    assert r.status_code == 201
    assert sclient.get(f"{G}/status", params={"district_id": str(d2.id)}).json()[
        "boundary"] == "AVAILABLE"
    assert sclient.get(f"{G}/status", params={"district_id": str(d1.id)}).json()[
        "boundary"] == "UNAVAILABLE"
    assert sclient.get(f"{G}/status", params={"district_id": str(uuid.uuid4())}).status_code == 404


# ---- parcel polygons import ---------------------------------------------------------------------
def test_parcels_geojson_sets_geom_for_existing_only(sclient, login_as, db_session):
    csrf = login_as()
    add_parcel(db_session, 1)
    add_parcel(db_session, 2)
    db_session.commit()
    body = {"geojson": fc(feature(cell(0, 0), pnu(1)), feature(cell(1, 0), pnu(2)),
                          feature(cell(2, 0), pnu(77)))}
    r = post(sclient, csrf, "/parcels-geojson", body)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["updated"] == 2 and b["unknown_pnu"] == [pnu(77)] and b["unknown_pnu_count"] == 1
    assert b["invalid_count"] == 0 and b["errors"] == []
    db_session.expire_all()
    got = db_session.scalars(select(Parcel).order_by(Parcel.pnu)).all()
    assert [p.geom is not None for p in got] == [True, True]
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == 2  # none created
    assert db_session.scalar(select(func.ST_GeometryType(Parcel.geom)).where(
        Parcel.pnu == pnu(1))) == "ST_MultiPolygon"
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "gis.parcels.import")).one()
    assert a.detail["updated"] == 2 and pnu(1) not in json.dumps(a.detail)


def test_parcels_geojson_5186(sclient, login_as, db_session):
    csrf = login_as()
    add_parcel(db_session, 1)
    db_session.commit()
    r = post(sclient, csrf, "/parcels-geojson", {
        "geojson": fc(feature(to_5186(cell(0, 0)), pnu(1))), "declared_epsg": 5186})
    assert r.status_code == 200, r.text
    assert db_session.scalar(select(func.ST_XMin(Parcel.geom))) == pytest.approx(X0, abs=1e-7)


def test_parcels_geojson_numeric_pnu_rejected_and_atomic(sclient, login_as, db_session):
    csrf = login_as()
    add_parcel(db_session, 1)
    add_parcel(db_session, 2)
    db_session.commit()
    body = {"geojson": fc(feature(cell(0, 0), pnu(1)), feature(cell(1, 0), int(pnu(2))))}
    r = post(sclient, csrf, "/parcels-geojson", body)
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["code"] == "invalid_features" and d["invalid_count"] == 1
    assert d["errors"] == [{"index": 1, "code": "pnu_must_be_text"}]
    assert db_session.scalar(select(func.count()).select_from(Parcel).where(
        Parcel.geom.is_not(None))) == 0  # all or nothing
    # skip_invalid applies the valid ones
    r = post(sclient, csrf, "/parcels-geojson", {**body, "skip_invalid": True})
    assert r.status_code == 200 and r.json()["updated"] == 1
    assert r.json()["invalid_count"] == 1
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Parcel).where(
        Parcel.geom.is_not(None))) == 1


def test_parcels_geojson_per_feature_errors_use_fixed_messages(sclient, login_as, db_session):
    csrf = login_as()
    add_parcel(db_session, 1)
    db_session.commit()
    bow = {"type": "Polygon", "coordinates": [[
        [X0, Y0], [X0 + S, Y0 + S], [X0 + S, Y0], [X0, Y0 + S], [X0, Y0]]]}
    feats = [
        {"type": "Feature", "properties": {"pnu": pnu(1)}, "geometry": bow},
        {"type": "Feature", "properties": {"pnu": "123"}, "geometry": gj(cell(0, 0))},
        {"type": "Feature", "properties": {}, "geometry": gj(cell(0, 0))},
        {"type": "Feature", "properties": {"pnu": pnu(1)}, "geometry": None},
        {"type": "Feature", "properties": {"pnu": pnu(3)},
         "geometry": gj(Polygon([(Y0, X0), (Y0, X0 + S), (Y0 + S, X0 + S)]))},
        {"type": "Point"},
    ]
    r = post(sclient, csrf, "/parcels-geojson", {"geojson": {"type": "FeatureCollection",
                                                             "features": feats}})
    assert r.status_code == 422
    codes = [e["code"] for e in r.json()["detail"]["errors"]]
    assert codes == ["invalid_geometry", "invalid_pnu", "pnu_missing", "duplicate_pnu",
                     "coordinates_out_of_range", "invalid_feature"]
    assert "126.9" not in r.text


def test_parcels_geojson_limits(sclient, login_as, db_session):
    csrf = login_as()
    feats = [{"type": "Feature", "properties": {"pnu": pnu(1)}, "geometry": None}] * 20001
    r = post(sclient, csrf, "/parcels-geojson", {"geojson": fc(*feats)})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "too_many_features"
    assert post(sclient, csrf, "/parcels-geojson", {
        "geojson": {"type": "Feature"}}).status_code == 422
    assert post(sclient, csrf, "/parcels-geojson", {"geojson": fc()}).status_code == 422


# ---- identify endpoint -----------------------------------------------------------------------------
def _official(db, d, ks):
    for k in ks:
        pid = db.scalar(select(Parcel.id).where(Parcel.pnu == pnu(k)))
        db.add(DistrictParcel(district_id=d.id, parcel_id=pid))
    db.commit()


def test_identify_comparison_buckets_and_no_persistence(
    sclient, login_as, district, grid, db_session
):
    csrf = login_as()
    _official(db_session, district, [0, 1, 8, 11])  # 8: no spatial hit, 11: no geometry
    audits = db_session.scalar(select(func.count()).select_from(AuditLog))
    r = post(sclient, csrf, "/identify", {})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["matched"] == [pnu(0), pnu(1)]
    assert b["only_in_official"] == [pnu(8), pnu(11)]
    assert b["only_in_spatial"] == [pnu(3), pnu(4), pnu(9)]
    by = {o["pnu"]: o for o in b["overlaps"]}
    assert by[pnu(9)]["partial"] is True and by[pnu(0)]["partial"] is False
    assert b["areas_applied"] is None and b["boundary_version"] == "v1"
    # nothing persisted by default (no rows, no audit)
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == audits
    assert db_session.scalar(select(func.count()).select_from(DistrictParcel).where(
        DistrictParcel.included_area_m2.is_not(None))) == 0
    assert db_session.scalar(select(func.count()).select_from(DistrictParcel)) == 4


def test_identify_apply_areas_writes_matched_only_and_never_creates_links(
    sclient, login_as, district, grid, db_session
):
    csrf = login_as()
    _official(db_session, district, [0, 1, 8, 11])
    r = post(sclient, csrf, "/identify", {"apply_areas": True})
    assert r.status_code == 200, r.text
    assert r.json()["areas_applied"] == 2
    db_session.expire_all()
    got = {p: a for p, a in db_session.execute(
        select(Parcel.pnu, DistrictParcel.included_area_m2)
        .join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id))}
    assert float(got[pnu(0)]) == pytest.approx(area(cell(0, 0)), abs=0.01)
    assert got[pnu(1)] is not None
    assert got[pnu(8)] is None and got[pnu(11)] is None
    assert db_session.scalar(select(func.count()).select_from(DistrictParcel)) == 4
    a = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "gis.identify.apply_areas")).one()
    assert a.detail == {"updated": 2}
    st = sclient.get(f"{G}/status").json()
    assert st == {"boundary": "AVAILABLE", "boundary_version": "v1",
                  "parcels_with_geometry": 11, "official_parcels": 4, "spatial_matched": 2}


def test_included_area_is_decimal_two_places(db_session, district, grid):
    res = gis.identify_parcels(db_session, district.id)
    assert all(isinstance(o.included_area_m2, Decimal) for o in res)
    assert all(o.included_area_m2.as_tuple().exponent >= -2 for o in res)


# ---- roles & feature flag ----------------------------------------------------------------------------
@pytest.mark.parametrize("role", ALL_ROLES)
def test_gis_write_role_matrix(sclient, login_as, district, role):
    csrf = login_as(role)
    ok = role in ("ADMIN", "SUPER_ADMIN")
    r = post(sclient, csrf, "/boundary", {
        "geojson": gj(cell(0, 0)), "source_doc": "d", "version": "v"})
    assert (r.status_code == 201) if ok else (r.status_code == 403)
    r = post(sclient, csrf, "/parcels-geojson", {"geojson": fc(feature(cell(0, 0), pnu(1)))})
    assert (r.status_code == 200) if ok else (r.status_code == 403)
    r = post(sclient, csrf, "/identify", {})
    assert (r.status_code == 200) if ok else (r.status_code == 403)


@pytest.fixture
def flag_off(monkeypatch):
    monkeypatch.setenv("FEATURE_MAP", "false")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def test_feature_map_defaults_to_true():
    assert get_settings().feature_map is True


def test_map_feature_flag_off_returns_404(sclient, login_as, district, flag_off):
    csrf = login_as()
    for method, path, body in [
        ("get", "/status", None), ("get", "/parcels.geojson", None),
        ("get", f"/parcels/{pnu(1)}", None),
        ("post", "/boundary", {"geojson": gj(cell(0, 0)), "source_doc": "d", "version": "v"}),
        ("post", "/parcels-geojson", {"geojson": fc(feature(cell(0, 0), pnu(1)))}),
        ("post", "/identify", {}),
    ]:
        if method == "get":
            r = sclient.get(f"{G}{path}")
        else:
            r = sclient.post(f"{G}{path}", json=body, headers={H: csrf})
        assert r.status_code == 404, (path, r.status_code)
    # other areas stay up
    assert sclient.get("/api/admin/districts").status_code == 200


def test_feature_flag_hides_routes_even_when_anonymous(sclient, flag_off):
    assert sclient.get(f"{G}/status").status_code == 404


def test_excluded_unit_does_not_change_status_of_live_units(sclient, login_as, db_session):
    login_as()
    p = add_parcel(db_session, 700, cell(0, 0), address="addr-ex")
    b1, _ = _building(db_session, "RX-1", p)
    b2, _ = _building(db_session, "RX-2", p)
    ox = _owner(db_session, "제외", unknown=True)
    oa = _owner(db_session, "찬성")
    od = _owner(db_session, "반대")
    _own(db_session, ox, "LAND", p)
    _own(db_session, oa, "BUILDING", b1)
    rebuild_voter_units(db_session)
    _intent(db_session, oa, Intent.AGREE)
    db_session.commit()
    assert _statuses(sclient)["addr-ex"]["status"] == "ALL_AGREE"
    _own(db_session, od, "BUILDING", b2)
    rebuild_voter_units(db_session)
    _intent(db_session, oa, Intent.AGREE)
    _intent(db_session, od, Intent.DISAGREE)
    db_session.commit()
    assert _statuses(sclient)["addr-ex"]["status"] == "MIXED"


# ---- boundary.geojson (Task 16) ----------------------------------------------------------------
def test_boundary_geojson_404_when_none(sclient, login_as, district):
    login_as()
    r = sclient.get(f"{G}/boundary.geojson")
    assert r.status_code == 404 and r.json() == {"detail": "boundary_unavailable"}


def test_boundary_geojson_404_without_any_district(sclient, login_as):
    login_as()
    r = sclient.get(f"{G}/boundary.geojson")
    assert r.status_code == 404 and r.json() == {"detail": "boundary_unavailable"}


def test_boundary_geojson_returns_latest_version(sclient, login_as, district, db_session):
    login_as()
    set_boundary(db_session, district, box(X0, Y0, X0 + S, Y0 + S), version="v1", source="문서1")
    set_boundary(db_session, district, box(X0, Y0, X0 + 2 * S, Y0 + 2 * S), version="v2",
                 source="문서2")
    r = sclient.get(f"{G}/boundary.geojson")
    assert r.status_code == 200
    f = r.json()
    assert f["type"] == "Feature" and f["geometry"]["type"] == "MultiPolygon"
    assert f["properties"] == {"version": 2, "version_label": "v2", "source_doc": "문서2"}
    xs = [c[0] for poly in f["geometry"]["coordinates"] for ring in poly for c in ring]
    ys = [c[1] for poly in f["geometry"]["coordinates"] for ring in poly for c in ring]
    # exactly the imported ring: never buffered or fabricated
    assert (min(xs), max(xs)) == pytest.approx((X0, X0 + 2 * S))
    assert (min(ys), max(ys)) == pytest.approx((Y0, Y0 + 2 * S))
    assert r.headers["cache-control"] == "no-store"


def test_boundary_geojson_role_gate(sclient, login_as, make_user, full_login, district, db_session):
    assert sclient.get(f"{G}/boundary.geojson").status_code == 401
    set_boundary(db_session, district, cell(0, 0))
    for role in ALL_ROLES:
        full_login(make_user(f"{role.lower()}@example.com", role=role))
        assert sclient.get(f"{G}/boundary.geojson").status_code == 200, role


def test_boundary_geojson_flag_off_404(sclient, login_as, district, db_session, flag_off):
    set_boundary(db_session, district, cell(0, 0))
    login_as()
    r = sclient.get(f"{G}/boundary.geojson")
    assert r.status_code == 404 and r.json() != {"detail": "boundary_unavailable"}
