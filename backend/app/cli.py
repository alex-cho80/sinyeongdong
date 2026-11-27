"""Operator commands (run inside the backend container):

    python -m app.cli create-superadmin --email you@example.org
    python -m app.cli recalc
    REENCRYPT_OLD_KEY=... REENCRYPT_NEW_KEY=... python -m app.cli reencrypt-secrets [--apply]

``recalc`` rebuilds the voter units from owners/ownerships (scope: the official parcel
list) and stores a new calculation snapshot, in one transaction, audited. Run it once
after deploying a version that changes the engine (e.g. voter-id keys, scope, ownerless
owners); old units that are no longer produced are kept INACTIVE (never deleted) and
listed for re-review on the consent screen.
"""
import argparse
import os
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
        # (0012) two populations, never a combined denominator
        "building_denominator": (r.get("building_rate") or {}).get("denominator"),
        "land_denominator": (r.get("land_rate") or {}).get("denominator"),
        "provisional": r.get("provisional"),
        "reasons": r.get("reasons"),
    }
    write_audit(db, None, "calc.recalc", "calculation", detail)
    db.commit()
    print("Recalculated.")
    print(f"active voter units: {detail['active_units']} (new: {detail['new_units']}, "
          f"superseded: {detail['superseded']}, inactive total: {detail['inactive_total']})")
    print(f"building denominator: {detail['building_denominator']}  "
          f"land denominator: {detail['land_denominator']}  provisional: {detail['provisional']}")
    print(f"reasons: {', '.join(detail['reasons'] or []) or '-'}")
    return 0


def _fernet(key: str):
    from cryptography.fernet import Fernet

    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        return None


def reencrypt_secrets(
    db: Session, old_key: str, new_key: str, apply: bool, allow_unreadable: bool = False
) -> int:
    """Re-encrypt every value under CONNECTION_ENC_KEY (owner contacts AND API keys) from
    ``old_key`` to ``new_key``. Dry run unless ``apply``. Values that already decrypt with the
    new key are left alone; values that decrypt with NEITHER key make ``--apply`` refuse
    everything (exit 2) unless ``allow_unreadable`` (they are then left untouched). One
    transaction; only counts are printed/audited, never a value or a key. MFA secrets use
    APP_SECRET_KEY and are not touched."""
    from cryptography.fernet import InvalidToken

    from app.models import ApiConnection, Owner

    old_f, new_f = _fernet(old_key or ""), _fernet(new_key or "")
    if old_f is None or new_f is None:
        print("error: --old-key and --new-key must be valid Fernet keys", file=sys.stderr)
        return 1
    if old_key == new_key:
        print("error: old and new key are the same", file=sys.stderr)
        return 1

    def classify(token: str) -> tuple[str, str | None]:
        try:
            new_f.decrypt(token.encode())
            return "already", None
        except InvalidToken:
            pass
        try:
            return "convert", old_f.decrypt(token.encode()).decode()
        except InvalidToken:
            return "unreadable", None

    owners = db.scalars(select(Owner).where(Owner.contact_encrypted.is_not(None))).all()
    conns = db.scalars(select(ApiConnection).where(ApiConnection.key_encrypted.is_not(None))).all()
    plan = [(o, "contact_encrypted", *classify(o.contact_encrypted)) for o in owners] + [
        (c, "key_encrypted", *classify(c.key_encrypted)) for c in conns]

    def n(kind, state):
        return sum(1 for row, _a, s, _p in plan if s == state and isinstance(row, kind))

    unreadable = sum(1 for *_x, s, _p in plan if s == "unreadable")
    detail = {
        "via": "cli",
        "owners_converted": n(Owner, "convert"), "owners_already_new": n(Owner, "already"),
        "connections_converted": n(ApiConnection, "convert"),
        "connections_already_new": n(ApiConnection, "already"),
        "unreadable": unreadable,
    }
    print(("APPLY" if apply else "DRY RUN (nothing written; add --apply)") + ":")
    print(f"owner contacts: {detail['owners_converted']} to convert, "
          f"{detail['owners_already_new']} already on the new key")
    print(f"api keys: {detail['connections_converted']} to convert, "
          f"{detail['connections_already_new']} already on the new key")
    print(f"unreadable with both keys: {unreadable}")
    if not apply:
        return 0
    if unreadable and not allow_unreadable:
        print("refused: some values decrypt with neither key; nothing was changed. Clear or "
              "re-enter them, or re-run with --allow-unreadable to leave them as they are.")
        return 2
    for row, attr, state, plain in plan:
        if state == "convert":
            setattr(row, attr, new_f.encrypt(plain.encode()).decode())
    db.flush()
    write_audit(db, None, "secrets.reencrypt", "connection_enc_key", detail)
    db.commit()
    print("Re-encrypted.")
    return 0


PROVISIONAL_SUFFIX = " 소유자(미확인)"


def _collapse(name: str) -> str:
    """'다동동' -> '다동', '2층302호호' -> '2층302호' (per token, repeated until stable)."""
    out = []
    for tok in name.split(" "):
        while tok.endswith("동동") or tok.endswith("호호"):
            tok = tok[:-1]
        out.append(tok)
    return " ".join(out)


def fix_unit_labels(db: Session, apply: bool) -> int:
    """One-off, idempotent repair of generated provisional-owner names whose 동/호 suffix was
    doubled before the unit-label fix ('… 다동동 2층302호호 소유자(미확인)'). Only provisional owners
    or names that end with the generated " 소유자(미확인)"; a typed name is never touched. Dry run
    unless ``apply``. Counts only are printed and audited — never a name."""
    from app.models import Owner

    rows = db.scalars(select(Owner).where(
        (Owner.is_provisional.is_(True)) | (Owner.display_name.endswith(PROVISIONAL_SUFFIX)))).all()
    plan = []
    for o in rows:
        head = o.display_name[: -len(PROVISIONAL_SUFFIX)] if o.display_name.endswith(PROVISIONAL_SUFFIX) else o.display_name
        tail = o.display_name[len(head):]
        fixed = _collapse(head) + tail
        if fixed != o.display_name:
            plan.append((o, fixed))
    print(("APPLY" if apply else "DRY RUN (nothing written; add --apply)") + ":")
    print(f"names to fix: {len(plan)}")
    if not apply or not plan:
        return 0
    for o, fixed in plan:
        o.display_name = fixed
    db.flush()
    write_audit(db, None, "owners.fix_unit_labels", "owners", {"via": "cli", "fixed": len(plan)})
    db.commit()
    print("Fixed.")
    return 0


BACKUP_MAX_AGE_S = 3600


def recent_backup(backup_dir: str, now: float | None = None) -> str | None:
    """Newest regular file in ``backup_dir`` younger than BACKUP_MAX_AGE_S, else None."""
    import time
    from pathlib import Path

    now = time.time() if now is None else now
    d = Path(backup_dir)
    if not d.is_dir():
        return None
    files = [p for p in d.iterdir() if p.is_file() and now - p.stat().st_mtime < BACKUP_MAX_AGE_S]
    return str(max(files, key=lambda p: p.stat().st_mtime)) if files else None


def _print_verification(out: dict) -> None:
    s = out["summary"]
    print(f"status: {s['status']}  parcels: {s['targets']}  external calls: {s['external_calls']}")
    for name, src in s["sources"].items():
        if not src["available"] or src["disabled"]:
            print(f"  source {name}: {'disabled' if src['disabled'] else 'unavailable'} ({src['error']})")
    print("verdicts: " + ", ".join(f"{k}={v}" for k, v in s["verdicts"].items()))
    for c, counts in s["checks"].items():
        print(f"  {c:9s} " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if s["flags"]:
        print("flags: " + ", ".join(f"{k}={v}" for k, v in sorted(s["flags"].items())))
    imp = s["import"]
    print(f"import: {imp['district_parcels']} parcels, {imp['distinct_pnus']} distinct, "
          f"not from a batch {imp['not_from_batch']}, malformed {imp['malformed_pnus']}, "
          f"산 {imp['mountain_lots']}")
    for b in imp["batches"]:
        print(f"  batch {b['batch_id']} {b['status']}: rows {b['rows']}, applied {b['applied']}, "
              f"links {b['links_present']}/{b['links_recorded']}")
    order = ("FILE_ONLY", "API_ONLY", "SOURCE_CONFLICT", "CHECK_FAILED")
    for v in order:
        for r in (x for x in out["results"] if x["verdict"] == v):
            hints = "; ".join(f"{h['kind']}->{h['alt_lot']}" for h in r.get("hints") or [])
            print(f"  [{v}] {r['pnu']} {r['jibun']}: {', '.join(r['verdict_reasons'])}"
                  + (f"  hints: {hints}" if hints else "") + (f"  ({r['note']})" if r.get("note") else ""))
    for a in out["api_only"]:
        print(f"  [API_ONLY {a['kind']}] {a['pnu']} {a.get('jibun') or ''}: {a['reason']} "
              f"register {a['register_id']} (via {a.get('from_pnu')})")
    p = out["proposal"]
    print(f"proposal: remove {len(p['remove'])}, hold {len(p['hold'])}, "
          f"add buildings {len(p['add_buildings'])}, add lots (opt-in) {len(p['add_lots'])}")
    for x in p["remove"]:
        print(f"  remove {x['pnu']} {x['jibun']}")
    for x in p["hold"]:
        print(f"  HOLD   {x['pnu']} {x['jibun']}: {', '.join(x['reasons'])}")
    for x in p["add_buildings"]:
        print(f"  add building {x['register_id']} on {x['pnu']} {x.get('jibun') or ''}")
    for x in p["add_lots"]:
        print(f"  add lot? {x['pnu']} {x['jibun']} (register {', '.join(x['register_ids'])})")
    if out.get("run_id"):
        print(f"run: {out['run_id']}  proposal hash: {out['proposal_hash']}")
        print("apply (after a backup): python -m app.cli verify-parcels --apply <run> --hash <hash> "
              "[--add-lot PNU ...]")


def verify_parcels_cmd(db: Session, args) -> int:
    from app.integrations.runner import SyncInProgressError, sync_guard
    from app.models import District
    from app.services import parcel_corrections as pc
    from app.services import parcel_verification as pv
    from app.services.export_service import write_csv
    from app.services.sync_service import district_sync_lock_id

    try:
        with sync_guard(db, district_sync_lock_id()):
            if args.rollback:
                out = pc.rollback_apply(db, uuid_arg(args.rollback), None, via="cli")
                db.commit()
                print(f"rolled back: {out}")
                return 0
            if args.apply:
                if not args.i_have_a_backup:
                    bdir = os.environ.get("BACKUP_DIR", "./backups")
                    found = recent_backup(bdir)
                    if found is None:
                        print(f"refused: no backup younger than 1 hour in {bdir} "
                              "(run scripts/backup.sh first, or pass --i-have-a-backup)", file=sys.stderr)
                        return 2
                out = pc.apply_proposal(db, uuid_arg(args.apply), args.hash or "", None,
                                        add_lots=args.add_lot or [], via="cli")
                db.commit()
                print(f"applied: batch {out['batch_id']}" + (" (already applied)" if out["already_applied"] else ""))
                for k in ("removed", "added_lots", "added_buildings", "held", "skipped", "missing_in_register_now"):
                    if out.get(k):
                        print(f"  {k}: {out[k]}")
                return 0
            district_id = uuid_arg(args.district) if args.district else db.scalar(
                select(District.id).order_by(District.created_at))
            if district_id is None:
                print("error: no district", file=sys.stderr)
                return 1
            out = pv.verify_parcels(
                db, district_id, None, via="cli", store=not args.no_store,
                progress=lambda n, t: print(f"\r{n}/{t}", end="", file=sys.stderr, flush=True))
            print(file=sys.stderr)
            db.commit()
    except SyncInProgressError:
        print("error: a district sync is in progress", file=sys.stderr)
        return 3
    except pc.ProposalError as e:
        db.rollback()
        print(f"refused: {e.code} {e.extra or ''}", file=sys.stderr)
        return 2
    _print_verification(out)
    if args.csv:
        spool, n = write_csv(pv.CSV_HEADER, pv.csv_rows(out["results"], out["api_only"],
                                                        issues_only=not args.all))
        with open(args.csv, "wb") as f:
            f.write(spool.read())
        print(f"csv: {args.csv} ({n} rows)")
    return 0


def uuid_arg(v: str):
    import uuid

    return uuid.UUID(v)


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
    r = sub.add_parser("reencrypt-secrets",
                       help="re-encrypt owner contacts + API keys from an old CONNECTION_ENC_KEY "
                            "(dry run unless --apply)")
    # keys may come from the environment so they stay out of shell history / ps output
    r.add_argument("--old-key", default=os.environ.get("REENCRYPT_OLD_KEY"))
    r.add_argument("--new-key", default=os.environ.get("REENCRYPT_NEW_KEY"))
    r.add_argument("--apply", action="store_true")
    r.add_argument("--allow-unreadable", action="store_true")
    fl = sub.add_parser("fix-unit-labels",
                        help="repair provisional-owner names with a doubled 동/호 suffix (dry run unless --apply)")
    fl.add_argument("--apply", action="store_true")
    vp = sub.add_parser("verify-parcels",
                        help="cross-check the 편입 필지 with 토지대장/연속지적도/주소/건축물대장 (read-only; "
                             "stores the result + a correction proposal). --apply/--rollback change data")
    vp.add_argument("--district")
    vp.add_argument("--csv", help="write the issues (or --all rows) as CSV")
    vp.add_argument("--all", action="store_true")
    vp.add_argument("--no-store", action="store_true", help="do not store the run (no proposal id)")
    vp.add_argument("--apply", metavar="RUN_ID")
    vp.add_argument("--hash", help="the proposal hash printed by the run (required with --apply)")
    vp.add_argument("--add-lot", action="append", metavar="PNU",
                    help="also link this proposed outside lot (opt-in, repeatable)")
    vp.add_argument("--i-have-a-backup", action="store_true")
    vp.add_argument("--rollback", metavar="BATCH_ID")
    args = parser.parse_args(argv)
    if args.cmd == "verify-parcels":
        return _with_session(lambda db: verify_parcels_cmd(db, args))
    if args.cmd == "fix-unit-labels":
        return _with_session(lambda db: fix_unit_labels(db, apply=args.apply))
    if args.cmd == "recalc":
        return _with_session(recalc)
    if args.cmd == "reencrypt-secrets":
        return _with_session(lambda db: reencrypt_secrets(
            db, args.old_key or "", args.new_key or "", apply=args.apply,
            allow_unreadable=args.allow_unreadable))
    return _with_session(lambda db: create_superadmin(db, args.email))


if __name__ == "__main__":
    raise SystemExit(main())
