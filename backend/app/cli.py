import argparse
import secrets
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.models import User
from app.security.crypto import encrypt_mfa_secret
from app.security.mfa import new_totp_secret, provisioning_uri
from app.security.passwords import hash_password


def create_superadmin(db: Session, email: str) -> int:
    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        print(f"error: user {email} already exists", file=sys.stderr)
        return 1
    password = secrets.token_urlsafe(18)
    secret = new_totp_secret()
    user = User(
        email=email,
        password_hash=hash_password(password),
        role="SUPER_ADMIN",
        mfa_secret_encrypted=encrypt_mfa_secret(secret),
        mfa_enrolled=False,  # becomes True once the first TOTP code is verified
        active=True,
        must_change_password=True,  # printed on a terminal: replace it at first login
    )
    db.add(user)
    db.flush()
    write_audit(db, None, "user.create", str(user.id), {"email": email, "role": "SUPER_ADMIN", "via": "cli"})
    db.commit()
    print("Super admin created. These values are shown ONCE; store them now.")
    print(f"Email: {email}")
    print(f"Initial password: {password}")
    print(f"TOTP provisioning URI: {provisioning_uri(secret, email)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-superadmin")
    p.add_argument("--email", required=True)
    args = parser.parse_args(argv)

    from app.db import get_engine
    from sqlalchemy.orm import sessionmaker

    with sessionmaker(bind=get_engine())() as db:
        return create_superadmin(db, args.email)


if __name__ == "__main__":
    raise SystemExit(main())
