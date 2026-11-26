"""Sessions, login hardening, rate limits, CORS and response headers (spec 11 / 14)."""
import re
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, User
from app.models import Session as DbSession
from app.security import ratelimit
from app.security.sessions import hash_token
from tests.security.conftest import PASSWORD

H = "X-CSRF-Token"


def _login(c, email, password=PASSWORD):
    return c.post("/api/auth/login", json={"email": email, "password": password})


def _cookie_header(resp) -> str:
    vals = resp.headers.get_list("set-cookie")
    sid = [v for v in vals if v.startswith("sid=")]
    assert len(sid) == 1, vals
    return sid[0]


def _attrs(cookie: str) -> dict:
    parts = [p.strip() for p in cookie.split(";")]
    out = {"value": parts[0].split("=", 1)[1]}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        out[k.lower()] = v or True
    return out


# ------------------------------------------------------------------ cookie flags
def test_session_cookie_flags_on_login_mfa_and_logout(sclient, make_user):
    u = make_user("flags@example.com")
    r = _login(sclient, u.email)
    pend = _attrs(_cookie_header(r))
    csrf = r.json()["csrf_token"]
    r = sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).now()},
                     headers={H: csrf})
    full = _attrs(_cookie_header(r))
    csrf = r.json()["csrf_token"]
    for name, a in (("pending", pend), ("full", full)):
        assert a.get("httponly") is True, name
        assert a.get("secure") is True, name
        assert str(a.get("samesite")).lower() == "strict", name
        assert a.get("path") == "/", name
        assert "domain" not in a, name  # host-only cookie
        assert 0 < int(a["max-age"]) <= 3600, name
        assert len(a["value"]) >= 40, name  # >= 256 bits of entropy
    r = sclient.post("/api/auth/logout", headers={H: csrf})
    cleared = _attrs(_cookie_header(r))
    assert cleared["value"] in ("", '""') and int(cleared["max-age"]) == 0
    assert cleared.get("httponly") is True and cleared.get("secure") is True


def test_cookie_is_the_only_credential_and_is_not_in_bodies(sclient, make_user, full_login):
    u = make_user("body@example.com")
    r = _login(sclient, u.email)
    token = _attrs(_cookie_header(r))["value"]
    assert token not in r.text
    full_login_csrf = sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).now()},
                                   headers={H: r.json()["csrf_token"]})
    assert _attrs(_cookie_header(full_login_csrf))["value"] not in full_login_csrf.text
    # nothing but the cookie authenticates: not a header, not a query param
    new = TestClient(app, base_url="https://testserver")
    tok = sclient.cookies.get("sid")
    for kw in ({"headers": {"Authorization": f"Bearer {tok}"}}, {"params": {"sid": tok}},
               {"headers": {"X-Session": tok}}):
        assert new.get("/api/auth/me", **kw).status_code == 401
    new.close()


def test_session_token_stored_only_as_hash(sclient, make_user, db_session):
    u = make_user("hash@example.com")
    token = _attrs(_cookie_header(_login(sclient, u.email)))["value"]
    rows = db_session.scalars(select(DbSession)).all()
    assert rows and all(token not in (r.token_hash or "") for r in rows)
    assert any(r.token_hash == hash_token(token) for r in rows)
    # I9: a password-only (MFA pending) session lives 5 minutes; the full one gets the
    # configured TTL (checked in test_account_lifecycle / below via mfa_verified rows)
    ttl = [r.expires_at - datetime.now(UTC) for r in rows]
    assert all(timedelta(minutes=4) < t <= timedelta(minutes=5, seconds=5) for t in ttl)


# ------------------------------------------------------------------ fixation / rotation
def test_session_token_rotates_at_mfa_and_old_token_dies(sclient, make_user, db_session):
    u = make_user("rot@example.com")
    r = _login(sclient, u.email)
    pending = _attrs(_cookie_header(r))["value"]
    r = sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).now()},
                     headers={H: r.json()["csrf_token"]})
    full = _attrs(_cookie_header(r))["value"]
    assert pending != full
    assert db_session.scalar(select(DbSession).where(DbSession.token_hash == hash_token(pending))) is None
    other = TestClient(app, base_url="https://testserver")
    other.cookies.set("sid", pending, domain="testserver", path="/")
    assert other.get("/api/auth/me").status_code == 401  # the pre-MFA token is dead
    other.close()


def test_attacker_supplied_session_cookie_is_never_adopted(sclient, make_user, db_session):
    """Session fixation: a cookie planted before login must not become the logged-in session."""
    u = make_user("fix@example.com")
    planted = "attacker-chosen-session-token-0123456789abcdefghij"
    sclient.cookies.set("sid", planted, domain="testserver", path="/")
    r = _login(sclient, u.email)
    issued = _attrs(_cookie_header(r))["value"]
    assert issued != planted
    csrf = r.json()["csrf_token"]
    sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).now()}, headers={H: csrf})
    attacker = TestClient(app, base_url="https://testserver")
    attacker.cookies.set("sid", planted, domain="testserver", path="/")
    assert attacker.get("/api/auth/me").status_code == 401
    attacker.close()
    assert db_session.scalar(select(DbSession).where(DbSession.token_hash == hash_token(planted))) is None


def test_pending_session_cannot_be_upgraded_by_replaying_a_stolen_totp_on_another_account(
    sclient, make_user
):
    a, b = make_user("a1@example.com"), make_user("b1@example.com")
    r = _login(sclient, a.email)
    csrf = r.json()["csrf_token"]
    r = sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(b.totp).now()}, headers={H: csrf})
    assert r.status_code == 401  # B's code never completes A's login
    assert sclient.get("/api/admin/dashboard").status_code == 401


def test_two_sessions_are_independent_and_logout_kills_only_its_own(sclient, make_user, full_login):
    u = make_user("two@example.com")
    csrf1 = full_login(u)
    tok1 = sclient.cookies.get("sid")
    second = TestClient(app, base_url="https://testserver")
    r = _login(second, u.email)
    # I9 replay protection: the code already used by the first login is refused; the next
    # step's code (accepted within the +-1 step drift window) logs the second session in
    import time as _t

    r = second.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).at(_t.time() + 30)},
                    headers={H: r.json()["csrf_token"]})
    assert r.status_code == 200
    assert second.post("/api/auth/logout", headers={H: r.json()["csrf_token"]}).status_code == 200
    assert second.get("/api/auth/me").status_code == 401
    sclient.cookies.set("sid", tok1, domain="testserver", path="/")
    assert sclient.get("/api/auth/me").status_code == 200
    second.close()
    assert csrf1


def test_logout_invalidates_server_side_even_if_cookie_is_replayed(sclient, make_user, full_login, db_session):
    u = make_user("out@example.com")
    csrf = full_login(u)
    token = sclient.cookies.get("sid")
    assert sclient.post("/api/auth/logout", headers={H: csrf}).status_code == 200
    assert db_session.scalar(select(DbSession).where(DbSession.token_hash == hash_token(token))) is None
    replay = TestClient(app, base_url="https://testserver")
    replay.cookies.set("sid", token, domain="testserver", path="/")
    for path in ("/api/auth/me", "/api/admin/dashboard"):
        assert replay.get(path).status_code == 401
    assert replay.post("/api/auth/logout", headers={H: csrf}).status_code == 401
    replay.close()


def test_expired_session_rejected_on_every_kind_of_route(sclient, make_user, full_login, db_session):
    u = make_user("exp@example.com", role="SUPER_ADMIN")
    csrf = full_login(u)
    row = db_session.scalars(select(DbSession).where(DbSession.user_id == u.id)).one()
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.flush()
    assert sclient.get("/api/admin/dashboard").status_code == 401
    assert sclient.get("/api/super/users").status_code == 401
    assert sclient.post("/api/admin/districts", json={"name": "x"}, headers={H: csrf}).status_code == 401
    assert sclient.post("/api/auth/logout", headers={H: csrf}).status_code == 401


def test_deactivated_user_loses_access_immediately_and_cannot_log_in(
    sclient, make_user, full_login, db_session
):
    u = make_user("deact@example.com", role="ADMIN")
    full_login(u)
    assert sclient.get("/api/admin/dashboard").status_code == 200
    u.active = False
    db_session.flush()
    assert sclient.get("/api/admin/dashboard").status_code == 401
    r = _login(TestClient(app, base_url="https://testserver"), u.email)
    assert r.status_code == 401 and r.json() == {"detail": "invalid credentials"}


# ------------------------------------------------------------------ uniform errors / lockout
def test_login_failures_are_indistinguishable(sclient, make_user, db_session):
    good = make_user("exists@example.com")
    inactive = make_user("inactive@example.com", active=False)
    unenrolled = make_user("unenrolled@example.com", enrolled=False)
    cases = {
        "unknown user": _login(sclient, "ghost@example.com"),
        "wrong password": _login(sclient, good.email, "wrong-password-123"),
        "inactive + right password": _login(sclient, inactive.email),
        "inactive + wrong password": _login(sclient, inactive.email, "wrong-password-123"),
        "weird email": _login(sclient, "' OR 1=1 --"),
    }
    # wrong TOTP (password was right): same status and message
    r = _login(sclient, good.email)
    cases["wrong totp"] = sclient.post("/api/auth/mfa/verify", json={"code": "000000"},
                                       headers={H: r.json()["csrf_token"]})
    r = _login(sclient, unenrolled.email)
    cases["totp before enrollment"] = sclient.post(
        "/api/auth/mfa/verify", json={"code": "123456"}, headers={H: r.json()["csrf_token"]})
    seen = {(c.status_code, c.text) for n, c in cases.items() if n != "totp before enrollment"}
    assert seen == {(401, '{"detail":"invalid credentials"}')}, {n: (c.status_code, c.text) for n, c in cases.items()}
    # no cookie is issued on any failure
    for n in ("unknown user", "wrong password", "inactive + right password"):
        assert "set-cookie" not in cases[n].headers, n


def test_totp_rejects_malformed_codes_without_500(sclient, make_user):
    u = make_user("totpfmt@example.com")
    csrf = _login(sclient, u.email).json()["csrf_token"]
    for code in ("", "abcdef", "12345", "1234567", "１２３４５６", "123 456", "0" * 16, "\x00" * 6):
        r = sclient.post("/api/auth/mfa/verify", json={"code": code}, headers={H: csrf})
        assert r.status_code in (401, 422, 429), (code, r.status_code)  # 429: lockout kicked in


def test_lockout_after_five_failures_then_429_even_with_correct_password(sclient, make_user):
    u = make_user("lock@example.com")
    for i in range(5):
        assert _login(sclient, u.email, f"wrong-password-{i}").status_code == 401
    r = _login(sclient, u.email)  # correct password
    assert r.status_code == 429 and "retry-after" in r.headers
    assert "set-cookie" not in r.headers


def test_totp_failures_count_toward_the_same_lockout(sclient, make_user):
    u = make_user("lock2@example.com")
    csrf = _login(sclient, u.email).json()["csrf_token"]
    for _ in range(4):
        assert sclient.post("/api/auth/mfa/verify", json={"code": "000000"},
                            headers={H: csrf}).status_code == 401
    codes = [sclient.post("/api/auth/mfa/verify", json={"code": "000000"}, headers={H: csrf}).status_code
             for _ in range(2)]
    assert 429 in codes
    # a correct code is refused while locked
    assert sclient.post("/api/auth/mfa/verify", json={"code": pyotp.TOTP(u.totp).now()},
                        headers={H: csrf}).status_code == 429


def test_lockout_expires_after_the_window(sclient, make_user, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ratelimit.login_limiter, "_time", lambda: now[0])
    u = make_user("lock3@example.com")
    for i in range(5):
        _login(sclient, u.email, f"wrong-{i}")
    assert _login(sclient, u.email).status_code == 429
    now[0] += ratelimit.LOGIN_WINDOW_S + 1
    assert _login(sclient, u.email).status_code == 200


def test_lockout_is_per_account_not_a_global_denial_of_service(sclient, make_user):
    victim, other = make_user("victim@example.com"), make_user("other@example.com")
    for i in range(6):
        _login(sclient, victim.email, f"wrong-{i}")
    assert _login(sclient, other.email).status_code == 200


def test_account_lockout_is_independent_of_source_ip(make_user, db_session):
    """C3.5 (was xfail): a per-ACCOUNT counter (10 failures / 15 min, any IP) on top of
    the (email, IP) 5 / 15 min limit. Rotating source IPs no longer gives unlimited
    guesses. Trade-off: an attacker can lock a known account out for the window
    (victim lockout); MFA + audit + the window bound it (docs/19)."""
    from app.db import get_session

    u = make_user("spray@example.com")
    app.dependency_overrides[get_session] = lambda: db_session
    try:
        for i in range(ratelimit.LOGIN_ACCOUNT_LIMIT):
            c = TestClient(app, base_url="https://testserver", client=(f"198.51.100.{i + 1}", 4000))
            assert _login(c, u.email, f"wrong-{i}").status_code == 401
        c = TestClient(app, base_url="https://testserver", client=("198.51.100.99", 4000))
        r = _login(c, u.email)  # correct password, fresh IP: still refused
        assert r.status_code == 429 and "retry-after" in r.headers
    finally:
        app.dependency_overrides.clear()


def test_account_limit_is_ten_and_ip_limit_stays_five():
    assert ratelimit.LOGIN_ACCOUNT_LIMIT == 10 and ratelimit.LOGIN_LIMIT == 5
    assert ratelimit.LOGIN_WINDOW_S == 15 * 60


def test_totp_code_cannot_be_replayed(sclient, make_user):
    """I9 (was xfail): users.last_totp_step refuses a code whose time step is not newer."""
    u = make_user("replay@example.com")
    code = pyotp.TOTP(u.totp).now()
    r = _login(sclient, u.email)
    assert sclient.post("/api/auth/mfa/verify", json={"code": code},
                        headers={H: r.json()["csrf_token"]}).status_code == 200
    second = TestClient(app, base_url="https://testserver")
    r = _login(second, u.email)
    assert second.post("/api/auth/mfa/verify", json={"code": code},
                       headers={H: r.json()["csrf_token"]}).status_code == 401
    second.close()


# ------------------------------------------------------------------ password storage
def test_passwords_are_argon2id_hashed_and_salted(sclient, make_user, db_session):
    a, b = make_user("h1@example.com"), make_user("h2@example.com")
    assert a.password_hash.startswith("$argon2id$") and b.password_hash.startswith("$argon2id$")
    assert a.password_hash != b.password_hash  # per-user salt
    assert PASSWORD not in a.password_hash
    m = re.match(r"\$argon2id\$v=19\$m=(\d+),t=(\d+),p=(\d+)\$", a.password_hash)
    assert m and int(m.group(1)) >= 19456 and int(m.group(2)) >= 2  # OWASP minimums


def test_password_policy_and_no_password_echo(sclient, make_user, full_login):
    csrf = full_login(make_user("pol@example.com", role="SUPER_ADMIN"))
    r = sclient.post("/api/super/users", headers={H: csrf},
                     json={"email": "pw1@example.com", "role": "ADMIN", "password": "Zq9!x"})
    assert r.status_code == 422 and "Zq9!x" not in r.text
    r = sclient.post("/api/auth/change-password", headers={H: csrf},
                     json={"current_password": PASSWORD, "new_password": "Tq7#y"})
    assert r.status_code == 422 and "Tq7#y" not in r.text


# ------------------------------------------------------------------ public rate limit
def test_public_api_rate_limited_per_client_with_429(sclient, monkeypatch):
    """C3: only cache MISSES count (cache disabled here so every request is a miss)."""
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "public_cache_seconds", 0)
    limit = s.public_rate_limit
    from app.api.public import reset_public_cache

    reset_public_cache()  # an earlier test may have left a fresh cache entry (hits are free)
    ratelimit.public_limiter.clear()
    try:
        codes = [sclient.get("/api/public/summary").status_code for _ in range(limit + 3)]
        assert codes[:limit] == [200] * limit
        assert codes[limit:] == [429, 429, 429]
        # another client address is unaffected
        other = TestClient(app, base_url="https://testserver", client=("198.51.100.7", 1))
        assert other.get("/api/public/summary").status_code == 200
        other.close()
    finally:
        ratelimit.public_limiter.clear()


# ------------------------------------------------------------------ CORS
ORIGINS = ["https://evil.example", "http://localhost:3000", "null"]


def test_no_cors_middleware_and_no_cors_headers_anywhere(sclient, make_user, full_login):
    assert not [m for m in app.user_middleware if "CORS" in m.cls.__name__]
    full_login(make_user("cors@example.com", role="SUPER_ADMIN"))
    paths = ["/api/health", "/api/public/summary", "/api/auth/login", "/api/auth/me",
             "/api/admin/dashboard", "/api/admin/people/owners", "/api/super/users"]
    for origin in ORIGINS:
        for p in paths:
            for r in (sclient.get(p, headers={"Origin": origin}),
                      sclient.options(p, headers={"Origin": origin,
                                                  "Access-Control-Request-Method": "POST",
                                                  "Access-Control-Request-Headers": "x-csrf-token"}),
                      sclient.post(p, json={}, headers={"Origin": origin})):
                low = {k.lower(): v for k, v in r.headers.items()}
                assert not [k for k in low if k.startswith("access-control-")], (origin, p, r.request.method, low)


# ------------------------------------------------------------------ response headers
def test_security_headers_on_every_kind_of_api_response(sclient, make_user, full_login):
    csrf = full_login(make_user("hdr@example.com", role="SUPER_ADMIN"))
    responses = [
        sclient.get("/api/health"), sclient.get("/api/public/summary"),
        sclient.get("/api/admin/dashboard"), sclient.get("/api/admin/people/owners"),
        sclient.get("/api/super/users"), sclient.get("/api/admin/exports/parcels"),
        sclient.get("/api/admin/people/owners/not-a-uuid"),  # 422
        sclient.get("/api/admin/nope"),  # 404
        sclient.post("/api/admin/districts", json={}, headers={H: csrf}),  # 422
        sclient.post("/api/public/summary"),  # 405
    ]
    anon = TestClient(app, base_url="https://testserver")
    responses += [anon.get("/api/admin/dashboard"), anon.post("/api/auth/login", json={"email": "a", "password": "b"})]
    anon.close()
    for r in responses:
        h = {k.lower(): v for k, v in r.headers.items()}
        loc = f"{r.request.method} {r.request.url.path} {r.status_code}"
        assert h.get("x-content-type-options") == "nosniff", loc
        assert h.get("x-frame-options") == "DENY", loc
        assert "frame-ancestors 'none'" in h.get("content-security-policy", ""), loc
        assert h.get("referrer-policy"), loc
        if r.request.url.path.startswith(("/api/admin", "/api/super", "/api/auth")):
            assert "no-store" in h.get("cache-control", ""), loc
    # the public summary stays cacheable (documented), private data is not
    assert "public" in sclient.get("/api/public/summary").headers["cache-control"]
