import hashlib
import hmac
import secrets
from functools import lru_cache
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.models import Session as DbSession
from app.models import User

COOKIE_NAME = "sid"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@lru_cache(maxsize=4)
def _csrf_key(secret: str) -> bytes:
    """CSRF HMAC key, HKDF-derived with its own ``info`` (never the raw APP_SECRET_KEY,
    which also feeds the MFA-secret key with a different info)."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"csrf-token").derive(
        secret.encode())


def csrf_for(token_hash: str) -> str:
    key = get_settings().app_secret_key
    if not key:
        raise RuntimeError("APP_SECRET_KEY is not configured")
    return hmac.new(_csrf_key(key), token_hash.encode(), hashlib.sha256).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def create_session(db: Session, user: User, mfa_verified: bool = False) -> str:
    """Create a session row; returns the opaque token (only its sha256 is stored)."""
    now = _now()
    # opportunistic cleanup of this user's expired sessions
    db.execute(
        delete(DbSession).where(DbSession.user_id == user.id, DbSession.expires_at <= now)
    )
    token = secrets.token_urlsafe(32)
    s = get_settings()
    # a password-only (MFA pending) session is short-lived
    ttl = s.session_ttl_minutes if mfa_verified else s.pending_session_ttl_minutes
    db.add(
        DbSession(
            token_hash=hash_token(token),
            user_id=user.id,
            expires_at=now + timedelta(minutes=ttl),
            mfa_verified_at=now if mfa_verified else None,
        )
    )
    db.flush()
    return token


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=get_settings().session_ttl_minutes * 60,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        COOKIE_NAME, path="/", httponly=True, secure=True, samesite="strict"
    )


@dataclass
class AuthContext:
    user: User
    session: DbSession

    @property
    def mfa_verified(self) -> bool:
        return self.session.mfa_verified_at is not None

    @property
    def csrf_token(self) -> str:
        return csrf_for(self.session.token_hash)


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="not authenticated")


def _load(request: Request, db: Session) -> AuthContext:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise _unauthorized()
    row = db.scalar(select(DbSession).where(DbSession.token_hash == hash_token(token)))
    if row is None or row.expires_at <= _now():
        raise _unauthorized()
    user = db.get(User, row.user_id)
    if user is None or not user.active:
        raise _unauthorized()
    return AuthContext(user=user, session=row)


def _check_csrf(request: Request, ctx: AuthContext) -> None:
    if request.method in SAFE_METHODS:
        return
    supplied = request.headers.get(CSRF_HEADER, "")
    if not supplied or not hmac.compare_digest(supplied, ctx.csrf_token):
        raise HTTPException(status_code=403, detail="csrf token missing or invalid")


def any_session(request: Request, db: Session = Depends(get_session)) -> AuthContext:
    """Pending (password-only) or full session; CSRF enforced for unsafe methods."""
    ctx = _load(request, db)
    _check_csrf(request, ctx)
    return ctx


# Routes a session with must_change_password may still use (logout uses any_session).
PASSWORD_CHANGE_OPEN = frozenset({"/api/auth/change-password", "/api/auth/me"})


def full_session(request: Request, db: Session = Depends(get_session)) -> AuthContext:
    """Fully verified (password + TOTP) session; CSRF enforced for unsafe methods.

    While ``user.must_change_password`` is set (password chosen by someone else) only
    change-password, /me and logout are allowed: everything else is 403
    ``password_change_required``."""
    ctx = _load(request, db)
    if not ctx.mfa_verified:
        raise _unauthorized()
    _check_csrf(request, ctx)
    if ctx.user.must_change_password and request.url.path not in PASSWORD_CHANGE_OPEN:
        raise HTTPException(status_code=403, detail="password_change_required")
    return ctx


def presented_session(request: Request, db: Session) -> DbSession | None:
    """The session row of the cookie sent with this request (valid or not)."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    return db.scalar(select(DbSession).where(DbSession.token_hash == hash_token(token)))
