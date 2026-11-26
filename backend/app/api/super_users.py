from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.models import User
from app.security.passwords import hash_password
from app.security.rbac import Role, require_role

router = APIRouter(prefix="/api/super", tags=["super"])


class CreateUser(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: Role
    password: str = Field(min_length=12, max_length=128)


@router.post("/users", status_code=201)
def create_user(
    body: CreateUser,
    actor: User = Depends(require_role(Role.SUPER_ADMIN)),
    db: Session = Depends(get_session),
) -> dict:
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="user already exists")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role=body.role.value,
        mfa_enrolled=False,
        active=True,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="user already exists") from None
    write_audit(db, actor.id, "user.create", str(user.id), {"email": email, "role": user.role})
    db.commit()
    return {"id": str(user.id), "email": user.email, "role": user.role}
