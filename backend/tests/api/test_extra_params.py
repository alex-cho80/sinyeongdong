"""ApiConnection.extra_params: non-secret, allow-listed provider settings (V-World domain)."""

import pytest
from sqlalchemy import select

from app.integrations import net
from app.integrations.base import Page, TestResult
from app.integrations.registry import register_adapter
from app.integrations.runner import run_sync
from app.models import ApiConnection, ServiceKind

H = "X-CSRF-Token"
BASE = "/api/admin/connections"
KEY = "VWORLD-KEY-0123456789abcdef"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="SUPER_ADMIN"):
        u = make_user(f"{role.lower()}-xp@example.com", role=role)
        return full_login(u)

    return _go


def _land(**kw):
    body = {
        "service_kind": "LAND_REGISTER", "provider": "vworld", "service_name": "land",
        "endpoint": "https://land.example/ned/data/ladfrlList", "api_key": KEY,
    }
    body.update(kw)
    return body


def test_create_and_update_with_domain(sclient, login_as, db_session):
    csrf = login_as()
    r = sclient.post(BASE, json=_land(extra_params={"domain": "consent.example.org"}),
                     headers={H: csrf})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["extra_params"] == {"domain": "consent.example.org"}
    cid = c["id"]
    # a successful test, then a domain change resets the test status (key is kept)
    row = db_session.get(ApiConnection, cid)
    row.status, row.last_test_ok = "OK", True
    db_session.flush()
    r = sclient.put(f"{BASE}/{cid}", json={"extra_params": {"domain": "other.example.org"}},
                    headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["extra_params"] == {"domain": "other.example.org"}
    assert r.json()["status"] == "UNTESTED" and r.json()["last_test_ok"] is None
    assert r.json()["has_key"] is True
    assert sclient.get(BASE).json()[0]["extra_params"] == {"domain": "other.example.org"}
    r = sclient.put(f"{BASE}/{cid}", json={"extra_params": {}}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["extra_params"] == {}


@pytest.mark.parametrize(
    "extra",
    [
        {"timeout_s": "1"},
        {"domain": "https://consent.example.org"},
        {"domain": "consent.example.org/path"},
        {"domain": "consent example"},
        {"domain": "a" * 300 + ".org"},
        {"domain": 5},
        {"domain": f"{KEY.lower()}.example.org"},
    ],
)
def test_invalid_extra_params_rejected(sclient, login_as, extra):
    csrf = login_as()
    r = sclient.post(BASE, json=_land(extra_params=extra), headers={H: csrf})
    assert r.status_code == 422
    assert r.json()["detail"] == "invalid_extra_params"
    assert KEY not in r.text


def test_domain_only_allowed_for_land_register(sclient, login_as):
    csrf = login_as()
    body = _land(service_kind="BUILDING_REGISTER", extra_params={"domain": "consent.example.org"})
    r = sclient.post(BASE, json=body, headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "invalid_extra_params"
    c = sclient.post(BASE, json=_land(extra_params={"domain": "consent.example.org"}),
                     headers={H: csrf}).json()
    # switching the kind away from LAND_REGISTER with the domain still set is rejected too
    r = sclient.put(f"{BASE}/{c['id']}", json={"service_kind": "ADDRESS", "api_key": KEY},
                    headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "invalid_extra_params"


def test_admin_cannot_set_extra_params(sclient, login_as, db_session):
    c = ApiConnection(service_kind=ServiceKind.LAND_REGISTER, service_name="land",
                      endpoint="https://land.example/x", enabled=True)
    db_session.add(c)
    db_session.flush()
    csrf = login_as("ADMIN")
    r = sclient.put(f"{BASE}/{c.id}", json={"extra_params": {"domain": "consent.example.org"}},
                    headers={H: csrf})
    assert r.status_code == 403
    assert sclient.post(BASE, json=_land(extra_params={"domain": "x.example.org"}),
                        headers={H: csrf}).status_code == 403


class Spy:
    district_only = False

    def __init__(self):
        self.params = []

    def test_connection(self, conn):
        self.params.append(dict(conn.params))
        return TestResult(True, "ok", 1)

    def fetch_parcels(self, conn, page, size):
        self.params.append(dict(conn.params))
        return Page([], None)

    fetch_buildings = fetch_parcels


def test_domain_reaches_adapter_on_test_connection_and_runner(
    sclient, login_as, db_session, monkeypatch
):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
    csrf = login_as()
    cid = sclient.post(BASE, json=_land(extra_params={"domain": "consent.example.org"},
                                        enabled=True), headers={H: csrf}).json()["id"]
    spy = Spy()
    register_adapter(ServiceKind.LAND_REGISTER, lambda p: spy)
    try:
        r = sclient.post(f"{BASE}/{cid}/test", headers={H: csrf})
        assert r.status_code == 200, r.text
        run_sync(db_session, db_session.scalar(select(ApiConnection.id)), spy,
                 sleep=lambda s: None)
    finally:
        register_adapter(ServiceKind.LAND_REGISTER, None)
    assert spy.params and all(p["domain"] == "consent.example.org" for p in spy.params)
    # system keys can never be overridden by extra_params
    assert all(p["timeout_s"] != "consent.example.org" for p in spy.params)


# ---- follow-up: V-World dev keys are registered with service URL `localhost` ------------
@pytest.mark.parametrize("domain", ["localhost", "LocalHost", " localhost "])
def test_localhost_domain_is_accepted(sclient, login_as, domain):
    csrf = login_as()
    r = sclient.post(BASE, json=_land(extra_params={"domain": domain}), headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["extra_params"] == {"domain": domain.strip()}


@pytest.mark.parametrize(
    "domain",
    ["localhost:3000", "http://localhost", "https://localhost/", "localhost/x", "user@localhost",
     "local", "intranet", "localhost.", "xlocalhost", "localhostx"],
)
def test_only_bare_localhost_is_a_single_label_exception(sclient, login_as, domain):
    csrf = login_as()
    r = sclient.post(BASE, json=_land(extra_params={"domain": domain}), headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "invalid_extra_params"


def test_localhost_domain_reaches_adapter_unchanged(sclient, login_as, db_session, monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
    csrf = login_as()
    cid = sclient.post(BASE, json=_land(extra_params={"domain": "localhost"}, enabled=True),
                       headers={H: csrf}).json()["id"]
    spy = Spy()
    register_adapter(ServiceKind.LAND_REGISTER, lambda p: spy)
    try:
        assert sclient.post(f"{BASE}/{cid}/test", headers={H: csrf}).status_code == 200
        run_sync(db_session, db_session.scalar(select(ApiConnection.id)), spy,
                 sleep=lambda s: None)
    finally:
        register_adapter(ServiceKind.LAND_REGISTER, None)
    assert len(spy.params) >= 2 and all(p["domain"] == "localhost" for p in spy.params)
