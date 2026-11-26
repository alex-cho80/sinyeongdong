from datetime import UTC, datetime, timedelta

import pyotp
from sqlalchemy import select, text

from app.models import AuditLog, User
from app.models import Session as DbSession
from app.security.sessions import create_session, hash_token

H = "X-CSRF-Token"


def _login(client, email, password="correct-horse-battery"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_login_without_mfa_gives_no_admin_access(sclient, make_user):
    u = make_user("a@example.com")
    r = _login(sclient, u.email)
    assert r.status_code == 200
    assert r.json()["mfa_required"] is True
    assert sclient.get("/api/admin/assets/parcels").status_code == 401


def test_login_with_valid_totp_grants_session(sclient, make_user, full_login):
    u = make_user("b@example.com")
    full_login(u)
    r = sclient.get("/api/admin/assets/parcels")
    assert r.status_code == 200
    assert r.json() == {"items": [], "total": 0}


def test_session_cookie_flags(sclient, make_user):
    u = make_user("c@example.com")
    r = _login(sclient, u.email)
    sc = r.headers["set-cookie"].lower()
    assert sc.startswith("sid=")
    assert "httponly" in sc and "secure" in sc and "samesite=strict" in sc
    assert "path=/" in sc


def test_wrong_password_and_wrong_totp_rejected_same_message(sclient, make_user):
    u = make_user("d@example.com")
    bad_pw = _login(sclient, u.email, "wrong-password-123")
    unknown = _login(sclient, "nobody@example.com")
    r = _login(sclient, u.email)
    csrf = r.json()["csrf_token"]
    bad_totp = sclient.post("/api/auth/mfa/verify", json={"code": "000000"}, headers={H: csrf})
    assert bad_pw.status_code == unknown.status_code == bad_totp.status_code == 401
    assert bad_pw.json() == unknown.json() == bad_totp.json() == {"detail": "invalid credentials"}


def test_non_get_without_csrf_header_is_403(sclient, make_user, full_login):
    u = make_user("e@example.com", role="SUPER_ADMIN")
    csrf = full_login(u)
    body = {"email": "new@example.com", "role": "ADMIN", "password": "a-long-password-1"}
    assert sclient.post("/api/super/users", json=body).status_code == 403
    assert sclient.post("/api/super/users", json=body, headers={H: "bogus"}).status_code == 403
    assert sclient.post("/api/super/users", json=body, headers={H: csrf}).status_code == 201


def test_mfa_verify_and_logout_require_csrf(sclient, make_user):
    u = make_user("f@example.com")
    _login(sclient, u.email)
    r = sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).now()})
    assert r.status_code == 403
    assert sclient.post("/api/auth/logout").status_code == 403


def test_every_admin_route_rejects_anonymous(sclient):
    from app.main import app

    # Newer FastAPI wraps included routers (app.routes no longer lists them flat),
    # so enumerate the effective routes via the generated OpenAPI paths.
    checked = 0
    for path, ops in app.openapi()["paths"].items():
        if not (path.startswith("/api/admin") or path.startswith("/api/super")):
            continue
        concrete = path.replace("{", "").replace("}", "")
        for method in ops:
            r = sclient.request(method.upper(), concrete, json={})
            assert r.status_code == 401, (method, path, r.status_code)
            checked += 1
    assert checked >= 2


def _walk(routes, prefix="", visible=True):
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            ctx = r.include_context
            yield from _walk(
                inner.routes,
                prefix + (ctx.prefix or ""),
                visible and ctx.include_in_schema,
            )
        elif hasattr(r, "routes") and getattr(r, "path", None) is not None:  # Mount
            yield from _walk(r.routes, prefix + r.path, visible)
        elif hasattr(r, "path"):
            yield prefix + r.path, visible and getattr(r, "include_in_schema", True), r


def test_no_hidden_admin_or_super_routes():
    from app.main import app

    found = [
        (path, vis) for path, vis, _ in _walk(app.routes)
        if path.startswith("/api/admin") or path.startswith("/api/super")
    ]
    assert len(found) >= 2
    assert all(vis for _, vis in found), found
    # walker and OpenAPI must agree on the protected path set
    openapi = {p for p in app.openapi()["paths"] if p.startswith(("/api/admin", "/api/super"))}
    assert {p for p, _ in found} == openapi


def test_admin_cannot_call_super_routes(sclient, make_user, full_login):
    u = make_user("g@example.com", role="ADMIN")
    csrf = full_login(u)
    body = {"email": "x@example.com", "role": "READ_ONLY", "password": "a-long-password-1"}
    assert sclient.post("/api/super/users", json=body, headers={H: csrf}).status_code == 403


def test_audit_log_written_on_login_and_user_creation(sclient, make_user, full_login, db_session):
    u = make_user("h@example.com", role="SUPER_ADMIN")
    _login(sclient, u.email, "wrong-password-123")
    csrf = full_login(u)
    body = {"email": "created@example.com", "role": "DATA_ENTRY", "password": "a-long-password-1"}
    assert sclient.post("/api/super/users", json=body, headers={H: csrf}).status_code == 201
    actions = [a.action for a in db_session.scalars(select(AuditLog))]
    assert "login.failure" in actions
    assert "login.success" in actions
    assert "user.create" in actions
    blob = " ".join(str(a.detail) + str(a.target) for a in db_session.scalars(select(AuditLog)))
    assert "a-long-password-1" not in blob and "correct-horse" not in blob


def test_passwords_not_stored_plaintext(sclient, make_user, full_login, db_session):
    u = make_user("i@example.com", role="SUPER_ADMIN")
    csrf = full_login(u)
    sclient.post(
        "/api/super/users",
        json={"email": "j@example.com", "role": "ADMIN", "password": "a-long-password-1"},
        headers={H: csrf},
    )
    for user in db_session.scalars(select(User)):
        assert user.password_hash.startswith("$argon2id$")
    created = db_session.scalar(select(User).where(User.email == "j@example.com"))
    assert created and "a-long-password-1" not in created.password_hash


def test_short_initial_password_rejected(sclient, make_user, full_login):
    u = make_user("k@example.com", role="SUPER_ADMIN")
    csrf = full_login(u)
    r = sclient.post(
        "/api/super/users",
        json={"email": "l@example.com", "role": "ADMIN", "password": "short"},
        headers={H: csrf},
    )
    assert r.status_code == 422


def test_session_token_never_stored_plaintext(sclient, make_user, db_session):
    u = make_user("m@example.com")
    _login(sclient, u.email)
    token = sclient.cookies.get("sid")
    assert token
    rows = db_session.execute(text("SELECT token_hash FROM sessions")).scalars().all()
    assert token not in rows
    assert hash_token(token) in rows
    assert len(hash_token(token)) == 64


def test_expired_session_rejected(sclient, make_user, db_session):
    u = make_user("n@example.com")
    token = create_session(db_session, u, mfa_verified=True)
    sclient.cookies.set("sid", token)
    assert sclient.get("/api/admin/assets/parcels").status_code == 200
    row = db_session.scalar(select(DbSession).where(DbSession.token_hash == hash_token(token)))
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.flush()
    assert sclient.get("/api/admin/assets/parcels").status_code == 401


def test_logout_invalidates_session_server_side(sclient, make_user, full_login, db_session):
    u = make_user("o@example.com")
    csrf = full_login(u)
    token = sclient.cookies.get("sid")
    assert sclient.post("/api/auth/logout", headers={H: csrf}).status_code == 200
    assert (
        db_session.scalar(select(DbSession).where(DbSession.token_hash == hash_token(token)))
        is None
    )
    sclient.cookies.set("sid", token)  # replay the old cookie
    assert sclient.get("/api/admin/assets/parcels").status_code == 401


def test_inactive_user_cannot_login_and_session_rejected(
    sclient, make_user, full_login, db_session
):
    gone = make_user("p@example.com", active=False)
    r = _login(sclient, gone.email)
    assert r.status_code == 401 and r.json() == {"detail": "invalid credentials"}
    u = make_user("q@example.com")
    full_login(u)
    assert sclient.get("/api/admin/assets/parcels").status_code == 200
    u.active = False
    db_session.flush()
    assert sclient.get("/api/admin/assets/parcels").status_code == 401


def test_lockout_after_five_failures(sclient, make_user):
    u = make_user("r@example.com")
    for _ in range(5):
        assert _login(sclient, u.email, "wrong-password-123").status_code == 401
    assert _login(sclient, u.email, "wrong-password-123").status_code == 429
    assert _login(sclient, u.email).status_code == 429  # even the right password


def test_enrollment_flow(sclient, make_user, db_session):
    u = make_user("s@example.com", enrolled=False)
    r = _login(sclient, u.email)
    assert r.json()["enrollment_required"] is True
    csrf = r.json()["csrf_token"]
    assert sclient.get("/api/admin/assets/parcels").status_code == 401  # not enrolled
    e = sclient.post("/api/auth/mfa/enroll", headers={H: csrf})
    assert e.status_code == 200
    secret = e.json()["secret"]
    assert e.json()["otpauth_uri"].startswith("otpauth://totp/")
    assert sclient.post("/api/auth/mfa/enroll", headers={H: csrf}).json()["secret"] == secret
    v = sclient.post(
        "/api/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers={H: csrf}
    )
    assert v.status_code == 200
    assert sclient.get("/api/admin/assets/parcels").status_code == 200
    db_session.refresh(u)
    assert u.mfa_enrolled is True
    csrf2 = v.json()["csrf_token"]
    assert sclient.post("/api/auth/mfa/enroll", headers={H: csrf2}).status_code == 409


def test_mfa_secret_encrypted_at_rest(make_user):
    u = make_user("t@example.com")
    assert u.totp not in u.mfa_secret_encrypted


def test_me_requires_full_session_and_returns_csrf(sclient, make_user, full_login):
    u = make_user("me@example.com", role="READ_ONLY")
    assert sclient.get("/api/auth/me").status_code == 401
    r = _login(sclient, u.email)
    assert sclient.get("/api/auth/me").status_code == 401  # pending
    csrf = full_login(u)
    me = sclient.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {"email": u.email, "role": "READ_ONLY", "csrf_token": csrf,
                         "must_change_password": False}


def test_session_rotated_at_mfa_completion(sclient, make_user, db_session):
    u = make_user("rot@example.com")
    r = _login(sclient, u.email)
    pending = sclient.cookies.get("sid")
    csrf = r.json()["csrf_token"]
    sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).now()}, headers={H: csrf})
    full = sclient.cookies.get("sid")
    assert full != pending
    assert db_session.scalar(select(DbSession).where(DbSession.token_hash == hash_token(pending))) is None
    # the old pending token (and its csrf) is dead
    sclient.cookies.set("sid", pending)
    assert sclient.get("/api/auth/me").status_code == 401


NEW_PW = "another-long-password-9"


def test_change_password_success_revokes_other_sessions(sclient, make_user, full_login, db_session):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.security.passwords import verify_password

    u = make_user("cp@example.com")
    csrf = full_login(u)
    mine = sclient.cookies.get("sid")
    other = create_session(db_session, u, mfa_verified=True)
    other_client = TestClient(app, base_url="https://testserver")
    other_client.cookies.set("sid", other)
    assert other_client.get("/api/admin/assets/parcels").status_code == 200
    r = sclient.post(
        "/api/auth/change-password",
        json={"current_password": "correct-horse-battery", "new_password": NEW_PW},
        headers={H: csrf},
    )
    assert r.status_code == 200
    db_session.refresh(u)
    assert verify_password(NEW_PW, u.password_hash)
    assert other_client.get("/api/admin/assets/parcels").status_code == 401  # old token
    assert sclient.cookies.get("sid") == mine
    assert sclient.get("/api/admin/assets/parcels").status_code == 200  # current kept
    acts = [a for a in db_session.scalars(select(AuditLog)) if a.action == "password.change"]
    assert len(acts) == 1
    blob = str(acts[0].detail) + str(acts[0].target)
    assert NEW_PW not in blob and "correct-horse" not in blob and "argon2" not in blob


def test_change_password_wrong_current_generic_and_rate_limited(sclient, make_user, full_login):
    u = make_user("cp2@example.com")
    csrf = full_login(u)
    body = {"current_password": "wrong-password-123", "new_password": NEW_PW}
    for _ in range(5):
        r = sclient.post("/api/auth/change-password", json=body, headers={H: csrf})
        assert r.status_code == 401 and r.json() == {"detail": "invalid credentials"}
    assert sclient.post("/api/auth/change-password", json=body, headers={H: csrf}).status_code == 429


def test_change_password_policy_and_csrf(sclient, make_user, full_login):
    u = make_user("cp3@example.com")
    csrf = full_login(u)
    url = "/api/auth/change-password"
    cur = "correct-horse-battery"
    assert sclient.post(url, json={"current_password": cur, "new_password": "short"}, headers={H: csrf}).status_code == 422
    assert sclient.post(url, json={"current_password": cur, "new_password": cur}, headers={H: csrf}).status_code == 422
    assert sclient.post(url, json={"current_password": cur, "new_password": NEW_PW}).status_code == 403


def test_change_password_requires_full_session(sclient, make_user):
    u = make_user("cp4@example.com")
    csrf = _login(sclient, u.email).json()["csrf_token"]
    r = sclient.post(
        "/api/auth/change-password",
        json={"current_password": "correct-horse-battery", "new_password": NEW_PW},
        headers={H: csrf},
    )
    assert r.status_code == 401
