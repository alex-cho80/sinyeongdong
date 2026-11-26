"""I9: forced password change, pending-session TTL, re-login, change-password limiter,
TOTP replay, HKDF CSRF key, hashed unknown-email audit target. I10: concurrent
super-admin demotion never deadlocks (exactly one wins, never zero super admins).
SEC3: pending-MFA session CSRF on mfa/enroll and mfa/verify."""
import hashlib
import hmac
import threading
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from app.models import AuditLog, User
from app.models import Session as DbSession
from app.security import ratelimit
from tests.security.conftest import PASSWORD

H = "X-CSRF-Token"
NEW_PW = "brand-new-password-42"


def _login(c, email, password=PASSWORD):
    return c.post("/api/auth/login", json={"email": email, "password": password})


def _verify(c, csrf, secret):
    return c.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers={H: csrf})


# ---- must_change_password ------------------------------------------------------------------
def _created_by_super(sclient, make_user, full_login, db_session, email="new@example.com"):
    csrf = full_login(make_user("boss@example.com", role="SUPER_ADMIN"))
    r = sclient.post("/api/super/users", headers={H: csrf},
                     json={"email": email, "role": "ADMIN", "password": PASSWORD})
    assert r.status_code == 201, r.text
    sclient.post("/api/auth/logout", headers={H: csrf})
    sclient.cookies.clear()
    u = db_session.scalar(select(User).where(User.email == email))
    secret = pyotp.random_base32()
    from app.security.crypto import encrypt_mfa_secret

    u.mfa_secret_encrypted = encrypt_mfa_secret(secret)
    u.mfa_enrolled = True
    db_session.flush()
    return u, secret


def test_user_created_by_super_admin_must_change_password(sclient, make_user, full_login, db_session):
    u, secret = _created_by_super(sclient, make_user, full_login, db_session)
    assert u.must_change_password is True
    r = _login(sclient, u.email)
    assert r.json()["must_change_password"] is True
    r = _verify(sclient, r.json()["csrf_token"], secret)
    assert r.status_code == 200 and r.json()["must_change_password"] is True
    csrf = r.json()["csrf_token"]
    # only change-password, /me and logout are open
    r = sclient.get("/api/admin/dashboard")
    assert r.status_code == 403 and r.json()["detail"] == "password_change_required"
    assert sclient.get("/api/admin/consents").status_code == 403
    me = sclient.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["must_change_password"] is True
    r = sclient.post("/api/auth/change-password", headers={H: csrf},
                     json={"current_password": PASSWORD, "new_password": NEW_PW})
    assert r.status_code == 200, r.text
    db_session.refresh(u)
    assert u.must_change_password is False
    assert sclient.get("/api/admin/dashboard").status_code == 200
    assert sclient.get("/api/auth/me").json()["must_change_password"] is False


def test_reset_password_sets_the_flag_and_logout_stays_open(sclient, make_user, full_login, db_session):
    target = make_user("victim@example.com", role="DATA_ENTRY")
    csrf = full_login(make_user("boss@example.com", role="SUPER_ADMIN"))
    r = sclient.post(f"/api/super/users/{target.id}/reset-password", headers={H: csrf},
                     json={"password": PASSWORD})
    assert r.status_code == 200
    db_session.refresh(target)
    assert target.must_change_password is True
    sclient.cookies.clear()
    csrf = full_login(target)
    assert sclient.get("/api/admin/consents").status_code == 403
    assert sclient.post("/api/auth/logout", headers={H: csrf}).status_code == 200


def test_cli_superadmin_must_change_password(db_session, capsys):
    from app.cli import create_superadmin

    class _NoCommit:
        def __getattr__(self, n):
            return getattr(db_session, n)

        def commit(self):
            db_session.flush()

    assert create_superadmin(_NoCommit(), "cli-admin@example.com") == 0
    u = db_session.scalar(select(User).where(User.email == "cli-admin@example.com"))
    assert u.must_change_password is True


# ---- pending session / re-login / limiter ------------------------------------------------------
def test_pending_session_lives_five_minutes(sclient, make_user, db_session):
    u = make_user("pending@example.com")
    _login(sclient, u.email)
    row = db_session.scalar(select(DbSession).where(DbSession.user_id == u.id))
    left = row.expires_at - datetime.now(UTC)
    assert timedelta(minutes=4) < left <= timedelta(minutes=5, seconds=5)
    assert row.mfa_verified_at is None


def test_relogin_deletes_the_presented_session(sclient, make_user, db_session):
    u = make_user("relogin@example.com")
    _login(sclient, u.email)
    first = sclient.cookies.get("sid")
    _login(sclient, u.email)
    from app.security.sessions import hash_token

    assert db_session.scalar(select(DbSession).where(DbSession.token_hash == hash_token(first))) is None
    assert db_session.scalar(select(DbSession.id).where(DbSession.user_id == u.id)) is not None


def test_change_password_failures_do_not_lock_the_login(sclient, make_user, full_login):
    u = make_user("cp@example.com")
    csrf = full_login(u)
    codes = [sclient.post("/api/auth/change-password", headers={H: csrf},
                          json={"current_password": f"wrong-pass-{i}", "new_password": NEW_PW}).status_code
             for i in range(ratelimit.PASSWORD_CHANGE_LIMIT + 1)]
    assert codes[:ratelimit.PASSWORD_CHANGE_LIMIT] == [401] * ratelimit.PASSWORD_CHANGE_LIMIT
    assert codes[-1] == 429
    sclient.cookies.clear()
    assert _login(sclient, u.email).status_code == 200  # the login key was never touched


# ---- TOTP replay ------------------------------------------------------------------------------
def test_totp_step_is_recorded_and_older_or_equal_steps_are_refused(sclient, make_user, db_session):
    u = make_user("step@example.com")
    totp = pyotp.TOTP(u.totp)
    now = datetime.now(UTC)
    r = _login(sclient, u.email)
    assert sclient.post("/api/auth/mfa/verify", json={"code": totp.at(now)},
                        headers={H: r.json()["csrf_token"]}).status_code == 200
    db_session.refresh(u)
    assert u.last_totp_step == int(now.timestamp()) // 30
    sclient.cookies.clear()
    r = _login(sclient, u.email)
    previous = totp.at(now - timedelta(seconds=30))  # still inside valid_window=1, but older
    assert sclient.post("/api/auth/mfa/verify", json={"code": previous},
                        headers={H: r.json()["csrf_token"]}).status_code == 401


# ---- CSRF key, audit target ---------------------------------------------------------------------
def test_csrf_key_is_hkdf_derived_not_the_raw_secret():
    from app.config import get_settings
    from app.security.sessions import csrf_for

    token_hash = "a" * 64
    raw = hmac.new(get_settings().app_secret_key.encode(), token_hash.encode(), hashlib.sha256).hexdigest()
    assert csrf_for(token_hash) != raw
    assert csrf_for(token_hash) == csrf_for(token_hash)


def test_unknown_email_audit_target_is_hashed(sclient, db_session):
    typed = "Nobody-Here@Example.com"
    assert _login(sclient, typed, "whatever-pass").status_code == 401
    rows = db_session.scalars(select(AuditLog).where(AuditLog.action == "login.failure")).all()
    assert rows
    t = rows[-1].target
    assert t.startswith("email-sha256:") and "nobody" not in t.lower()
    assert t == "email-sha256:" + hashlib.sha256(typed.strip().lower().encode()).hexdigest()[:16]


# ---- SEC3: CSRF on pending-MFA endpoints ---------------------------------------------------------
def test_pending_session_mfa_endpoints_require_csrf(sclient, make_user):
    enrolled = make_user("csrf1@example.com")
    _login(sclient, enrolled.email)
    r = sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(enrolled.totp).now()})
    assert r.status_code == 403
    r = sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(enrolled.totp).now()},
                     headers={H: "forged"})
    assert r.status_code == 403
    sclient.cookies.clear()
    fresh = make_user("csrf2@example.com", enrolled=False)
    _login(sclient, fresh.email)
    assert sclient.post("/api/auth/mfa/enroll").status_code == 403
    assert sclient.post("/api/auth/mfa/enroll", headers={H: "forged"}).status_code == 403


# ---- I10: concurrent demotion ------------------------------------------------------------------
def test_concurrent_super_admin_demotions_never_deadlock(engine, monkeypatch):
    """Two SUPER_ADMINs demote each other at the same time: exactly one wins (409 for the
    other, 'last super admin'), never zero super admins, never a 500/deadlock."""
    from fastapi import HTTPException

    from app.api import super_users

    with OrmSession(engine) as s:
        a = User(email="race-a@example.com", password_hash="x", role="SUPER_ADMIN", active=True)
        b = User(email="race-b@example.com", password_hash="x", role="SUPER_ADMIN", active=True)
        s.add_all([a, b])
        s.commit()
        ids = (a.id, b.id)
    barrier = threading.Barrier(2, timeout=5)
    real_get = super_users._get

    def slow_get(db, user_id):
        u = real_get(db, user_id)
        try:
            barrier.wait()  # both hold their first lock before taking the next one
        except threading.BrokenBarrierError:
            pass
        return u

    monkeypatch.setattr(super_users, "_get", slow_get)
    results: dict[str, object] = {}

    def run(actor_id, target_id, name):
        with OrmSession(engine) as db:
            actor = db.get(User, actor_id)
            try:
                super_users.apply_user_update(
                    db, actor, target_id, super_users.UpdateUser(role="ADMIN"))
                db.commit()
                results[name] = 200
            except HTTPException as e:
                db.rollback()
                results[name] = (e.status_code, e.detail)
            except Exception as e:  # noqa: BLE001
                db.rollback()
                results[name] = type(e).__name__

    t1 = threading.Thread(target=run, args=(ids[0], ids[1], "a"))
    t2 = threading.Thread(target=run, args=(ids[1], ids[0], "b"))
    try:
        t1.start(); t2.start(); t1.join(20); t2.join(20)
        assert sorted(map(str, results.values())) == sorted(["200", str((409, "last super admin"))]), results
        with OrmSession(engine) as s:
            supers = s.scalars(select(User).where(User.id.in_(ids), User.role == "SUPER_ADMIN")).all()
            assert len(supers) == 1
    finally:
        with OrmSession(engine) as s:
            from sqlalchemy import delete

            s.execute(delete(AuditLog).where(AuditLog.target.in_([str(i) for i in ids]) | AuditLog.actor_id.in_(ids)))
            s.execute(delete(User).where(User.id.in_(ids)))
            s.commit()
