from collections.abc import Callable
from enum import Enum

from fastapi import Depends, HTTPException

from app.models import User
from app.security.sessions import AuthContext, full_session


class Role(str, Enum):
    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    DATA_ENTRY = "DATA_ENTRY"
    CONSENT_REVIEWER = "CONSENT_REVIEWER"
    READ_ONLY = "READ_ONLY"


def current_user(ctx: AuthContext = Depends(full_session)) -> User:
    return ctx.user


def require_role(*roles: Role) -> Callable[..., User]:
    allowed = {r.value for r in roles}

    def dependency(user: User = Depends(current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status_code=403, detail="forbidden")
        return user

    return dependency
