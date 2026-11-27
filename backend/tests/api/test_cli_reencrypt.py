"""Pre-merge fix 1: `python -m app.cli reencrypt-secrets` re-encrypts owner contacts and API
keys (both under CONNECTION_ENC_KEY) from an old key to a new one. Dry run by default; --apply
is all-or-nothing; values never printed or audited."""
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app import cli
from app.models import ApiConnection, AuditLog, Owner, ServiceKind
from tests.leaks import has_phone, has_token

OLD = Fernet.generate_key().decode()
NEW = Fernet.generate_key().decode()
OTHER = Fernet.generate_key().decode()


def _enc(key: str, plain: str) -> str:
    return Fernet(key.encode()).encrypt(plain.encode()).decode()


def _dec(key: str, token: str) -> str:
    return Fernet(key.encode()).decrypt(token.encode()).decode()


@pytest.fixture
def rows(db_session):
    a = Owner(kind="PRIVATE", display_name="갑", contact_encrypted=_enc(OLD, "010-1111-0001"))
    b = Owner(kind="PRIVATE", display_name="을", contact_encrypted=_enc(NEW, "010-1111-0002"))
    c = Owner(kind="PRIVATE", display_name="병")  # no contact
    k = ApiConnection(service_kind=ServiceKind.BUILDING_REGISTER, provider="datagokr",
                      service_name="s", endpoint="https://apis.data.go.kr/x",
                      key_encrypted=_enc(OLD, "APIKEY-0123456789"))
    db_session.add_all([a, b, c, k])
    db_session.flush()
    return a, b, c, k


def test_dry_run_changes_nothing_and_prints_counts_only(db_session, rows, capsys):
    a, _b, _c, k = rows
    before = (a.contact_encrypted, k.key_encrypted)
    assert cli.reencrypt_secrets(db_session, OLD, NEW, apply=False) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "owner contacts: 1 to convert, 1 already on the new key" in out
    assert "api keys: 1 to convert" in out
    assert not has_phone(out) and not has_token(out, "010-1111-0001") and "APIKEY" not in out and OLD not in out and NEW not in out
    db_session.expire_all()
    assert (db_session.get(Owner, a.id).contact_encrypted,
            db_session.get(ApiConnection, k.id).key_encrypted) == before
    assert db_session.scalar(select(AuditLog).where(AuditLog.action == "secrets.reencrypt")) is None


def test_apply_converts_everything_and_audits_counts(db_session, rows, capsys):
    a, b, _c, k = rows
    assert cli.reencrypt_secrets(db_session, OLD, NEW, apply=True) == 0
    db_session.expire_all()
    assert _dec(NEW, db_session.get(Owner, a.id).contact_encrypted) == "010-1111-0001"
    assert _dec(NEW, db_session.get(Owner, b.id).contact_encrypted) == "010-1111-0002"
    assert _dec(NEW, db_session.get(ApiConnection, k.id).key_encrypted) == "APIKEY-0123456789"
    (audit,) = db_session.scalars(select(AuditLog).where(AuditLog.action == "secrets.reencrypt")).all()
    assert audit.detail == {"via": "cli", "owners_converted": 1, "owners_already_new": 1,
                            "connections_converted": 1, "connections_already_new": 0,
                            "unreadable": 0}
    assert "010-1111" not in capsys.readouterr().out


def test_apply_refuses_all_when_a_value_is_unreadable_by_both_keys(db_session, rows, capsys):
    a, _b, _c, k = rows
    db_session.add(Owner(kind="PRIVATE", display_name="정", contact_encrypted=_enc(OTHER, "x")))
    db_session.flush()
    before = (a.contact_encrypted, k.key_encrypted)
    assert cli.reencrypt_secrets(db_session, OLD, NEW, apply=True) == 2
    assert "unreadable with both keys: 1" in capsys.readouterr().out
    db_session.expire_all()
    assert (db_session.get(Owner, a.id).contact_encrypted,
            db_session.get(ApiConnection, k.id).key_encrypted) == before
    # explicit opt-in leaves the unreadable value as it is and converts the rest
    assert cli.reencrypt_secrets(db_session, OLD, NEW, apply=True, allow_unreadable=True) == 0
    db_session.expire_all()
    assert _dec(NEW, db_session.get(Owner, a.id).contact_encrypted) == "010-1111-0001"


def test_invalid_or_equal_keys_are_refused(db_session, rows, capsys):
    assert cli.reencrypt_secrets(db_session, "not-a-key", NEW, apply=True) == 1
    assert cli.reencrypt_secrets(db_session, NEW, NEW, apply=True) == 1
    assert "not-a-key" not in capsys.readouterr().err


def test_reencrypt_is_a_cli_subcommand_reading_keys_from_env(monkeypatch):
    seen = {}

    def fake(fn):
        seen["fn"] = fn
        return 0

    monkeypatch.setattr(cli, "_with_session", fake)
    monkeypatch.setattr(cli, "reencrypt_secrets",
                        lambda db, old, new, apply, allow_unreadable=False:
                        seen.update(old=old, new=new, apply=apply) or 0)
    monkeypatch.setenv("REENCRYPT_OLD_KEY", OLD)
    monkeypatch.setenv("REENCRYPT_NEW_KEY", NEW)
    assert cli.main(["reencrypt-secrets"]) == 0
    seen["fn"](None)
    assert (seen["old"], seen["new"], seen["apply"]) == (OLD, NEW, False)
    # Fernet keys are urlsafe base64 and may start with "-": pass them as --old-key=<key>
    # (a bare "--old-key -abc" is read by argparse as a missing value)
    assert cli.main(["reencrypt-secrets", f"--old-key={OTHER}", f"--new-key={NEW}", "--apply"]) == 0
    seen["fn"](None)
    assert (seen["old"], seen["apply"]) == (OTHER, True)
    assert cli.main(["reencrypt-secrets", "--old-key=-starts-with-dash=", "--new-key=-x="]) == 0
    seen["fn"](None)
    assert (seen["old"], seen["new"]) == ("-starts-with-dash=", "-x=")
