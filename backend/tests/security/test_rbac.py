import pytest

from app.security.rbac import Role

H = "X-CSRF-Token"


def test_role_values():
    assert {r.value for r in Role} == {
        "SUPER_ADMIN",
        "ADMIN",
        "DATA_ENTRY",
        "CONSENT_REVIEWER",
        "READ_ONLY",
    }


@pytest.mark.parametrize("role", [r.value for r in Role])
def test_all_roles_reach_admin_probe(sclient, make_user, full_login, role):
    u = make_user(f"{role.lower()}@example.com", role=role)
    full_login(u)
    assert sclient.get("/api/admin/assets/parcels").status_code == 200


@pytest.mark.parametrize("role", [r.value for r in Role if r.value != "SUPER_ADMIN"])
def test_only_super_admin_creates_users(sclient, make_user, full_login, role):
    u = make_user(f"{role.lower()}2@example.com", role=role)
    csrf = full_login(u)
    r = sclient.post(
        "/api/super/users",
        json={"email": "z@example.com", "role": "ADMIN", "password": "a-long-password-1"},
        headers={H: csrf},
    )
    assert r.status_code == 403


def test_unknown_role_string_is_forbidden(sclient, make_user, full_login):
    u = make_user("weird@example.com", role="ROOT")
    full_login(u)
    assert sclient.get("/api/admin/assets/parcels").status_code == 403


def test_duplicate_user_conflict(sclient, make_user, full_login):
    u = make_user("sa@example.com", role="SUPER_ADMIN")
    csrf = full_login(u)
    body = {"email": "dup@example.com", "role": "ADMIN", "password": "a-long-password-1"}
    assert sclient.post("/api/super/users", json=body, headers={H: csrf}).status_code == 201
    assert sclient.post("/api/super/users", json=body, headers={H: csrf}).status_code == 409
