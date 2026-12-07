from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.integrations.templates import VERIFIED_TEMPLATES
from app.models import (
    ApiConnection,
    ApiSyncLog,
    Building,
    BuildingParcel,
    District,
    DistrictParcel,
    HousingType,
    Parcel,
    ServiceKind,
    Source,
)
from app.security.crypto import encrypt
from app.services import consent_service
from app.services.sync_service import district_sync_lock_id

DASH = "/api/admin/dashboard"
H = "X-CSRF-Token"
KEY = "DASHBOARD-SECRET-KEY-0123456789"
ROLES = ("SUPER_ADMIN", "ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY")


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        u = make_user(f"{role.lower()}-dash@example.com", role=role)
        return full_login(u)

    return _go


def _conn(db, kind, key=KEY, enabled=True, **kw):
    kw.setdefault("endpoint", "https://svc.example/api")
    c = ApiConnection(
        service_kind=kind, provider="p", service_name=kind.value,
        key_encrypted=encrypt(key) if key else None, enabled=enabled, **kw,
    )
    db.add(c)
    db.flush()
    return c


def _by_kind(body):
    return {c["service_kind"]: c for c in body["connections"]}


def test_dashboard_requires_admin_role(sclient, login_as):
    assert sclient.get(DASH).status_code == 401
    for role in ROLES:
        login_as(role)
        r = sclient.get(DASH)
        assert r.status_code == 200, (role, r.text)
        sclient.cookies.clear()


def test_dashboard_shows_not_configured_when_no_key(sclient, login_as, db_session):
    login_as()
    body = sclient.get(DASH).json()
    kinds = _by_kind(body)
    for k in ("ADDRESS", "BUILDING_REGISTER", "LAND_REGISTER"):
        assert kinds[k]["status"] == "NOT_CONFIGURED"
        assert kinds[k]["last_sync_at"] is None and kinds[k]["last_error"] is None
    _conn(db_session, ServiceKind.BUILDING_REGISTER, key=None, last_test_ok=True,
          last_test_at=datetime.now(UTC))
    assert _by_kind(sclient.get(DASH).json())["BUILDING_REGISTER"]["status"] == "NOT_CONFIGURED"
    assert body["boundary"] == "UNAVAILABLE"
    assert body["latest_snapshot"] is None


def test_dashboard_reports_connection_status_and_counts(sclient, login_as, db_session):
    login_as("READ_ONLY")
    now = datetime.now(UTC)
    _conn(db_session, ServiceKind.ADDRESS, last_test_ok=True, last_test_at=now, status="OK")
    bld = _conn(db_session, ServiceKind.BUILDING_REGISTER, last_test_ok=True,
                last_test_at=now - timedelta(hours=2), status="OK")
    db_session.add(ApiSyncLog(
        connection_id=bld.id, started_at=now - timedelta(minutes=5), finished_at=now,
        ok=False, fetched=0, error=f"FatalAdapterError: auth_failed:30 key={KEY}",
    ))
    _conn(db_session, ServiceKind.LAND_REGISTER)  # enabled + key but never tested/synced
    _conn(db_session, ServiceKind.MOCK, key=None, endpoint="mock://local")

    p1 = Parcel(pnu="9999910100100010000", source=Source.API)
    p2 = Parcel(pnu="9999910100100020000", source=Source.IMPORT, no_building_at=now)
    p3 = Parcel(pnu="9999910100100030000", source=Source.MANUAL)  # unmatched
    p4 = Parcel(pnu="9999910100100040000", source=Source.MOCK)  # unmatched
    db_session.add_all([p1, p2, p3, p4])
    b1 = Building(register_id="DASH-1", source=Source.API)  # UNCLASSIFIED
    b2 = Building(register_id="DASH-2", source=Source.API, housing_type=HousingType.MULTI_UNIT)
    db_session.add_all([b1, b2])
    db_session.flush()
    db_session.add(BuildingParcel(building_id=b1.id, parcel_id=p1.id))
    db_session.flush()
    consent_service.recalculate(db_session)
    db_session.flush()

    r = sclient.get(DASH)
    assert r.status_code == 200, r.text
    body = r.json()
    kinds = _by_kind(body)
    assert kinds["ADDRESS"]["status"] == "CONNECTED"
    assert kinds["BUILDING_REGISTER"]["status"] == "ERROR"  # latest event (sync) failed
    assert "auth_failed" in kinds["BUILDING_REGISTER"]["last_error"]
    assert kinds["BUILDING_REGISTER"]["last_sync_at"] is not None
    assert kinds["LAND_REGISTER"]["status"] == "NOT_CONFIGURED"
    assert kinds["MOCK"]["status"] == "NOT_CONFIGURED"  # needs no key, but never run yet
    assert body["counts_by_source"] == {"MOCK": 1, "IMPORT": 1, "API": 3, "MANUAL": 1}
    assert body["counts_by_source_detail"]["parcels"]["API"] == 1
    assert body["counts_by_source_detail"]["buildings"]["API"] == 2
    assert body["unclassified_buildings"] == 1
    assert body["unmatched_parcels"] == 2
    assert body["boundary"] == "UNAVAILABLE"
    snap = body["latest_snapshot"]
    assert snap is not None and snap["provisional"] is True
    # (0012) two rates side by side, never a combined one
    assert set(snap) >= {"as_of", "provisional", "building_rate", "land_rate"}
    assert not {"denominator", "intent_rate", "official_rate"} & set(snap)
    for k in ("building_rate", "land_rate"):
        assert set(snap[k]) >= {"denominator", "intent_rate", "official_rate", "provisional",
                                "reasons", "target", "target_reached", "counts_by_result"}
    assert KEY not in r.text


def test_dashboard_error_after_failed_test_and_recovery_after_success(
    sclient, login_as, db_session
):
    login_as()
    now = datetime.now(UTC)
    c = _conn(db_session, ServiceKind.LAND_REGISTER, last_test_ok=False, last_test_at=now,
              last_test_message="FatalAdapterError: INVALID_KEY", status="FAILED")
    assert _by_kind(sclient.get(DASH).json())["LAND_REGISTER"]["status"] == "ERROR"
    db_session.add(ApiSyncLog(connection_id=c.id, started_at=now + timedelta(seconds=1),
                              finished_at=now + timedelta(seconds=2), ok=True, fetched=3))
    db_session.flush()
    k = _by_kind(sclient.get(DASH).json())["LAND_REGISTER"]
    assert k["status"] == "CONNECTED" and k["last_error"] is None
    c.enabled = False
    db_session.flush()
    assert _by_kind(sclient.get(DASH).json())["LAND_REGISTER"]["status"] == "NOT_CONFIGURED"


def test_dashboard_boundary_available(sclient, login_as, db_session):
    from app.models import DistrictBoundary

    login_as()
    d = District(name="경계 있음")
    db_session.add(d)
    db_session.flush()
    db_session.add(DistrictBoundary(
        district_id=d.id, version_label="1",
        geom="SRID=4326;MULTIPOLYGON(((127 37,127.001 37,127.001 37.001,127 37)))",
    ))
    db_session.flush()
    assert sclient.get(DASH).json()["boundary"] == "AVAILABLE"


def test_templates_contain_only_verified_entries(sclient, login_as):
    login_as("READ_ONLY")
    r = sclient.get("/api/admin/connections/templates")
    assert r.status_code == 200
    body = r.json()
    assert {t["service_kind"] for t in body} == {"ADDRESS", "BUILDING_REGISTER", "LAND_REGISTER"}
    for t in body:
        assert set(t) == {"service_kind", "display_name", "official_spec_url",
                          "application_url", "suggested_endpoint", "notes",
                          "extra_params_keys"}
        assert t["extra_params_keys"] == (["domain"] if t["service_kind"] == "LAND_REGISTER" else [])
        assert t["official_spec_url"].startswith("https://")
        ep = t["suggested_endpoint"]
        assert ep is None or (ep.startswith("https://") and "?" not in ep)
    assert len(VERIFIED_TEMPLATES) == len(body)
    assert all(t.verified for t in VERIFIED_TEMPLATES)
    assert sclient.get("/api/admin/connections/templates").status_code == 200
    sclient.cookies.clear()
    assert sclient.get("/api/admin/connections/templates").status_code == 401


# ---- district sync endpoint --------------------------------------------------------------
def _district(db, with_parcel=False):
    d = District(name="동기화 구역")
    db.add(d)
    db.flush()
    if with_parcel:
        p = Parcel(pnu="9999910100100770000", source=Source.IMPORT)
        db.add(p)
        db.flush()
        db.add(DistrictParcel(district_id=d.id, parcel_id=p.id))
        db.flush()
    return d


def test_sync_district_endpoint_roles_and_report(sclient, login_as, db_session):
    d = _district(db_session)
    csrf = login_as("DATA_ENTRY")
    assert sclient.post(f"/api/admin/connections/sync-district/{d.id}", headers={H: csrf}).status_code == 403
    sclient.cookies.clear()
    csrf = login_as("ADMIN")
    r = sclient.post(f"/api/admin/connections/sync-district/{d.id}", headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "no_target_parcels"
    r = sclient.post("/api/admin/connections/sync-district/00000000-0000-0000-0000-000000000000",
                     headers={H: csrf})
    assert r.status_code == 404
    d2 = _district(db_session, with_parcel=True)
    r = sclient.post(f"/api/admin/connections/sync-district/{d2.id}", headers={H: csrf})
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(body["missing_connection"]) == ["ADDRESS", "BUILDING_REGISTER", "LAND_REGISTER"]
    from app.models import AuditLog

    assert db_session.scalar(select(AuditLog).where(AuditLog.action == "district.sync")) is not None


def test_sync_district_endpoint_409_while_running(sclient, login_as, db_session, engine):
    from sqlalchemy import text

    from app.integrations.runner import sync_lock_key

    d = _district(db_session)
    csrf = login_as("SUPER_ADMIN")
    key = sync_lock_key(district_sync_lock_id())
    with engine.connect() as other:
        assert other.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar()
        try:
            r = sclient.post(f"/api/admin/connections/sync-district/{d.id}", headers={H: csrf})
            assert r.status_code == 409 and r.json()["detail"] == "sync_in_progress"
        finally:
            other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})


def test_plain_sync_rejected_for_district_only_adapters(sclient, login_as, db_session):
    csrf = login_as("SUPER_ADMIN")
    c = _conn(db_session, ServiceKind.BUILDING_REGISTER)
    r = sclient.post(f"/api/admin/connections/{c.id}/sync", headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "use_district_sync"


# ---- (A) re-runnable building-name fill (names step only) -----------------------------------
def test_fill_building_names_endpoint_roles_scope_and_report(sclient, login_as, db_session):
    d = _district(db_session, with_parcel=True)
    url = f"/api/admin/connections/fill-building-names/{d.id}"
    csrf = login_as("DATA_ENTRY")
    assert sclient.post(url, headers={H: csrf}).status_code == 403
    sclient.cookies.clear()
    csrf = login_as("ADMIN")
    r = sclient.post(url, headers={H: csrf})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["steps"] == ["names"]
    assert body["missing_connection"] == ["ADDRESS"]  # only the 주소 API is needed
    assert body["names"] == {"filled": 0, "filled_exact": 0, "filled_lot": 0, "ambiguous": 0, "unmatched": 0,
                             "lots_searched": 0, "lots_with_results": 0, "lots_with_one_name": 0,
                             "lots_with_several_names": 0, "generic_name": 0}
    r = sclient.post(f"{url}?building_id=00000000-0000-0000-0000-000000000000", headers={H: csrf})
    assert r.status_code == 404 and r.json()["detail"] == "building_not_found"
    r = sclient.post("/api/admin/connections/fill-building-names/00000000-0000-0000-0000-000000000000",
                     headers={H: csrf})
    assert r.status_code == 404


# ---- (I) honest household metrics on the admin dashboard -----------------------------------------
def test_dashboard_household_metrics_are_register_figures_plus_imported_units(sclient, login_as, db_session):
    from app.models import Building, BuildingUnit

    a = Building(register_id="H-A", household_count=0, dwelling_count=0)
    b = Building(register_id="H-B", household_count=6, dwelling_count=None)
    db_session.add_all([a, b])
    db_session.flush()
    db_session.add_all([BuildingUnit(building_id=b.id, ho=h) for h in ("101", "102")])
    db_session.commit()
    login_as("READ_ONLY")
    h = sclient.get("/api/admin/dashboard").json()["households"]
    assert h == {"households": 6, "households_unknown_buildings": 0, "households_zero_buildings": 1,
                 "dwellings": None, "dwellings_unknown_buildings": 1,
                 "exclusive_units": 2, "exclusive_units_buildings": 1}


# ---- (J) work queue, coverage and recent activity (counts only, no personal data) -----------------
def test_dashboard_coverage_work_and_recent_activity(sclient, login_as, db_session):
    from datetime import UTC, datetime, timedelta

    from app.models import AssetType, BuildingUnit, ImportBatch, Owner
    from tests import factories as f

    o = f.owner(db_session, "홍길동")
    p1 = f.parcel(db_session, "1" * 19, o)
    p2 = f.parcel(db_session, "2" * 19)
    p1.geom = "SRID=4326;MULTIPOLYGON(((127 37,127.001 37,127.001 37.001,127 37.001,127 37)))"
    f.official_list(db_session, p1, p2, confirmed=False)
    named = f.building(db_session, "W-1", p1, name="가빌라")
    f.building(db_session, "W-2", p2)
    u1 = BuildingUnit(building_id=named.id, ho="101")
    u2 = BuildingUnit(building_id=named.id, ho="102")
    db_session.add_all([u1, u2])
    db_session.flush()
    f.own(db_session, o, AssetType.UNIT, u1)
    db_session.add(Owner(display_name="임시 101호 소유자(미확인)", is_provisional=True))
    c = _conn(db_session, ServiceKind.ADDRESS)
    now = datetime.now(UTC)
    db_session.add(ApiSyncLog(connection_id=c.id, started_at=now - timedelta(minutes=5), finished_at=now,
                              ok=False, fetched=12, error="auth_failed:401 key=SECRET"))
    db_session.add(ImportBatch(kind="owners", filename="홍길동_명부.xlsx", status="APPROVED",
                               summary={"rows": 10, "valid": 9, "errors": [{"row": 3, "value": "010-1234-5678"}]}))
    db_session.commit()
    login_as("READ_ONLY")
    body = sclient.get("/api/admin/dashboard").json()
    assert body["coverage"] == {"parcels": 2, "parcels_with_geom": 1, "buildings": 2, "buildings_named": 1,
                                "units": 2, "unit_buildings": 1, "owners": 2, "owners_provisional": 1}
    w = body["work"]
    assert w["parcel_list_status"] == "UNCONFIRMED" and w["units_without_owner"] == 1
    assert isinstance(w["validation_warnings"], int) and isinstance(w["validation_blockers"], int)
    (s,) = body["recent_activity"]["syncs"]
    assert (s["service_kind"], s["ok"], s["fetched"]) == ("ADDRESS", False, 12) and "error" not in s
    (i,) = body["recent_activity"]["imports"]
    assert (i["kind"], i["status"], i["rows"], i["valid"]) == ("owners", "APPROVED", 10, 9)
    text = str(body)
    assert "홍길동" not in text and "SECRET" not in text and "filename" not in str(i)  # no personal data / files / secrets


def test_dashboard_work_list_missing_and_empty_activity(sclient, login_as):
    login_as()
    body = sclient.get("/api/admin/dashboard").json()
    assert body["work"]["parcel_list_status"] == "MISSING"
    assert body["recent_activity"] == {"syncs": [], "imports": []}
    assert body["coverage"]["parcels"] == 0 and body["coverage"]["units"] == 0


def test_dashboard_snapshot_carries_the_unified_rate(sclient, db_session, make_user, full_login):
    """통합 동의율 (건물 + 순수 토지, 사람 단위) is part of the dashboard snapshot, next to the two rates."""
    from app.engine.types import Intent
    from app.models import AssetType
    from tests import factories as f

    db = db_session
    x = f.owner(db, "갑")
    pure = f.parcel(db, "1111018200100010000", x, jimok="대")
    lot = f.parcel(db, "1111018200100050000", jimok="대")
    b = f.building(db, "R-V", lot)
    u = f.unit(db, b, "101")
    f.own(db, x, AssetType.UNIT, u)
    f.official_list(db, pure, lot)
    f.approve_policy_land(db)
    f.set_intent(db, x, Intent.AGREE, verified=True)
    f.rebuild_and_recalc(db)
    db.commit()
    full_login(make_user("a@example.com", role="ADMIN"))
    snap = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    uni = snap["unified_rate"]
    assert uni["basis"] == "PERSON_UNIFIED"
    assert (uni["denominator"], uni["intent_agree"], uni["denominator_all"]) == (1, 1, 1)
    assert {t["key"] for t in uni["targets"]} >= {"LEGAL_30", "LEGAL_MAJORITY", "COMMITTEE_FINAL"}
