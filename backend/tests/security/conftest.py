import pyotp
import pytest
from fastapi.testclient import TestClient

from app.models import User
from app.security.crypto import encrypt_mfa_secret
from app.security.passwords import hash_password
from app.security.ratelimit import login_limiter

PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _reset_limiter():
    from app.security.ratelimit import password_change_limiter

    login_limiter.clear()
    password_change_limiter.clear()
    yield
    login_limiter.clear()
    password_change_limiter.clear()


@pytest.fixture
def sclient(db_session):
    """Client over https so Secure cookies are sent back."""
    from app.db import get_session
    from app.main import app

    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app, base_url="https://testserver") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(db_session):
    def _make(email, role="ADMIN", enrolled=True, active=True, password=PASSWORD):
        secret = pyotp.random_base32()
        u = User(
            email=email,
            password_hash=hash_password(password),
            role=role,
            mfa_secret_encrypted=encrypt_mfa_secret(secret),
            mfa_enrolled=enrolled,
            active=active,
        )
        db_session.add(u)
        db_session.flush()
        u.totp = secret  # test-only attribute
        return u

    return _make


@pytest.fixture
def full_login(sclient):
    """Log in with password + TOTP; returns csrf token."""

    def _login(user, password=PASSWORD):
        # TOTP replay protection (I9) refuses a second login with the same 30 s code; tests that
        # log the same user in several times within one step start from a clean slate.
        user.last_totp_step = None
        r = sclient.post("/api/auth/login", json={"email": user.email, "password": password})
        assert r.status_code == 200, r.text
        csrf = r.json()["csrf_token"]
        r = sclient.post(
            "/api/auth/mfa/verify",
            json={"code": pyotp.TOTP(user.totp).now()},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code == 200, r.text
        return r.json()["csrf_token"]

    return _login
