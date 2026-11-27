import logging

import pytest
from sqlalchemy import select, text

from app.integrations import net
from app.integrations.base import Page, TestResult
from app.integrations.registry import register_adapter
from app.integrations.runner import sync_lock_key
from app.models import ApiConnection, ApiSyncLog, AuditLog, Parcel, ServiceKind
from app.security.crypto import decrypt

H = "X-CSRF-Token"
BASE = "/api/admin/connections"
KEY = "SECRETKEY-abcdef1234567890"
KEY2 = "ROTATEDKEY-zyxwvu9876543210"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="SUPER_ADMIN"):
        u = make_user(f"{role.lower()}@example.com", role=role)
        return full_login(u)

    return _go


def _mock_body(**kw):
    body = {
        "service_kind": "MOCK", "provider": "mock", "service_name": "mock source",
        "endpoint": "mock://local",
    }
    body.update(kw)
    return body


def _real_body(**kw):
    body = {
        "service_kind": "BUILDING_REGISTER", "provider": "datagokr", "service_name": "register",
        "endpoint": "https://apis.data.go.kr/svc", "api_key": KEY,
    }
    body.update(kw)
    return body


def _create(sclient, csrf, body):
    r = sclient.post(BASE, json=body, headers={H: csrf})
    assert r.status_code == 201, r.text
    return r.json()


def _all_text(db_session):
    rows = [str(a.detail) + str(a.target) + str(a.action) for a in db_session.scalars(select(AuditLog))]
    logs = [f"{s.error}{s.diff}" for s in db_session.scalars(select(ApiSyncLog))]
    return "\n".join(rows + logs)


# ---- keys -----------------------------------------------------------------------
def test_key_is_encrypted_at_rest(sclient, login_as, db_session):
    csrf = login_as()
    c = _create(sclient, csrf, _real_body())
    raw = db_session.execute(
        text("SELECT key_encrypted FROM api_connections WHERE id=:i"), {"i": c["id"]}
    ).scalar()
    assert raw and raw != KEY and KEY not in raw
    assert decrypt(raw) == KEY


def test_responses_return_masked_key_only(sclient, login_as, db_session):
    csrf = login_as()
    texts = []
    r = sclient.post(BASE, json=_real_body(), headers={H: csrf})
    assert r.status_code == 201
    texts.append(r.text)
    cid = r.json()["id"]
    assert r.json()["key_masked"] == "****7890" and r.json()["has_key"] is True
    texts.append(sclient.get(BASE).text)
    texts.append(sclient.put(f"{BASE}/{cid}", json={"service_name": "x"}, headers={H: csrf}).text)
    texts.append(sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf}).text)
    # invalid body: 422 must not echo the key either
    texts.append(sclient.post(BASE, json=_real_body(service_kind="NOPE"), headers={H: csrf}).text)
    texts.append(sclient.get(f"{BASE}/{cid}/logs").text)
    for t in texts:
        assert KEY not in t
        assert "key_encrypted" not in t
    assert "api_key" not in sclient.get(BASE).text


def test_key_not_in_logs_audit_or_synclogs(sclient, login_as, db_session, caplog):
    caplog.set_level(logging.DEBUG)
    csrf = login_as()
    mock = _create(sclient, csrf, _mock_body(api_key=KEY))  # a key on MOCK is allowed, still secret
    assert sclient.post(f"{BASE}/{mock['id']}/test", headers={H: csrf}).status_code == 200
    sclient.patch(f"{BASE}/{mock['id']}/enabled", json={"enabled": True}, headers={H: csrf})
    assert sclient.post(f"{BASE}/{mock['id']}/sync", headers={H: csrf}).status_code == 200
    real = _create(sclient, csrf, _real_body())
    sclient.put(f"{BASE}/{real['id']}", json={"api_key": KEY2}, headers={H: csrf})
    assert KEY not in caplog.text and KEY2 not in caplog.text
    blob = _all_text(db_session)
    assert KEY not in blob and KEY2 not in blob


# ---- roles ---------------------------------------------------------------------
def test_admin_cannot_set_key_but_super_can(sclient, login_as):
    csrf = login_as("ADMIN")
    assert sclient.post(BASE, json=_real_body(), headers={H: csrf}).status_code == 403
    csrf = login_as("SUPER_ADMIN")
    assert sclient.post(BASE, json=_real_body(), headers={H: csrf}).status_code == 201


def test_role_matrix(sclient, login_as, db_session):
    csrf = login_as("SUPER_ADMIN")
    cid = _create(sclient, csrf, _mock_body())["id"]
    sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf})

    csrf = login_as("ADMIN")
    assert sclient.get(BASE).status_code == 200
    assert sclient.get(f"{BASE}/{cid}/logs").status_code == 200
    assert sclient.put(f"{BASE}/{cid}", json={"service_name": "n"}, headers={H: csrf}).status_code == 403
    assert sclient.put(f"{BASE}/{cid}", json={"endpoint": "mock://x"}, headers={H: csrf}).status_code == 403
    assert sclient.post(f"{BASE}/{cid}/test", headers={H: csrf}).status_code == 200
    assert sclient.post(f"{BASE}/{cid}/sync", headers={H: csrf}).status_code == 200
    assert sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": False}, headers={H: csrf}).status_code == 200

    for role in ("READ_ONLY", "DATA_ENTRY", "CONSENT_REVIEWER"):
        csrf = login_as(role)
        assert sclient.get(BASE).status_code == 200
        assert sclient.get(f"{BASE}/{cid}/logs").status_code == 200
        assert sclient.post(BASE, json=_mock_body(), headers={H: csrf}).status_code == 403
        assert sclient.post(f"{BASE}/{cid}/test", headers={H: csrf}).status_code == 403
        assert sclient.post(f"{BASE}/{cid}/sync", headers={H: csrf}).status_code == 403
        assert sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf}).status_code == 403


def test_unauthenticated_rejected(client):
    assert client.get(BASE).status_code in (401, 403)


# ---- create / update validation --------------------------------------------------
def test_mock_without_key_is_valid_and_testable(sclient, login_as):
    csrf = login_as()
    c = _create(sclient, csrf, _mock_body())
    assert c["has_key"] is False and c["key_masked"] is None and c["enabled"] is False
    r = sclient.post(f"{BASE}/{c['id']}/test", headers={H: csrf})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert "latency_ms" in r.json()


def test_test_connection_with_mock_ok_persists_result(sclient, login_as, db_session):
    csrf = login_as()
    cid = _create(sclient, csrf, _mock_body())["id"]
    sclient.post(f"{BASE}/{cid}/test", headers={H: csrf})
    row = sclient.get(BASE).json()[0]
    assert row["last_test_ok"] is True and row["last_test_at"] and row["last_test_message"]
    assert row["status"] == "OK"


def test_non_mock_requires_key_and_https_endpoint(sclient, login_as):
    csrf = login_as()
    body = _real_body()
    del body["api_key"]
    assert sclient.post(BASE, json=body, headers={H: csrf}).status_code == 422
    for bad in (
        "http://apis.data.go.kr/x", "mock://x", "ftp://x.com", "https://user:pw@x.com/",
        "https://apis.data.go.kr/x?serviceKey=abc", "https://127.0.0.1/x", "https://localhost/x",
        "https://[::1]/x", "https://2130706433/", "",
    ):
        r = sclient.post(BASE, json=_real_body(endpoint=bad), headers={H: csrf})
        assert r.status_code == 422, bad
    assert sclient.post(BASE, json=_mock_body(endpoint="https://apis.data.go.kr/x"), headers={H: csrf}).status_code == 422
    assert sclient.post(BASE, json=_real_body(service_kind="BOGUS"), headers={H: csrf}).status_code == 422
    assert sclient.post(BASE, json=_real_body(api_key=""), headers={H: csrf}).status_code == 422


def test_put_without_api_key_keeps_stored_key_and_rotation(sclient, login_as, db_session):
    csrf = login_as()
    cid = _create(sclient, csrf, _real_body())["id"]
    r = sclient.put(f"{BASE}/{cid}", json={"service_name": "renamed"}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["service_name"] == "renamed"
    assert r.json()["key_masked"] == "****7890"
    row = db_session.get(ApiConnection, cid)
    db_session.refresh(row)
    assert decrypt(row.key_encrypted) == KEY
    r = sclient.put(f"{BASE}/{cid}", json={"api_key": KEY2}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["key_masked"] == "****3210"
    db_session.refresh(row)
    assert decrypt(row.key_encrypted) == KEY2
    assert sclient.put(f"{BASE}/{cid}", json={"endpoint": "http://bad.example.com"}, headers={H: csrf}).status_code == 422
    assert sclient.put(f"{BASE}/00000000-0000-0000-0000-000000000000", json={"service_name": "x"}, headers={H: csrf}).status_code == 404


def test_mutations_write_audit_without_secrets(sclient, login_as, db_session):
    csrf = login_as()
    cid = _create(sclient, csrf, _real_body())["id"]
    sclient.put(f"{BASE}/{cid}", json={"api_key": KEY2}, headers={H: csrf})
    sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf})
    actions = [a.action for a in db_session.scalars(select(AuditLog))]
    assert "connection.create" in actions
    assert "connection.update" in actions
    assert "connection.enabled" in actions
    upd = next(a for a in db_session.scalars(select(AuditLog)) if a.action == "connection.update")
    assert upd.detail["key_changed"] is True


# ---- adapters / errors ---------------------------------------------------------------
def test_unknown_provider_returns_clear_error_not_500(sclient, login_as):
    csrf = login_as()
    cid = _create(sclient, csrf, _real_body(service_kind="CUSTOM"))["id"]
    sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf})
    for path in ("test", "sync"):
        r = sclient.post(f"{BASE}/{cid}/{path}", headers={H: csrf})
        assert r.status_code == 422
        assert r.json() == {"detail": "no_adapter_for_service_kind"}


def test_unsafe_endpoint_rejected_before_outbound(sclient, login_as, monkeypatch, db_session):
    csrf = login_as()
    cid = _create(sclient, csrf, _real_body())["id"]
    sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf})
    called = []

    class A:
        def test_connection(self, conn):
            called.append(1)
            return TestResult(True, "ok", 1)

        def fetch_parcels(self, *a):
            called.append(1)
            return Page([], None)

        fetch_buildings = fetch_parcels

    register_adapter(ServiceKind.BUILDING_REGISTER, lambda p: A())
    try:
        monkeypatch.setattr(net, "_resolve", lambda h, p: ["10.0.0.9"])
        for path in ("test", "sync"):
            r = sclient.post(f"{BASE}/{cid}/{path}", headers={H: csrf})
            assert r.status_code == 422 and r.json() == {"detail": "unsafe_endpoint"}
        assert called == []
        monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
        r = sclient.post(f"{BASE}/{cid}/test", headers={H: csrf})
        assert r.status_code == 200 and called == [1]
    finally:
        register_adapter(ServiceKind.BUILDING_REGISTER, None)


def test_adapter_test_message_never_contains_key(sclient, login_as, monkeypatch):
    csrf = login_as()
    cid = _create(sclient, csrf, _real_body())["id"]
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])

    class A:
        def test_connection(self, conn):
            return TestResult(False, f"401 for key {conn.api_key}", 5)

    register_adapter(ServiceKind.BUILDING_REGISTER, lambda p: A())
    try:
        r = sclient.post(f"{BASE}/{cid}/test", headers={H: csrf})
    finally:
        register_adapter(ServiceKind.BUILDING_REGISTER, None)
    assert r.status_code == 200 and r.json()["ok"] is False
    assert KEY not in r.text and KEY not in sclient.get(BASE).text


# ---- sync ---------------------------------------------------------------------------
def test_sync_disabled_connection_is_409(sclient, login_as):
    csrf = login_as()
    cid = _create(sclient, csrf, _mock_body())["id"]
    r = sclient.post(f"{BASE}/{cid}/sync", headers={H: csrf})
    assert r.status_code == 409 and r.json() == {"detail": "connection_disabled"}


def test_sync_runs_logs_and_lists(sclient, login_as, db_session, monkeypatch):
    from app.services import consent_service

    calls = []
    monkeypatch.setattr(consent_service, "recalculate", lambda db, *a, **k: calls.append(1))
    csrf = login_as()
    cid = _create(sclient, csrf, _mock_body())["id"]
    sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf})
    r = sclient.post(f"{BASE}/{cid}/sync", headers={H: csrf})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["fetched"] == 20 and body["diff"]["created"] == 20
    assert calls == [1]
    assert db_session.scalars(select(Parcel)).first().source.value == "MOCK"
    logs = sclient.get(f"{BASE}/{cid}/logs").json()
    assert len(logs) == 1 and logs[0]["ok"] is True
    r2 = sclient.post(f"{BASE}/{cid}/sync", headers={H: csrf})
    assert r2.json()["diff"]["unchanged"] == 20
    assert len(sclient.get(f"{BASE}/{cid}/logs").json()) == 2
    assert any(a.action == "connection.sync" for a in db_session.scalars(select(AuditLog)))


def test_logs_capped_at_50_newest_first(sclient, login_as, db_session):
    from datetime import UTC, datetime, timedelta

    csrf = login_as()
    cid = _create(sclient, csrf, _mock_body())["id"]
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(55):
        db_session.add(ApiSyncLog(connection_id=cid, started_at=base + timedelta(minutes=i), ok=True))
    db_session.flush()
    logs = sclient.get(f"{BASE}/{cid}/logs").json()
    assert len(logs) == 50
    assert logs[0]["started_at"] > logs[-1]["started_at"]


def test_concurrent_sync_is_guarded(sclient, login_as, engine):
    csrf = login_as()
    cid = _create(sclient, csrf, _mock_body())["id"]
    sclient.patch(f"{BASE}/{cid}/enabled", json={"enabled": True}, headers={H: csrf})
    import uuid

    key = sync_lock_key(uuid.UUID(cid))
    with engine.connect() as other:
        other.execute(text("SELECT pg_advisory_lock(:k)"), {"k": key})
        try:
            r = sclient.post(f"{BASE}/{cid}/sync", headers={H: csrf})
            assert r.status_code == 409 and r.json() == {"detail": "sync_in_progress"}
        finally:
            other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
            other.commit()
    assert sclient.post(f"{BASE}/{cid}/sync", headers={H: csrf}).status_code == 200


def test_unknown_connection_404(sclient, login_as):
    csrf = login_as()
    z = "00000000-0000-0000-0000-000000000000"
    assert sclient.post(f"{BASE}/{z}/test", headers={H: csrf}).status_code == 404
    assert sclient.post(f"{BASE}/{z}/sync", headers={H: csrf}).status_code == 404
    assert sclient.get(f"{BASE}/{z}/logs").status_code == 404
    assert sclient.patch(f"{BASE}/{z}/enabled", json={"enabled": True}, headers={H: csrf}).status_code == 404


def test_put_endpoint_provider_or_kind_change_requires_new_key(sclient, login_as, db_session):
    csrf = login_as()
    cid = _create(sclient, csrf, _real_body())["id"]
    sclient.post(f"{BASE}/{cid}/test", headers={H: csrf})
    for change in (
        {"endpoint": "https://evil.example.com/x"},
        {"provider": "other"},
        {"service_kind": "LAND_REGISTER"},
    ):
        r = sclient.put(f"{BASE}/{cid}", json=change, headers={H: csrf})
        assert r.status_code == 422 and r.json() == {"detail": "api_key_required"}, change
    row = db_session.get(ApiConnection, cid)
    db_session.refresh(row)
    assert row.endpoint == "https://apis.data.go.kr/svc" and decrypt(row.key_encrypted) == KEY
    # same values are not a change
    assert sclient.put(
        f"{BASE}/{cid}", json={"endpoint": "https://apis.data.go.kr/svc", "provider": "datagokr"},
        headers={H: csrf}).status_code == 200
    r = sclient.put(
        f"{BASE}/{cid}", json={"endpoint": "https://new.example.com/x", "api_key": KEY2},
        headers={H: csrf})
    assert r.status_code == 200 and r.json()["status"] == "UNTESTED"
    assert r.json()["last_test_at"] is None


def test_put_provider_change_resets_test_status(sclient, login_as):
    csrf = login_as()
    cid = _create(sclient, csrf, _mock_body())["id"]
    sclient.post(f"{BASE}/{cid}/test", headers={H: csrf})
    r = sclient.put(f"{BASE}/{cid}", json={"provider": "mock2"}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["status"] == "UNTESTED"


def test_put_null_service_kind_is_422_not_500(sclient, login_as):
    csrf = login_as()
    cid = _create(sclient, csrf, _mock_body())["id"]
    r = sclient.put(f"{BASE}/{cid}", json={"service_kind": None}, headers={H: csrf})
    assert r.status_code == 422


# ---- pre-merge fix 1: stored key encrypted under another CONNECTION_ENC_KEY -----
def test_connection_key_under_old_enc_key_never_500s(sclient, login_as, db_session):
    from cryptography.fernet import Fernet

    csrf = login_as()
    cid = _create(sclient, csrf, _real_body())["id"]
    conn = db_session.get(ApiConnection, cid)
    conn.key_encrypted = Fernet(Fernet.generate_key()).encrypt(KEY.encode()).decode()
    db_session.flush()
    lst = sclient.get(BASE)
    assert lst.status_code == 200
    (item,) = [c for c in lst.json() if c["id"] == cid]
    assert item["has_key"] is True and item["key_masked"] == "****"
    r = sclient.post(f"{BASE}/{cid}/test", headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "stored_key_unreadable"
    assert sclient.get("/api/admin/dashboard").status_code == 200
    assert KEY not in lst.text and KEY not in r.text
