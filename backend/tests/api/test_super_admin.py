"""B3/B4: audit-log viewer and user management (SUPER_ADMIN only)."""
import pyotp
import pytest
from sqlalchemy import func, select

from app.models import AuditLog
from app.models import Session as DbSession
from app.security.passwords import verify_password
from tests.security.conftest import PASSWORD

H = "X-CSRF-Token"
U = "/api/super/users"
A = "/api/super/audit-logs"
NEW_PW = "brand-new-initial-pw-42"


@pytest.fixture
def boss(make_user):
    return make_user("boss@example.com", role="SUPER_ADMIN")


@pytest.fixture
def login(sclient, full_login):
    def _go(user):
        sclient.cookies.clear()
        return full_login(user)

    return _go


def _sessions(db, user) -> int:
    return db.scalar(select(func.count()).select_from(DbSession).where(DbSession.user_id == user.id))


def _audit(db, action):
    return db.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.at)).all()


# ---- audit logs -----------------------------------------------------------------
def test_audit_logs_super_admin_only(sclient, login, boss, make_user):
    assert sclient.get(A).status_code == 401
    for role in ("ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"):
        login(make_user(f"{role.lower()}@example.com", role=role))
        assert sclient.get(A).status_code == 403, role
    login(boss)
    assert sclient.get(A).status_code == 200


def test_audit_logs_rows_filters_and_sanitising(sclient, login, boss, db_session):
    db_session.add_all([
        AuditLog(actor_id=boss.id, action="test.long", target="thing:1",
                 detail={"note": "x" * 500, "nested": {"deep": "y" * 300}, "n": 5}),
        # legacy row written before the filter existed: sensitive keys must be dropped
        AuditLog(actor_id=None, action="test.legacy", target="other:2",
                 detail={"password": "hunter2-secret", "api_token": "tok-123", "ok": True,
                         "items": [{"secret_value": "s"}, {"fine": "z" * 250}]}),
    ])
    db_session.flush()
    login(boss)
    d = sclient.get(A, params={"action": "test."}).json()
    assert d["total"] == 2
    by_action = {i["action"]: i for i in d["items"]}
    long = by_action["test.long"]
    assert long["actor"] == "boss@example.com" and long["target"] == "thing:1"
    assert len(long["detail"]["note"]) == 200 and len(long["detail"]["nested"]["deep"]) == 200
    assert long["detail"]["n"] == 5
    legacy = by_action["test.legacy"]
    assert legacy["actor"] is None
    assert legacy["detail"] == {"ok": True, "items": [{}, {"fine": "z" * 200}]}
    text = sclient.get(A).text
    assert "hunter2-secret" not in text and "tok-123" not in text
    assert sclient.get(A, params={"actor": "BOSS@example.com", "action": "test."}).json()["total"] == 1
    assert sclient.get(A, params={"target": "other:"}).json()["total"] == 1
    assert sclient.get(A, params={"date_to": "2000-01-01"}).json()["total"] == 0
    p = sclient.get(A, params={"page_size": 1}).json()
    assert len(p["items"]) == 1 and p["total"] >= 3  # + login rows
    times = [i["at"] for i in sclient.get(A).json()["items"]]
    assert times == sorted(times, reverse=True)


# ---- users: list ------------------------------------------------------------------
def test_users_list_super_admin_only_and_no_secrets(sclient, login, boss, make_user):
    admin = make_user("adm@example.com", role="ADMIN", enrolled=False)
    login(make_user("other-admin@example.com", role="ADMIN"))
    assert sclient.get(U).status_code == 403
    login(boss)
    r = sclient.get(U)
    assert r.status_code == 200
    items = {i["email"]: i for i in r.json()["items"]}
    assert items["adm@example.com"] == {
        "id": str(admin.id), "email": "adm@example.com", "role": "ADMIN", "active": True,
        "mfa_enrolled": False, "created_at": items["adm@example.com"]["created_at"]}
    assert "password" not in r.text and "mfa_secret" not in r.text and "$argon2" not in r.text


# ---- users: PATCH -------------------------------------------------------------------
def test_patch_role_and_deactivate_revokes_sessions(sclient, login, boss, make_user, db_session):
    target = make_user("t@example.com", role="DATA_ENTRY")
    login(target)
    assert _sessions(db_session, target) == 1
    csrf = login(boss)
    r = sclient.patch(f"{U}/{target.id}", json={"role": "CONSENT_REVIEWER"}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "CONSENT_REVIEWER"
    r = sclient.patch(f"{U}/{target.id}", json={"active": False}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["active"] is False
    assert _sessions(db_session, target) == 0
    ups = _audit(db_session, "user.update")
    assert len(ups) == 2 and ups[-1].detail["active"] is False
    assert ups[0].detail["role_before"] == "DATA_ENTRY" and ups[0].detail["role_after"] == "CONSENT_REVIEWER"
    # reactivate
    r = sclient.patch(f"{U}/{target.id}", json={"active": True}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["active"] is True


def test_patch_validation_csrf_and_404(sclient, login, boss, make_user):
    target = make_user("t@example.com", role="DATA_ENTRY")
    csrf = login(boss)
    assert sclient.patch(f"{U}/{target.id}", json={"role": "ADMIN"}).status_code == 403
    assert sclient.patch(f"{U}/{target.id}", json={}, headers={H: csrf}).status_code == 422
    assert sclient.patch(f"{U}/{target.id}", json={"role": "GOD"}, headers={H: csrf}).status_code == 422
    assert sclient.patch(f"{U}/{target.id}", json={"email": "x@y.z"}, headers={H: csrf}).status_code == 422
    assert sclient.patch(f"{U}/{target.id}", json={"active": None}, headers={H: csrf}).status_code == 422
    zero = "00000000-0000-0000-0000-000000000000"
    assert sclient.patch(f"{U}/{zero}", json={"active": False}, headers={H: csrf}).status_code == 404


def test_cannot_deactivate_or_demote_self(sclient, login, boss, make_user, db_session):
    make_user("boss2@example.com", role="SUPER_ADMIN")  # not the last one: self rule still applies
    csrf = login(boss)
    r = sclient.patch(f"{U}/{boss.id}", json={"active": False}, headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "cannot deactivate self"
    r = sclient.patch(f"{U}/{boss.id}", json={"role": "ADMIN"}, headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "cannot demote self"
    r = sclient.post(f"{U}/{boss.id}/reset-mfa", headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "cannot reset self"
    r = sclient.post(f"{U}/{boss.id}/reset-password", json={"password": NEW_PW}, headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "cannot reset self"
    db_session.refresh(boss)
    assert boss.active and boss.role == "SUPER_ADMIN"


def test_last_active_super_admin_is_protected(sclient, login, boss, make_user, db_session):
    from fastapi import HTTPException

    from app.api.super_users import guard_last_super_admin

    other = make_user("boss2@example.com", role="SUPER_ADMIN")
    inactive = make_user("old@example.com", role="SUPER_ADMIN", active=False)
    csrf = login(boss)
    # two active super admins: demoting the other one is fine
    r = sclient.patch(f"{U}/{other.id}", json={"role": "ADMIN"}, headers={H: csrf})
    assert r.status_code == 200
    # an inactive super admin does not count; toggling it is allowed
    assert sclient.patch(f"{U}/{inactive.id}", json={"active": True}, headers={H: csrf}).status_code == 200
    assert sclient.patch(f"{U}/{inactive.id}", json={"active": False}, headers={H: csrf}).status_code == 200
    # `boss` is now the only active super admin. Through the API the self rule
    # answers first, so the guard (defence in depth, e.g. concurrent edits) is
    # checked directly: removing the last active one is refused either way.
    for kw in ({"new_role": "ADMIN", "new_active": True},
               {"new_role": "SUPER_ADMIN", "new_active": False}):
        with pytest.raises(HTTPException) as e:
            guard_last_super_admin(db_session, boss, **kw)
        assert e.value.status_code == 409 and e.value.detail == "last super admin"
    guard_last_super_admin(db_session, boss, new_role="SUPER_ADMIN", new_active=True)  # no-op
    guard_last_super_admin(db_session, other, new_role="READ_ONLY", new_active=False)  # not super


def test_reset_mfa_clears_enrollment_and_revokes_sessions(sclient, login, boss, make_user, db_session):
    target = make_user("t@example.com", role="ADMIN")
    login(target)
    assert _sessions(db_session, target) == 1
    csrf = login(boss)
    assert sclient.post(f"{U}/{target.id}/reset-mfa").status_code == 403  # CSRF
    r = sclient.post(f"{U}/{target.id}/reset-mfa", headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": str(target.id), "mfa_enrolled": False, "sessions_revoked": True}
    db_session.refresh(target)
    assert target.mfa_enrolled is False and target.mfa_secret_encrypted is None
    assert _sessions(db_session, target) == 0
    (row,) = _audit(db_session, "user.mfa_reset")
    assert row.actor_id == boss.id and row.target == str(target.id)
    # next login requires enrollment again
    sclient.cookies.clear()
    r = sclient.post("/api/auth/login", json={"email": target.email, "password": PASSWORD})
    assert r.status_code == 200 and r.json()["enrollment_required"] is True
    old = pyotp.TOTP(target.totp).now()
    r = sclient.post("/api/auth/mfa/verify", json={"code": old}, headers={H: r.json()["csrf_token"]})
    assert r.status_code == 400  # old secret is gone: must enroll


def test_reset_password_revokes_sessions_and_never_echoes(sclient, login, boss, make_user, db_session):
    target = make_user("t@example.com", role="READ_ONLY")
    login(target)
    csrf = login(boss)
    url = f"{U}/{target.id}/reset-password"
    assert sclient.post(url, json={"password": NEW_PW}).status_code == 403  # CSRF
    assert sclient.post(url, json={"password": "short"}, headers={H: csrf}).status_code == 422
    assert sclient.post(url, json={}, headers={H: csrf}).status_code == 422
    r = sclient.post(url, json={"password": NEW_PW}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert NEW_PW not in r.text and r.json() == {"id": str(target.id), "sessions_revoked": True}
    db_session.refresh(target)
    assert verify_password(NEW_PW, target.password_hash)
    assert _sessions(db_session, target) == 0
    (row,) = _audit(db_session, "user.password_reset")
    assert NEW_PW not in str(row.detail)
    # 422 never echoes the submitted value either
    r = sclient.post(url, json={"password": "tiny-pw"}, headers={H: csrf})
    assert "tiny-pw" not in r.text


def test_user_management_role_gates(sclient, login, boss, make_user):
    target = make_user("t@example.com", role="READ_ONLY")
    for role in ("ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"):
        csrf = login(make_user(f"x-{role.lower()}@example.com", role=role))
        assert sclient.patch(f"{U}/{target.id}", json={"active": False}, headers={H: csrf}).status_code == 403
        assert sclient.post(f"{U}/{target.id}/reset-mfa", headers={H: csrf}).status_code == 403
        assert sclient.post(f"{U}/{target.id}/reset-password", json={"password": NEW_PW},
                            headers={H: csrf}).status_code == 403
    sclient.cookies.clear()
    assert sclient.get(U).status_code == 401


def test_create_user_response_never_echoes_password(sclient, login, boss):
    csrf = login(boss)
    r = sclient.post(U, json={"email": "n@example.com", "role": "READ_ONLY", "password": NEW_PW},
                     headers={H: csrf})
    assert r.status_code == 201 and NEW_PW not in r.text
    assert any(i["email"] == "n@example.com" for i in sclient.get(U).json()["items"])

