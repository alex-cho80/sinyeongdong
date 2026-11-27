"""(E) POST /api/admin/gis/fetch-parcel-shapes/{district_id}: ADMIN/SUPER_ADMIN, CSRF, dry run by
default (?apply=true writes), same lock as the district sync, 404 for an unknown district."""
import pytest
from sqlalchemy import select

from app.integrations.cadastral import CadastralAdapter
from app.models import Parcel
from tests.integration.apifakes import PNU_A, Clock, public_dns
from tests.integration.test_cadastral import feature, ok
from tests.integration.test_parcel_shapes import _conn, _district, _server

H = "X-CSRF-Token"


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-ps@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def fake(monkeypatch):
    srv = _server({PNU_A: ok([feature(PNU_A)])})
    clock = Clock()
    monkeypatch.setattr("app.services.parcel_shapes.CadastralAdapter",
                        lambda: CadastralAdapter(transport=srv.transport, min_interval_s=0,
                                                 sleep=clock.sleep, now=clock.now))
    return srv


@pytest.mark.parametrize("role", ["DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"])
def test_only_admins_may_fetch_shapes(sclient, login_as, db_session, fake, role):
    d = _district(db_session, [PNU_A])
    csrf = login_as(role)
    assert sclient.post(f"/api/admin/gis/fetch-parcel-shapes/{d.id}", headers={H: csrf}).status_code == 403


def test_dry_run_by_default_then_apply(sclient, login_as, db_session, fake):
    _conn(db_session)
    d = _district(db_session, [PNU_A])
    csrf = login_as("ADMIN")
    url = f"/api/admin/gis/fetch-parcel-shapes/{d.id}"
    assert sclient.post(url).status_code == 403  # CSRF
    r = sclient.post(url, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["dry_run"] is True and r.json()["would_update"] == 1
    assert db_session.scalar(select(Parcel.geom_source).where(Parcel.pnu == PNU_A)) is None
    r = sclient.post(f"{url}?apply=true", headers={H: csrf})
    assert r.status_code == 200 and r.json()["updated"] == 1
    assert db_session.scalar(select(Parcel.geom_source).where(Parcel.pnu == PNU_A)) == "API_VWORLD_CBND"
    r = sclient.post("/api/admin/gis/fetch-parcel-shapes/00000000-0000-0000-0000-000000000000",
                     headers={H: csrf})
    assert r.status_code == 404
