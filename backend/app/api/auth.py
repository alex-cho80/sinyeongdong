from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.models import Session as DbSession
from app.models import User
from app.security import ratelimit
from app.security.crypto import decrypt_mfa_secret, encrypt_mfa_secret
from app.security.mfa import new_totp_secret, provisioning_uri, verify_totp
from app.security.passwords import hash_password, verify_dummy, verify_password
from app.security.sessions import (
    AuthContext,
    any_session,
    clear_session_cookie,
    create_session,
    csrf_for,
    full_session,
    hash_token,
    set_session_cookie,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

INVALID = "invalid credentials"


class LoginBody(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class VerifyBody(BaseModel):
    code: str = Field(min_length=1, max_length=16)


class ChangePasswordBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=128)

    @model_validator(mode="after")
    def _differs(self) -> "ChangePasswordBody":
        if self.new_password == self.current_password:
            raise ValueError("new password must differ from the current one")
        return self


def _limit_key(email: str, request: Request) -> str:
    # request.client is the real client address (uvicorn --proxy-headers, trusted Next proxy).
    ip = request.client.host if request.client else "unknown"
    return f"login:{email}|{ip}"


def _account_key(key: str) -> str:
    """Per-account key derived from the (email, IP) key: counts failures from ANY IP."""
    return "login-account:" + key.removeprefix("login:").rsplit("|", 1)[0]


def _locked_out(key: str) -> bool:
    """Locked when the (email, IP) limit (5 / 15 min) OR the per-account limit
    (10 / 15 min from any IP) is reached. Trade-off (docs/19): anyone who knows an
    email can keep that account locked for the window (victim lockout); MFA, the
    audit trail and the bounded window are the mitigations."""
    lim = ratelimit.login_limiter
    return lim.blocked(key, ratelimit.LOGIN_LIMIT, ratelimit.LOGIN_WINDOW_S) or lim.blocked(
        _account_key(key), ratelimit.LOGIN_ACCOUNT_LIMIT, ratelimit.LOGIN_WINDOW_S)


def _too_many() -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="too many attempts, try again later",
        headers={"Retry-After": str(ratelimit.LOGIN_WINDOW_S)},
    )


def _fail(
    db: Session,
    key: str,
    user: User | None,
    email: str,
    stage: str,
    action: str = "login.failure",
) -> HTTPException:
    ratelimit.login_limiter.hit(key, ratelimit.LOGIN_LIMIT, ratelimit.LOGIN_WINDOW_S)
    if key.startswith("login:"):
        ratelimit.login_limiter.hit(
            _account_key(key), ratelimit.LOGIN_ACCOUNT_LIMIT, ratelimit.LOGIN_WINDOW_S)
    write_audit(db, user.id if user else None, action, email, {"stage": stage})
    db.commit()
    return HTTPException(status_code=401, detail=INVALID)


@router.post("/login")
def login(
    body: LoginBody,
    request: Request,
    response: Response,
    db: Session = Depends(get_session),
) -> dict:
    email = body.email.strip().lower()
    key = _limit_key(email, request)
    if _locked_out(key):
        write_audit(db, None, "login.locked", email, {})
        db.commit()
        raise _too_many()

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_dummy(body.password)
        raise _fail(db, key, None, email, "password")
    if not verify_password(body.password, user.password_hash) or not user.active:
        raise _fail(db, key, user, email, "password")

    token = create_session(db, user, mfa_verified=False)
    write_audit(db, user.id, "login.password_ok", email, {})
    db.commit()
    set_session_cookie(response, token)
    return {
        "mfa_required": True,
        "enrollment_required": not user.mfa_enrolled,
        "csrf_token": csrf_for(hash_token(token)),
    }


@router.post("/mfa/enroll")
def mfa_enroll(ctx: AuthContext = Depends(any_session), db: Session = Depends(get_session)) -> dict:
    user = ctx.user
    if user.mfa_enrolled:
        raise HTTPException(status_code=409, detail="mfa already enrolled")
    if user.mfa_secret_encrypted:
        secret = decrypt_mfa_secret(user.mfa_secret_encrypted)
    else:
        secret = new_totp_secret()
        user.mfa_secret_encrypted = encrypt_mfa_secret(secret)
        write_audit(db, user.id, "mfa.enroll_started", user.email, {})
        db.commit()
    return {"secret": secret, "otpauth_uri": provisioning_uri(secret, user.email)}


@router.post("/mfa/verify")
def mfa_verify(
    body: VerifyBody,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(any_session),
    db: Session = Depends(get_session),
) -> dict:
    user = ctx.user
    if ctx.mfa_verified:
        return {"csrf_token": ctx.csrf_token}
    key = _limit_key(user.email, request)
    if _locked_out(key):
        raise _too_many()
    if not user.mfa_secret_encrypted:
        raise HTTPException(status_code=400, detail="mfa enrollment required")
    if not verify_totp(decrypt_mfa_secret(user.mfa_secret_encrypted), body.code):
        raise _fail(db, key, user, user.email, "mfa")

    if not user.mfa_enrolled:
        user.mfa_enrolled = True
        write_audit(db, user.id, "mfa.enrolled", user.email, {})
    # rotate: the pending session is discarded, a fresh fully verified one is issued
    db.execute(delete(DbSession).where(DbSession.id == ctx.session.id))
    token = create_session(db, user, mfa_verified=True)
    write_audit(db, user.id, "login.success", user.email, {})
    db.commit()
    ratelimit.login_limiter.reset(key)
    ratelimit.login_limiter.reset(_account_key(key))
    set_session_cookie(response, token)
    return {"csrf_token": csrf_for(hash_token(token)), "role": user.role}


@router.post("/logout")
def logout(
    response: Response,
    ctx: AuthContext = Depends(any_session),
    db: Session = Depends(get_session),
) -> dict:
    db.execute(delete(DbSession).where(DbSession.id == ctx.session.id))
    write_audit(db, ctx.user.id, "logout", ctx.user.email, {})
    db.commit()
    clear_session_cookie(response)
    return {"ok": True}


@router.post("/change-password")
def change_password(
    body: ChangePasswordBody,
    request: Request,
    ctx: AuthContext = Depends(full_session),
    db: Session = Depends(get_session),
) -> dict:
    user = ctx.user
    key = _limit_key(user.email, request)
    if _locked_out(key):
        raise _too_many()
    if not verify_password(body.current_password, user.password_hash):
        raise _fail(db, key, user, user.email, "password_change", "password.change_failure")
    user.password_hash = hash_password(body.new_password)
    db.execute(
        delete(DbSession).where(
            DbSession.user_id == user.id, DbSession.id != ctx.session.id
        )
    )
    write_audit(db, user.id, "password.change", user.email, {"other_sessions_revoked": True})
    db.commit()
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(full_session)) -> dict:
    return {"email": ctx.user.email, "role": ctx.user.role, "csrf_token": ctx.csrf_token}
