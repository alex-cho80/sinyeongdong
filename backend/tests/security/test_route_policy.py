"""Route/role policy matrix: proves 'no authorization bypass' for EVERY route.

Spec section 14 security tests: unauthorised personal-data access, unauthorised
download, API authentication bypass. The policy lives in ``route_policy.py``.
"""
import subprocess
import sys
from pathlib import Path

import pytest

from app.main import app, docs_kwargs
from tests.security.conftest import PASSWORD
from tests.security.route_policy import (
    ALL_ROLES,
    ANY_SESSION,
    DOC_ROUTES,
    POLICY,
    PUBLIC,
    STAFF,
    UNDOCUMENTED,
    app_routes,
    csrf_routes,
    fill,
)

H = "X-CSRF-Token"
LOGOUT = ("POST", "/api/auth/logout")


def _call(client, method, path, headers=None):
    url = fill(path)
    kw = {"headers": headers or {}}
    if method in ("POST", "PUT", "PATCH"):
        kw["json"] = {}
    return client.request(method, url, **kw)


def _ordered(routes):
    """logout last: it destroys the session being tested."""
    return sorted(routes, key=lambda r: r == LOGOUT)


# --------------------------------------------------------------------------- coverage
def test_every_route_is_classified():
    """Fails when a route ships without an entry in the policy table (and vice versa)."""
    found = app_routes(app)
    documented = {(m, p) for m, p, inc in found if inc}
    undocumented = {(m, p) for m, p, inc in found if not inc}

    schema = {
        (m.upper(), p)
        for p, ops in app.openapi()["paths"].items()
        for m in ops
        if m.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}
    }
    assert documented == schema, "route walk and OpenAPI disagree"

    missing = sorted(documented - set(POLICY))
    assert not missing, f"routes without a security policy: {missing}"
    stale = sorted(set(POLICY) - documented)
    assert not stale, f"policy entries for routes that no longer exist: {stale}"

    unknown_hidden = sorted(
        (m, p) for m, p in undocumented if (m, p) not in UNDOCUMENTED and p not in DOC_ROUTES
    )
    assert not unknown_hidden, f"hidden (include_in_schema=False) routes unclassified: {unknown_hidden}"


def test_policy_roles_are_real_roles():
    for key, pol in POLICY.items():
        assert pol.roles <= set(ALL_ROLES), key
        if pol.kind == STAFF:
            assert pol.roles, key


def test_unsafe_authenticated_routes_all_require_csrf_in_policy():
    for (m, p), pol in POLICY.items():
        if pol.kind in (STAFF, ANY_SESSION) and m not in ("GET", "HEAD", "OPTIONS"):
            assert pol.csrf, (m, p)


def test_docs_disabled_outside_dev():
    assert docs_kwargs("prod")["openapi_url"] is None
    assert docs_kwargs("production")["docs_url"] is None
    assert docs_kwargs("dev") == {} and docs_kwargs("test") == {}
    # end-to-end: an app imported with APP_ENV=prod really exposes none of the doc routes
    code = (
        "import os;os.environ['APP_ENV']='prod';os.environ['APP_SECRET_KEY']='x';"
        "os.environ['CONNECTION_ENC_KEY']='x';"
        "from app.main import app;from tests.security.route_policy import app_routes;"
        "print(sorted(p for _,p,_i in app_routes(app) if p in "
        "('/docs','/redoc','/openapi.json','/docs/oauth2-redirect')))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(Path(__file__).resolve().parents[2]))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


# --------------------------------------------------------------------------- anonymous
def test_anonymous_gets_401_on_every_protected_route(sclient):
    bad = []
    for (m, p), pol in POLICY.items():
        if pol.kind == PUBLIC:
            continue
        r = _call(sclient, m, p)
        if r.status_code != 401:
            bad.append((m, p, r.status_code))
    assert not bad, bad


def test_anonymous_with_garbage_cookie_or_csrf_is_401(sclient):
    sclient.cookies.set("sid", "not-a-real-token", domain="testserver", path="/")
    bad = [
        (m, p, _call(sclient, m, p, {H: "x"}).status_code)
        for (m, p), pol in POLICY.items()
        if pol.kind != PUBLIC
    ]
    assert all(s == 401 for _, _, s in bad), [b for b in bad if b[2] != 401]


def test_public_routes_reachable_anonymously(sclient):
    for (m, p), pol in POLICY.items():
        if pol.kind == PUBLIC:
            assert _call(sclient, m, p).status_code not in (401, 403), (m, p)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_public_api_is_read_only(sclient, method):
    for path in ("/api/public/summary", "/api/public/anything", "/api/public/a/b/c"):
        r = sclient.request(method, path)
        assert r.status_code == 405, (method, path)
        assert r.headers["allow"] == "GET"


# --------------------------------------------------------------------------- pending MFA
def test_pending_mfa_session_is_401_everywhere_except_mfa_flow(sclient, make_user):
    u = make_user("pending@example.com", role="SUPER_ADMIN")
    r = sclient.post("/api/auth/login", json={"email": u.email, "password": PASSWORD})
    assert r.status_code == 200 and r.json()["mfa_required"] is True
    csrf = r.json()["csrf_token"]
    bad = []
    for m, p in _ordered(POLICY):
        pol = POLICY[(m, p)]
        if pol.kind == PUBLIC:
            continue
        r = _call(sclient, m, p, {H: csrf})
        if pol.kind == STAFF and r.status_code != 401:
            bad.append((m, p, r.status_code, "pending session must be 401 on staff route"))
        if pol.kind == ANY_SESSION and r.status_code in (401, 403):
            bad.append((m, p, r.status_code, "pending session must reach the MFA flow"))
    assert not bad, bad


# --------------------------------------------------------------------------- per role
@pytest.mark.parametrize("role", ALL_ROLES)
def test_role_matrix(sclient, make_user, full_login, role):
    """Outside the declared set -> 403; inside -> anything but 401/403."""
    u = make_user(f"{role.lower()}@example.com", role=role)
    csrf = full_login(u)
    wrong = []
    for m, p in _ordered(POLICY):
        pol = POLICY[(m, p)]
        if pol.kind == PUBLIC:
            continue
        r = _call(sclient, m, p, {H: csrf})
        if pol.kind == ANY_SESSION or pol.allows(role):
            if r.status_code in (401, 403):
                wrong.append((m, p, r.status_code, "allowed role was denied"))
            elif r.status_code >= 500:  # SEC2: an allowed role must never hit a server error
                wrong.append((m, p, r.status_code, "allowed role got a server error"))
        elif r.status_code != 403:
            wrong.append((m, p, r.status_code, "disallowed role was not 403"))
    assert not wrong, wrong


@pytest.mark.parametrize("role", ALL_ROLES)
def test_denial_happens_before_validation(sclient, make_user, full_login, role):
    """A forbidden role gets 403 even with an empty (invalid) body: authorisation precedes parsing."""
    csrf = full_login(make_user(f"{role.lower()}@example.com", role=role))
    for m, p in POLICY:
        pol = POLICY[(m, p)]
        if pol.kind == STAFF and m != "GET" and not pol.allows(role):
            r = _call(sclient, m, p, {H: csrf})
            assert r.status_code == 403, (m, p, r.status_code)


def test_valid_body_does_not_bypass_role_gate(sclient, make_user, full_login):
    csrf = full_login(make_user("ro@example.com", role="READ_ONLY"))
    attempts = [
        ("POST", "/api/super/users",
         {"email": "z@example.com", "role": "SUPER_ADMIN", "password": "a-long-password-1"}),
        ("POST", "/api/admin/people/owners", {"display_name": "Kim", "kind": "PRIVATE"}),
        ("POST", "/api/admin/districts", {"name": "d", "code": "d1"}),
    ]
    for m, p, body in attempts:
        assert sclient.request(m, p, json=body, headers={H: csrf}).status_code == 403, p


def test_unknown_and_inactive_users_cannot_hold_sessions(sclient, make_user, full_login, db_session):
    u = make_user("gone@example.com", role="ADMIN")
    full_login(u)
    assert sclient.get("/api/admin/dashboard").status_code == 200
    u.active = False
    db_session.flush()
    for (m, p), pol in POLICY.items():
        if pol.kind == STAFF and m == "GET" and "{" not in p:
            assert sclient.get(p).status_code == 401, p


# --------------------------------------------------------------------------- CSRF
def test_csrf_missing_is_403_on_every_authenticated_unsafe_route(sclient, make_user, full_login):
    """SUPER_ADMIN passes every role gate, so a 403 here can only be the CSRF check."""
    full_login(make_user("csrf-super@example.com", role="SUPER_ADMIN"))
    bad = []
    for m, p in _ordered(csrf_routes()):
        r = _call(sclient, m, p)  # no X-CSRF-Token
        if r.status_code != 403 or "csrf" not in r.text.lower():
            bad.append((m, p, r.status_code, r.text[:80]))
    assert not bad, bad


def test_csrf_wrong_token_is_403_on_every_authenticated_unsafe_route(
    sclient, make_user, full_login
):
    full_login(make_user("csrf-super2@example.com", role="SUPER_ADMIN"))
    bad = []
    for m, p in _ordered(csrf_routes()):
        for tok in ("deadbeef", "0" * 64):
            r = _call(sclient, m, p, {H: tok})
            if r.status_code != 403 or "csrf" not in r.text.lower():
                bad.append((m, p, tok[:4], r.status_code))
    assert not bad, bad


def test_csrf_token_from_another_session_is_rejected(sclient, make_user, full_login):
    """A token minted for session A must not validate on session B (token bound to session)."""
    a = make_user("a-csrf@example.com", role="ADMIN")
    csrf_a = full_login(a)
    sclient.cookies.clear()
    full_login(make_user("b-csrf@example.com", role="ADMIN"))
    r = sclient.post("/api/admin/districts", json={}, headers={H: csrf_a})
    assert r.status_code == 403 and "csrf" in r.text.lower()


def test_safe_methods_do_not_need_csrf(sclient, make_user, full_login):
    full_login(make_user("safe@example.com", role="READ_ONLY"))
    assert sclient.get("/api/admin/dashboard").status_code == 200
