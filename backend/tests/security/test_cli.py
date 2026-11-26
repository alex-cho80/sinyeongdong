from sqlalchemy import select

from app import cli
from app.models import User


def test_create_superadmin_prints_once_and_refuses_duplicate(db_session, capsys):
    rc = cli.create_superadmin(db_session, "root@example.com")
    out = capsys.readouterr().out
    assert rc == 0
    assert "otpauth://totp/" in out and "Initial password:" in out
    pw = out.split("Initial password:")[1].split()[0]
    u = db_session.scalar(select(User).where(User.email == "root@example.com"))
    assert u.role == "SUPER_ADMIN" and u.mfa_enrolled is False
    assert pw not in u.password_hash and u.password_hash.startswith("$argon2id$")
    assert cli.create_superadmin(db_session, "root@example.com") == 1
