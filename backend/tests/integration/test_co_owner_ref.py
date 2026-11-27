"""(D') Explicit '공유지연명(참고)' action: per 편입 필지, the number of 공유인 and the 소유구분 class
from V-World cnrdlnList (LAND_REGISTER connection reused). Counts only; never owners."""
import httpx
import pytest
from sqlalchemy import func, select

from app.integrations.co_owner import CoOwnerAdapter
from app.models import AuditLog, Owner, Ownership, Parcel
from app.services.co_owner_ref import fetch_co_owner_refs
from tests.integration.apifakes import PNU_A, PNU_B, PNU_C, Clock, FakeServer, public_dns
from tests.integration.test_co_owner import NO_RECORD, ok, rec
from tests.integration.test_parcel_shapes import _conn, _district
from tests.leaks import has_token

PATH = "/ned/data/cnrdlnList"


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _server(by_pnu):
    srv = FakeServer()
    srv.route(PATH, lambda q: by_pnu.get(q["pnu"], NO_RECORD))
    return srv


def _run(db, d, srv, **kw):
    clock = Clock()
    adapter = CoOwnerAdapter(transport=srv.transport, min_interval_s=0, sleep=clock.sleep, now=clock.now)
    return fetch_co_owner_refs(db, d.id, None, adapter=adapter, sleep=clock.sleep, now=clock.now, **kw)


def _ref(db, pnu):
    return db.execute(select(Parcel.parcel_co_owner_count, Parcel.parcel_ownership_class,
                             Parcel.parcel_owner_ref_source, Parcel.parcel_owner_ref_at.is_not(None))
                      .where(Parcel.pnu == pnu)).one()


def test_dry_run_reports_counts_and_writes_nothing(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A, PNU_B])
    srv = _server({PNU_A: ok([rec("000001"), rec("000002")])})
    rep = _run(db_session, d, srv, dry_run=True)
    assert rep["dry_run"] is True and rep["status"] == "ok"
    assert (rep["found"], rep["no_data"], rep["would_update"], rep["updated"]) == (1, 1, 2, 0)
    assert rep["by_class"] == {"INDIVIDUAL": 1}
    assert _ref(db_session, PNU_A) == (None, None, None, False)
    (a,) = db_session.scalars(select(AuditLog).where(AuditLog.action == "connections.co_owner_ref.fetch")).all()
    assert a.detail["dry_run"] is True and a.detail["found"] == 1


def test_apply_stores_only_counts_and_class_and_is_idempotent(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    srv = _server({PNU_A: ok([rec("000001"), rec("000002"), rec("000003")]),
                   PNU_B: ok([rec("000001", "2", "국유지", pnu=PNU_B)])})
    rep = _run(db_session, d, srv, dry_run=False)
    assert rep["updated"] == 3 and rep["errors"] == []
    assert _ref(db_session, PNU_A) == (3, "INDIVIDUAL", "API_VWORLD_CNRDLN", True)
    assert _ref(db_session, PNU_B) == (1, "STATE", "API_VWORLD_CNRDLN", True)
    assert _ref(db_session, PNU_C) == (None, None, "API_VWORLD_CNRDLN", True)  # checked, no data
    rep2 = _run(db_session, d, srv, dry_run=False)
    assert rep2["updated"] == 0 and rep2["unchanged"] == 3
    # never creates owners / ownerships; nothing per co-owner is stored or logged
    assert db_session.scalar(select(func.count()).select_from(Owner)) == 0
    assert db_session.scalar(select(func.count()).select_from(Ownership)) == 0
    dump = " ".join(str(a.detail) for a in db_session.scalars(select(AuditLog)))
    assert not has_token(dump, "000002") and "가상시" not in dump and not has_token(dump, PNU_A)


def test_no_extra_fields_are_stored_anywhere(db_session):
    """Every column the action may change is one of the four reference columns."""
    _conn(db_session)
    d = _district(db_session, [PNU_A])
    before = {c.name: v for c, v in zip(Parcel.__table__.columns, db_session.execute(
        select(*Parcel.__table__.columns).where(Parcel.pnu == PNU_A)).one())}
    _run(db_session, d, _server({PNU_A: ok([rec("000001"), rec("000002", "06", "법인")])}), dry_run=False)
    db_session.expire_all()
    after = {c.name: v for c, v in zip(Parcel.__table__.columns, db_session.execute(
        select(*Parcel.__table__.columns).where(Parcel.pnu == PNU_A)).one())}
    changed = {k for k in before if before[k] != after[k]}
    assert changed <= {"parcel_co_owner_count", "parcel_ownership_class", "parcel_owner_ref_at",
                       "parcel_owner_ref_source", "updated_at"}
    assert after["parcel_ownership_class"] == "MIXED"


def test_unknown_class_keeps_the_raw_code_in_the_report(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A])
    rep = _run(db_session, d, _server({PNU_A: ok([rec("000001", "42", "새로운구분")])}), dry_run=True)
    assert rep["by_class"] == {"UNKNOWN": 1} and rep["unknown_codes"] == ["42"]


def test_requires_a_tested_land_register_connection(db_session):
    _conn(db_session, tested_ok=False)
    d = _district(db_session, [PNU_A])
    srv = _server({})
    rep = _run(db_session, d, srv, dry_run=True)
    assert rep["status"] == "connection_not_ready" and srv.requests == []


def test_transient_errors_retry_fatal_stops_and_breaker_counts_logical_calls(db_session):
    _conn(db_session)
    d = _district(db_session, [PNU_A])
    srv = FakeServer()
    calls = {"n": 0}

    def flaky(_q):
        calls["n"] += 1
        return httpx.Response(503, text="busy") if calls["n"] < 3 else ok([rec("000001")])

    srv.route(PATH, flaky)
    rep = _run(db_session, d, srv, dry_run=False)
    assert rep["status"] == "ok" and rep["updated"] == 1 and calls["n"] == 3

    srv.route(PATH, {"cnrdlnVOList": {"error": "INVALID_KEY", "message": "x"}})
    d2 = _district(db_session, [PNU_B, PNU_C])
    rep = _run(db_session, d2, srv, dry_run=False)
    assert rep["status"] == "stopped" and len(rep["errors"]) == 1

    srv.route(PATH, httpx.Response(400, text="bad"))
    d3 = _district(db_session, [f"99999101001{n:08d}" for n in range(7)])
    rep = _run(db_session, d3, srv, dry_run=False)
    assert rep["status"] == "stopped" and len(rep["errors"]) == 5  # BREAKER_THRESHOLD
