"""`python -m app.cli fix-unit-labels`: repairs generated provisional-owner names that doubled the
동/호 suffix ('… 다동동 2층302호호 소유자(미확인)'); dry run by default, idempotent, never touches
other owners (a real name is left as typed)."""
from sqlalchemy import select

from app import cli
from app.models import AuditLog, Owner


def test_dry_run_then_apply_then_idempotent(db_session, capsys):
    bad = Owner(display_name="가빌라 다동동 2층302호호 소유자(미확인)", is_provisional=True)
    ok = Owner(display_name="가빌라 1동 302호 소유자(미확인)", is_provisional=True)
    confirmed = Owner(display_name="신영동동 302호호 소유자(미확인)")  # pattern match, not flagged
    real = Owner(display_name="김호호")  # a real typed name: never touched
    db_session.add_all([bad, ok, confirmed, real])
    db_session.flush()
    assert cli.fix_unit_labels(db_session, apply=False) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "names to fix: 2" in out
    assert "다동동" in bad.display_name  # nothing written
    assert cli.fix_unit_labels(db_session, apply=True) == 0
    db_session.expire_all()
    assert db_session.get(Owner, bad.id).display_name == "가빌라 다동 2층302호 소유자(미확인)"
    assert db_session.get(Owner, confirmed.id).display_name == "신영동 302호 소유자(미확인)"
    assert db_session.get(Owner, ok.id).display_name == "가빌라 1동 302호 소유자(미확인)"
    assert db_session.get(Owner, real.id).display_name == "김호호"
    (a,) = db_session.scalars(select(AuditLog).where(AuditLog.action == "owners.fix_unit_labels")).all()
    assert a.detail == {"via": "cli", "fixed": 2}  # counts only
    capsys.readouterr()
    assert cli.fix_unit_labels(db_session, apply=True) == 0
    assert "names to fix: 0" in capsys.readouterr().out
