"""(E) Explicit 'Fetch parcel shapes' action: polygons for the district's 편입 필지 from the V-World
2D 데이터 API (LAND_REGISTER connection reused), validated, stored as Parcel.geom with
geom_source API_VWORLD_CBND. Dry run writes nothing. Never touches the official boundary."""
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select

from app.integrations.cadastral import CadastralAdapter
from app.models import (
    ApiConnection,
    AuditLog,
    District,
    DistrictBoundary,
    DistrictParcel,
    Parcel,
    ServiceKind,
    Source,
)
from app.security.crypto import encrypt
from app.services.parcel_shapes import fetch_parcel_shapes
from tests.integration.apifakes import LAND_URL, PNU_A, PNU_B, PNU_C, Clock, FakeServer, public_dns
from tests.integration.test_cadastral import RING, feature, ok
from tests.leaks import has_token

KEY = "LAND-KEY-eeee3333ffff"
SWAPPED = [[y, x] for x, y in RING]  # lat,lon: the axis-order mistake
BOWTIE = [[126.9605, 37.6038], [126.9607, 37.6040], [126.9607, 37.6038], [126.9605, 37.6040], [126.9605, 37.6038]]


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _conn(db, tested_ok=True):
    c = ApiConnection(service_kind=ServiceKind.LAND_REGISTER, provider="vworld", service_name="land",
                      endpoint=LAND_URL, key_encrypted=encrypt(KEY), enabled=True,
                      extra_params={"domain": "localhost"}, last_test_ok=tested_ok,
                      status="OK" if tested_ok else "FAILED")
    db.add(c)
    db.flush()
    return c


def _district(db, pnus, areas=None):
    d = District(name="윤곽 구역")
    db.add(d)
    db.flush()
    for pnu in pnus:
        p = Parcel(pnu=pnu, source=Source.IMPORT, area_m2=(areas or {}).get(pnu))
        db.add(p)
        db.flush()
        db.add(DistrictParcel(district_id=d.id, parcel_id=p.id))
    db.flush()
    return d


def _server(by_pnu):
    srv = FakeServer()

    def h(q):
        pnu = q["attrFilter"].split(":=:")[1]
        return by_pnu.get(pnu, {"response": {"status": "NOT_FOUND"}})

    srv.route("/req/data", h)
    return srv


def _run(db, d, srv, **kw):
    clock = Clock()
    adapter = CadastralAdapter(transport=srv.transport, min_interval_s=0, sleep=clock.sleep, now=clock.now)
    return fetch_parcel_shapes(db, d.id, None, adapter=adapter, sleep=clock.sleep, now=clock.now, **kw)


def _geom(db, pnu):
    return db.execute(select(func.ST_AsText(Parcel.geom), Parcel.geom_source)
                      .where(Parcel.pnu == pnu)).one()


# The test ring is about 17.6 m x 22.2 m (~392 m²).
def test_dry_run_reports_counts_and_writes_nothing(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A, PNU_B])
    srv = _server({PNU_A: ok([feature(PNU_A)])})
    rep = _run(db_session, d, srv, dry_run=True)
    assert rep["dry_run"] is True and rep["status"] == "ok"
    assert (rep["would_update"], rep["not_found"], rep["updated"]) == (1, 1, 0)
    assert _geom(db_session, PNU_A) == (None, None)
    (a,) = db_session.scalars(select(AuditLog).where(AuditLog.action == "gis.parcels.fetch_shapes")).all()
    assert a.detail["dry_run"] is True and a.detail["would_update"] == 1
    assert srv.params(0)["crs"] == "EPSG:4326" and srv.params(0)["domain"] == "localhost"


def test_apply_stores_validated_geometry_with_its_source_and_is_idempotent(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A, PNU_B], areas={PNU_A: Decimal("390.00")})
    srv = _server({PNU_A: ok([feature(PNU_A)]), PNU_B: ok([feature(PNU_B, gtype="Polygon")])})
    rep = _run(db_session, d, srv, dry_run=False)
    assert rep["updated"] == 2 and rep["invalid"] == [] and rep["area_warnings"] == []
    wkt, src = _geom(db_session, PNU_A)
    assert wkt.startswith("MULTIPOLYGON(((126.9605 37.6038") and src == "API_VWORLD_CBND"
    assert _geom(db_session, PNU_B)[0].startswith("MULTIPOLYGON")  # Polygon -> MultiPolygon
    rep2 = _run(db_session, d, srv, dry_run=False)
    assert rep2["updated"] == 0 and rep2["unchanged"] == 2
    # no property of the response (jiga 공시지가 3026000, addr …) is stored or logged
    dump = " ".join(str(a.detail) for a in db_session.scalars(select(AuditLog)))
    assert not has_token(dump, "3026000") and "가상시" not in dump
    assert db_session.scalar(select(func.count()).select_from(DistrictBoundary)) == 0


def test_register_area_far_from_polygon_area_is_a_warning_only(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A], areas={PNU_A: Decimal("100.00")})
    rep = _run(db_session, d, _server({PNU_A: ok([feature(PNU_A)])}), dry_run=False)
    (w,) = rep["area_warnings"]
    assert w["pnu"] == PNU_A and w["register_m2"] == 100.0 and 380 < w["polygon_m2"] < 400
    p = db_session.scalar(select(Parcel).where(Parcel.pnu == PNU_A))
    assert p.area_m2 == Decimal("100.00")  # the register area is never overwritten
    assert rep["updated"] == 1


@pytest.mark.parametrize(("coords", "code"), [
    ([[SWAPPED]], "axis_order_suspected"),
    ([[BOWTIE]], "invalid_geometry"),
    ([[[[126.9, 37.6], [126.91, 37.6], [126.9, 37.6]]]], "invalid_geometry"),
])
def test_invalid_geometry_is_reported_and_not_stored(db_session, coords, code):
    _conn(db_session)
    d = _district(db_session, [PNU_A])
    rep = _run(db_session, d, _server({PNU_A: ok([feature(PNU_A, coords=coords)])}), dry_run=False)
    assert rep["invalid"] == [{"pnu": PNU_A, "code": code}] and rep["updated"] == 0
    assert _geom(db_session, PNU_A) == (None, None)


def test_a_file_imported_geometry_is_kept(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A])
    p = db_session.scalar(select(Parcel).where(Parcel.pnu == PNU_A))
    p.geom = func.ST_GeomFromText("MULTIPOLYGON(((126.96 37.60,126.961 37.60,126.961 37.601,126.96 37.60)))", 4326)
    p.geom_source = "FILE"
    db_session.flush()
    rep = _run(db_session, d, _server({PNU_A: ok([feature(PNU_A)])}), dry_run=False)
    assert rep["kept_file"] == 1 and rep["updated"] == 0
    assert _geom(db_session, PNU_A)[1] == "FILE"


def test_requires_a_tested_land_register_connection(db_session):
    _conn(db_session, tested_ok=False)
    d = _district(db_session, [PNU_A])
    srv = _server({})
    rep = _run(db_session, d, srv, dry_run=True)
    assert rep["status"] == "connection_not_ready" and srv.requests == []


def test_fatal_error_stops_and_breaker_opens_after_repeated_failures(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    srv = FakeServer()
    srv.route("/req/data", {"response": {"status": "ERROR", "error": {"level": "2", "code": "INVALID_KEY", "text": "x"}}})
    rep = _run(db_session, d, srv, dry_run=False)
    assert rep["status"] == "stopped" and len(srv.requests) == 1 and rep["errors"][0]["pnu"] == PNU_A
    srv.route("/req/data", httpx.Response(400, text="bad"))
    d2 = _district(db_session, [f"99999101001{n:08d}" for n in range(7)])
    rep = _run(db_session, d2, srv, dry_run=False)
    assert rep["status"] == "stopped" and len(rep["errors"]) == 5  # BREAKER_THRESHOLD
