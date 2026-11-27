"""(D') POST /api/admin/connections/fetch-co-owner-ref/{district_id}: ADMIN/SUPER_ADMIN, CSRF, dry run
by default (?apply=true writes), same lock as the district sync, 404 for an unknown district, the
parcel API exposes the four reference fields (counts/class only)."""
import pytest
from sqlalchemy import select

from app.integrations.co_owner import CoOwnerAdapter
from app.models import Parcel
from tests.integration.apifakes import PNU_A, Clock, public_dns
from tests.integration.test_co_owner import ok, rec
from tests.integration.test_co_owner_ref import _server
from tests.integration.test_parcel_shapes import _conn, _district

H = "X-CSRF-Token"
URL = "/api/admin/connections/fetch-co-owner-ref"


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-co@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def fake(monkeypatch):
    srv = _server({PNU_A: ok([rec("000001"), rec("000002")])})
    clock = Clock()
    monkeypatch.setattr("app.services.co_owner_ref.CoOwnerAdapter",
                        lambda: CoOwnerAdapter(transport=srv.transport, min_interval_s=0,
                                               sleep=clock.sleep, now=clock.now))
    return srv


@pytest.mark.parametrize("role", ["DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"])
def test_only_admins_may_fetch(sclient, login_as, db_session, fake, role):
    d = _district(db_session, [PNU_A])
    csrf = login_as(role)
    assert sclient.post(f"{URL}/{d.id}", headers={H: csrf}).status_code == 403


def test_dry_run_by_default_then_apply_and_parcel_api_shows_the_reference(sclient, login_as, db_session, fake):
    _conn(db_session)
    d = _district(db_session, [PNU_A])
    db_session.commit()
    csrf = login_as("ADMIN")
    assert sclient.post(f"{URL}/{d.id}").status_code == 403  # CSRF
    r = sclient.post(f"{URL}/{d.id}", headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["dry_run"] is True and r.json()["would_update"] == 1
    assert db_session.scalar(select(Parcel.parcel_owner_ref_source).where(Parcel.pnu == PNU_A)) is None
    r = sclient.post(f"{URL}/{d.id}?apply=true", headers={H: csrf})
    assert r.status_code == 200 and r.json()["updated"] == 1
    pid = db_session.scalar(select(Parcel.id).where(Parcel.pnu == PNU_A))
    p = sclient.get(f"/api/admin/assets/parcels/{pid}").json()
    assert (p["parcel_co_owner_count"], p["parcel_ownership_class"], p["parcel_owner_ref_source"]) == (
        2, "INDIVIDUAL", "API_VWORLD_CNRDLN")
    assert p["parcel_owner_ref_at"]
    r = sclient.post(f"{URL}/00000000-0000-0000-0000-000000000000", headers={H: csrf})
    assert r.status_code == 404
