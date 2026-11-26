"""Operator commands (run inside the backend container):

    python -m app.cli create-superadmin --email you@example.org
    python -m app.cli recalc

``recalc`` rebuilds the voter units from owners/ownerships (scope: the official parcel
list) and stores a new calculation snapshot, in one transaction, audited. Run it once
after deploying a version that changes the engine (e.g. voter-id keys, scope, ownerless
owners); old units that are no longer produced are kept INACTIVE (never deleted) and
listed for re-review on the consent screen.
"""
import argparse
import secrets
import sys
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.models import User, VoterUnitRow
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
    print("The password must be changed right after the first login.")
    return 0


def recalc(db: Session) -> int:
    from app.services.hooks import after_data_change

    active_before = set(db.scalars(select(VoterUnitRow.voter_id).where(VoterUnitRow.active.is_(True))))
    after_data_change(db)  # rebuild voter units + new snapshot (advisory-locked)
    active_after = set(db.scalars(select(VoterUnitRow.voter_id).where(VoterUnitRow.active.is_(True))))
    from app.services.consent_service import latest_snapshot

    snap = latest_snapshot(db)
    r = snap.result if snap is not None else {}
    detail = {
        "via": "cli",
        "active_units": len(active_after),
        "new_units": len(active_after - active_before),
        "superseded": len(active_before - active_after),
        "inactive_total": int(db.scalar(select(func.count()).select_from(VoterUnitRow)
                                        .where(VoterUnitRow.active.is_(False))) or 0),
        "denominator": r.get("denominator"),
        "provisional": r.get("provisional"),
        "reasons": r.get("reasons"),
    }
    write_audit(db, None, "calc.recalc", "calculation", detail)
    db.commit()
    print("Recalculated.")
    print(f"active voter units: {detail['active_units']} (new: {detail['new_units']}, "
          f"superseded: {detail['superseded']}, inactive total: {detail['inactive_total']})")
    print(f"denominator: {detail['denominator']}  provisional: {detail['provisional']}")
    print(f"reasons: {', '.join(detail['reasons'] or []) or '-'}")
    return 0


def _with_session(fn: Callable[[Session], int]) -> int:
    from sqlalchemy.orm import sessionmaker

    from app.db import get_engine

    with sessionmaker(bind=get_engine())() as db:
        return fn(db)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-superadmin")
    p.add_argument("--email", required=True)
    sub.add_parser("recalc", help="rebuild voter units and recalculate (audited)")
    args = parser.parse_args(argv)
    if args.cmd == "recalc":
        return _with_session(recalc)
    return _with_session(lambda db: create_superadmin(db, args.email))


if __name__ == "__main__":
    raise SystemExit(main())
