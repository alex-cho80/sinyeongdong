"""Spec 11: personal-data reads and downloads are audited."""
import pytest
from sqlalchemy import select

from app.models import AuditLog
from tests.security import world as W
from tests.security.test_pii_exposure import ADMIN_SET, ALL_CONTACTS, _login, world  # noqa: F401


def _actions(db_session):
    return [a.action for a in db_session.scalars(select(AuditLog).order_by(AuditLog.at))]


@pytest.mark.parametrize("role", sorted(ADMIN_SET))
def test_contact_views_are_audited(sclient, make_user, full_login, db_session, world, role):
    """Who, which owner/list, how many: and never the contact itself."""
    _login(sclient, make_user, full_login, role, "aud")
    before = _actions(db_session).count("owner.view_pii")
    assert sclient.get(f"/api/admin/people/owners/{world.owner_ids['A']}").status_code == 200
    assert sclient.get("/api/admin/people/owners").status_code == 200
    rows = [a for a in db_session.scalars(select(AuditLog)) if a.action == "owner.view_pii"]
    assert len(rows) - before == 2
    assert {a.target for a in rows[-2:]} == {f"owner:{world.owner_ids['A']}", "owners:list"}
    assert W.find_leaks(" ".join(str(a.detail) for a in rows), ALL_CONTACTS) == []


def test_roles_without_contact_access_do_not_create_pii_view_rows(
    sclient, make_user, full_login, db_session, world
):
    before = _actions(db_session).count("owner.view_pii")
    for role in ("DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"):
        _login(sclient, make_user, full_login, role, "naud")
        sclient.get(f"/api/admin/people/owners/{world.owner_ids['A']}")
    assert _actions(db_session).count("owner.view_pii") == before


def test_exports_are_audited_and_denied_exports_are_not_logged_as_success(
    sclient, make_user, full_login, db_session, world
):
    _login(sclient, make_user, full_login, "READ_ONLY", "xa")
    before = _actions(db_session).count("export")
    assert sclient.get("/api/admin/exports/voter_units").status_code == 403
    assert _actions(db_session).count("export") == before
    _login(sclient, make_user, full_login, "ADMIN", "xb")
    assert sclient.get("/api/admin/exports/voter_units").status_code == 200
    assert _actions(db_session).count("export") == before + 1
