"""C2: every data mutation recalculates (no stale OFFICIAL snapshot).

Behaviour: after approval + full verification the result is OFFICIAL; creating a
unit / building on a listed parcel (or linking a building to one) makes the latest
snapshot provisional and the public summary follows.

Coverage: every mutating /api/admin|/api/super route either calls
``hooks.after_data_change`` (directly or through a known service function) or is
allow-listed below WITH a reason. A new mutating route fails this test until it
is classified.
"""
import inspect

import pytest
from fastapi.routing import APIRoute

from app.services import consent_service as svc
from tests import factories as f

H = "X-CSRF-Token"
A = "/api/admin/assets"


@pytest.fixture(autouse=True)
def _reset_public():
    from app.api.public import reset_public_cache
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    yield
    reset_public_cache()
    public_limiter.clear()


@pytest.fixture
def official(db_session):
    """Five owners on five listed parcels, policy approved, all verified AGREE -> OFFICIAL."""
    db = db_session
    owners = [f.owner(db, f"소유자{i}") for i in range(5)]
    parcels = [f.parcel(db, f"{i + 1}" * 19, o) for i, o in enumerate(owners)]
    f.official_list(db, *parcels)
    f.approve_policy_land(db, land=(1, 2))  # (0012) these owners hold land: a land target too
    f.rebuild_and_recalc(db)
    f.agree_all_verified(db)
    snap = svc.recalculate(db)
    assert snap.result["provisional"] is False, snap.result["reasons"]
    return dict(owners=owners, parcels=parcels, snap=snap)


@pytest.fixture
def csrf(sclient, make_user, full_login):
    return full_login(make_user("dataentry@example.com", role="DATA_ENTRY"))


def _public(sclient):
    from app.api.public import reset_public_cache

    reset_public_cache()
    return sclient.get("/api/public/summary").json()


def test_creating_a_building_on_a_listed_parcel_makes_the_result_provisional(
        sclient, csrf, official, db_session):
    assert _public(sclient)["land"]["status"] == "OFFICIAL"
    r = sclient.post(f"{A}/buildings", headers={H: csrf}, json={
        "register_id": "R-NEW", "parcel_ids": [str(official["parcels"][0].id)]})
    assert r.status_code == 201, r.text
    snap = svc.latest_snapshot(db_session)
    assert snap.id != official["snap"].id
    assert snap.result["provisional"] is True
    assert snap.result["unverified_breakdown"]["buildings_without_ownership"] == 1
    assert _public(sclient)["land"]["status"] == "PROVISIONAL"


def test_creating_a_unit_makes_the_result_provisional(sclient, csrf, official, db_session):
    b = f.building(db_session, "R-1", official["parcels"][1])
    f.own(db_session, official["owners"][1], f.AssetType.BUILDING, b)
    assert svc.recalculate(db_session).result["provisional"] is False
    r = sclient.post(f"{A}/buildings/{b.id}/units", headers={H: csrf}, json={"ho": "101"})
    assert r.status_code == 201, r.text
    snap = svc.latest_snapshot(db_session)
    assert snap.result["provisional"] is True
    assert snap.result["unverified_breakdown"]["units_without_ownership"] == 1
    assert _public(sclient)["land"]["status"] == "PROVISIONAL"


def test_linking_a_building_to_a_listed_parcel_recalculates(sclient, csrf, official, db_session):
    off = f.parcel(db_session, "9" * 19)
    b = f.building(db_session, "R-OFF", off)  # out of scope: no gap
    assert svc.recalculate(db_session).result["provisional"] is False
    r = sclient.put(f"{A}/buildings/{b.id}", headers={H: csrf}, json={
        "parcel_ids": [str(off.id), str(official["parcels"][2].id)]})
    assert r.status_code == 200, r.text
    snap = svc.latest_snapshot(db_session)
    assert snap.result["unverified_breakdown"]["buildings_without_ownership"] == 1
    assert snap.result["provisional"] is True


def test_creating_a_parcel_writes_a_new_snapshot(sclient, csrf, official, db_session):
    r = sclient.post(f"{A}/parcels", headers={H: csrf}, json={"pnu": "9" * 19})
    assert r.status_code == 201, r.text
    snap = svc.latest_snapshot(db_session)
    assert snap.id != official["snap"].id  # recalculated in the same transaction
    # a manual parcel is NOT on the official list: outside scope, no gap (C1)
    assert snap.result["provisional"] is False


def test_hook_runs_before_commit_so_a_failure_commits_nothing(
        sclient, csrf, official, db_session, monkeypatch):
    """The hook runs inside the request transaction BEFORE commit: when it fails
    the mutation is never committed (the request session is then rolled back)."""
    from app.services import hooks

    commits = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(1))

    def boom(db):
        raise RuntimeError("recalc failed")

    monkeypatch.setattr(hooks, "after_data_change", boom)
    for url, body in ((f"{A}/buildings", {"register_id": "R-X"}),
                      (f"{A}/parcels", {"pnu": "7" * 19})):
        with pytest.raises(RuntimeError):
            sclient.post(url, headers={H: csrf}, json=body)
    assert commits == []


# ---- route coverage ----------------------------------------------------------------------
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

# Routes that cannot change any calculation input (reason required).
ALLOW: dict[tuple[str, str], str] = {
    ("POST", "/api/admin/districts"): "district name/notices only; the list is DistrictParcel",
    ("PUT", "/api/admin/districts/{district_id}"): "district name/notices only",
    ("POST", "/api/admin/connections"): "API connection settings, no data",
    ("PUT", "/api/admin/connections/{connection_id}"): "API connection settings, no data",
    ("PATCH", "/api/admin/connections/{connection_id}/enabled"): "connection flag, no data",
    ("POST", "/api/admin/connections/{connection_id}/test"): "connection test, no data",
    ("POST", "/api/admin/imports"): "creates a PREVIEW batch only; data is written on approve",
    ("POST", "/api/admin/imports/{batch_id}/discard"): "discards a PREVIEW batch, no data",
    ("POST", "/api/admin/imports/{batch_id}/roster-decisions"):
        "choices on a PREVIEW batch only (owner_roster); data is written on approve",
    ("POST", "/api/admin/gis/boundary"): "boundary geometry is display-only, never a calc input",
    ("POST", "/api/admin/gis/fetch-parcel-shapes/{district_id}"):
        "parcel polygons (Parcel.geom) are map display only, never a calc input",
    ("POST", "/api/admin/connections/fetch-co-owner-ref/{district_id}"):
        "공유지연명 counts/class are warnings/hints only, never a calc input",
    ("POST", "/api/admin/parcel-verification/districts/{district_id}/run"):
        "read-only cross-check; writes only its own parcel_verification_runs row (docs/22)",
    ("POST", "/api/admin/publish/preview"): "dry run of the public snapshot, no data",
    ("POST", "/api/admin/publish"): "copies the public summary to GitHub Pages, no data",
    ("POST", "/api/admin/publish/token"): "publishing credential, no data",
    ("DELETE", "/api/admin/publish/token"): "publishing credential, no data",
    ("POST", "/api/super/users"): "user accounts",
    ("PATCH", "/api/super/users/{user_id}"): "user accounts",
    ("POST", "/api/super/users/{user_id}/reset-mfa"): "user accounts",
    ("POST", "/api/super/users/{user_id}/reset-password"): "user accounts",
}

# Service functions that call the hook on behalf of a route (checked below too).
DELEGATES = {
    "set_owner_consent": "app.services.consent_service",  # consent edit: recalculate (units unchanged)
    "approve_batch": "app.services.import_service",
    "rollback_batch": "app.services.import_service",
    "run_sync": "app.integrations.runner",
    "sync_district": "app.services.sync_service",
    "apply_proposal": "app.services.parcel_corrections",  # docs/22 apply step
    "rollback_apply": "app.services.parcel_corrections",
}
HOOK_CALLS = ("after_data_change(",)


def _calls_hook(fn) -> bool:
    src = inspect.getsource(fn)
    return any(h in src for h in HOOK_CALLS)


def _walk(routes, prefix=""):
    """APIRoutes with their full path, recursing into included routers."""
    for r in routes:
        if hasattr(r, "original_router"):
            yield from _walk(r.original_router.routes, prefix + r.include_context.prefix)
        elif isinstance(r, APIRoute):
            yield prefix + r.path, r


def _mutating_routes():
    from app.main import app

    for path, r in _walk(app.routes):
        if not path.startswith(("/api/admin", "/api/super")):
            continue
        for m in sorted(r.methods & MUTATING):
            yield m, path, r.endpoint


def test_delegates_call_the_hook():
    import importlib

    for name, mod in DELEGATES.items():
        fn = getattr(importlib.import_module(mod), name)
        src = inspect.getsource(fn)
        if name == "set_owner_consent":
            assert "recalculate(db)" in src, name
        else:
            assert _calls_hook(fn), f"{mod}.{name} must call hooks.after_data_change"


def test_every_mutating_route_calls_the_hook_or_is_allow_listed():
    seen = set()
    missing = []
    for method, path, endpoint in _mutating_routes():
        seen.add((method, path))
        if (method, path) in ALLOW:
            assert ALLOW[(method, path)].strip(), "allow-list entries need a reason"
            continue
        src = inspect.getsource(endpoint)
        if any(h in src for h in HOOK_CALLS) or any(f"{d}(" in src for d in DELEGATES):
            continue
        missing.append(f"{method} {path}")
    assert not missing, f"routes neither calling after_data_change nor allow-listed: {missing}"
    stale = set(ALLOW) - seen
    assert not stale, f"allow-list entries for routes that no longer exist: {stale}"
