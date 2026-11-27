"""Authoritative route/role policy table (spec section 11 RBAC).

Every (method, path-template) served by the FastAPI app MUST be declared here;
``test_route_policy.py`` fails if a route is unclassified (so new routes cannot
ship without a security decision) or if a declared route no longer exists.

The table was written ONCE by reading the ``require_role(...)`` dependencies in
``app/api/*``; the tests then catch drift in either direction.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from fastapi.routing import APIRoute

ALL_ROLES = ("SUPER_ADMIN", "ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY")
ALL5 = frozenset(ALL_ROLES)  # any fully verified staff role
ADMIN_SET = frozenset({"ADMIN", "SUPER_ADMIN"})
DATA_WRITE = frozenset({"ADMIN", "DATA_ENTRY", "SUPER_ADMIN"})
EDIT = frozenset({"ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "SUPER_ADMIN"})
SUPER_ONLY = frozenset({"SUPER_ADMIN"})

PUBLIC = "PUBLIC"  # no credentials needed
ANY_SESSION = "ANY_SESSION"  # password-only (pending MFA) OR full session; CSRF enforced
STAFF = "STAFF"  # full (MFA verified) session + role in `roles`


@dataclass(frozen=True)
class Policy:
    kind: str
    roles: frozenset = frozenset()
    csrf: bool = False  # CSRF header required (all authenticated unsafe methods)

    def allows(self, role: str) -> bool:
        return self.kind == STAFF and role in self.roles


def _s(roles, csrf=False):
    return Policy(STAFF, frozenset(roles), csrf)


POLICY: dict[tuple[str, str], Policy] = {
    # ---- public / auth flow -------------------------------------------------
    ("GET", "/api/health"): Policy(PUBLIC),
    ("GET", "/api/health/db"): Policy(PUBLIC),
    ("GET", "/api/public/summary"): Policy(PUBLIC),
    ("POST", "/api/auth/login"): Policy(PUBLIC),
    ("POST", "/api/auth/mfa/enroll"): Policy(ANY_SESSION, csrf=True),
    ("POST", "/api/auth/mfa/verify"): Policy(ANY_SESSION, csrf=True),
    ("POST", "/api/auth/logout"): Policy(ANY_SESSION, csrf=True),
    ("POST", "/api/auth/change-password"): _s(ALL5, True),
    ("GET", "/api/auth/me"): _s(ALL5),
    # ---- super admin only ----------------------------------------------------
    ("GET", "/api/super/users"): _s(SUPER_ONLY),
    ("POST", "/api/super/users"): _s(SUPER_ONLY, True),
    ("PATCH", "/api/super/users/{user_id}"): _s(SUPER_ONLY, True),
    ("POST", "/api/super/users/{user_id}/reset-mfa"): _s(SUPER_ONLY, True),
    ("POST", "/api/super/users/{user_id}/reset-password"): _s(SUPER_ONLY, True),
    ("GET", "/api/super/audit-logs"): _s(SUPER_ONLY),
    # ---- assets (parcels / buildings / units) --------------------------------
    ("GET", "/api/admin/assets/parcels"): _s(ALL5),
    ("POST", "/api/admin/assets/parcels"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/assets/parcels/{parcel_id}"): _s(ALL5),
    ("PUT", "/api/admin/assets/parcels/{parcel_id}"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/assets/buildings"): _s(ALL5),
    ("POST", "/api/admin/assets/buildings"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/assets/buildings/{building_id}"): _s(ALL5),
    ("PUT", "/api/admin/assets/buildings/{building_id}"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/assets/buildings/{building_id}/units"): _s(ALL5),
    ("POST", "/api/admin/assets/buildings/{building_id}/units"): _s(DATA_WRITE, True),
    ("PUT", "/api/admin/assets/buildings/{building_id}/units/{unit_id}"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/assets/units/{unit_id}"): _s(ALL5),
    ("GET", "/api/admin/assets/units"): _s(ALL5),
    # (G) provisional owners: the intent-entry roles per 호, ADMIN/SUPER for the explicit bulk form, data roles to replace
    ("POST", "/api/admin/assets/units/{unit_id}/provisional-owner"): _s(DATA_WRITE, True),
    ("POST", "/api/admin/assets/units/provisional-owners"): _s(ADMIN_SET, True),
    # (L) 단독·건물 / 토지만 있는 필지: read lists for all roles, the same write rules as the 호 flow
    ("GET", "/api/admin/assets/standalone-buildings"): _s(ALL5),
    ("GET", "/api/admin/assets/land-only-parcels"): _s(ALL5),
    ("POST", "/api/admin/assets/buildings/{building_id}/provisional-owner"): _s(DATA_WRITE, True),
    ("POST", "/api/admin/assets/parcels/{parcel_id}/provisional-owner"): _s(DATA_WRITE, True),
    ("POST", "/api/admin/assets/buildings/provisional-owners"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/assets/buildings/{building_id}/replace-provisional-owner"): _s(DATA_WRITE, True),
    ("POST", "/api/admin/assets/parcels/{parcel_id}/replace-provisional-owner"): _s(DATA_WRITE, True),
    ("POST", "/api/admin/assets/units/{unit_id}/replace-provisional-owner"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/housing/unconfirmed"): _s(ALL5),
    ("PUT", "/api/admin/buildings/{building_id}/housing-type"): _s(ADMIN_SET, True),
    # ---- people (owners hold personal data) ----------------------------------
    ("GET", "/api/admin/people/agencies"): _s(ALL5),  # 재산관리청 names (suggestions), no owner data
    ("GET", "/api/admin/people/owners"): _s(ALL5),
    ("POST", "/api/admin/people/owners"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/people/owners/{owner_id}"): _s(ALL5),
    ("PUT", "/api/admin/people/owners/{owner_id}"): _s(DATA_WRITE, True),
    ("POST", "/api/admin/people/ownerships"): _s(DATA_WRITE, True),
    ("PUT", "/api/admin/people/ownerships/{ownership_id}"): _s(DATA_WRITE, True),
    ("DELETE", "/api/admin/people/ownerships/{ownership_id}"): _s(DATA_WRITE, True),
    # ---- consents / policies --------------------------------------------------
    ("GET", "/api/admin/consents"): _s(ALL5),
    ("GET", "/api/admin/consents/superseded"): _s(ALL5),
    ("GET", "/api/admin/consents/{voter_id}/explain"): _s(ALL5),
    # (0012) consent is entered per OWNER; the per-voter-unit PUT no longer exists
    ("GET", "/api/admin/consents/owners/{owner_id}"): _s(ALL5),
    ("PUT", "/api/admin/consents/owners/{owner_id}"): _s(EDIT, True),
    ("GET", "/api/admin/policies"): _s(ALL5),
    ("PUT", "/api/admin/policies"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/policies/{version}/approve"): _s(SUPER_ONLY, True),
    # ---- dashboard / validation / history / exports ---------------------------
    ("GET", "/api/admin/dashboard"): _s(ALL5),
    ("GET", "/api/admin/validation/summary"): _s(ALL5),
    ("GET", "/api/admin/validation/{check}"): _s(ALL5),
    ("GET", "/api/admin/history/consents"): _s(ALL5),
    ("GET", "/api/admin/history/ownerships"): _s(ALL5),
    # names inside voter_units/consents reports are further restricted to ADMIN_SET
    # (asserted in test_pii_exposure.py)
    ("GET", "/api/admin/exports/{report}"): _s(ALL5),
    # ---- districts -------------------------------------------------------------
    ("GET", "/api/admin/districts"): _s(ALL5),
    ("POST", "/api/admin/districts"): _s(ADMIN_SET, True),
    ("PUT", "/api/admin/districts/{district_id}"): _s(ADMIN_SET, True),
# recording / withdrawing the 구청's confirmation of the 편입 필지 목록 (gates OFFICIAL)
("PUT", "/api/admin/districts/{district_id}/parcel-list/confirm"): _s(SUPER_ONLY, True),
("PUT", "/api/admin/districts/{district_id}/parcel-list/unconfirm"): _s(SUPER_ONLY, True),
    # ---- GIS -------------------------------------------------------------------
    ("GET", "/api/admin/gis/status"): _s(ALL5),
    ("GET", "/api/admin/gis/parcels.geojson"): _s(ALL5),
    ("GET", "/api/admin/gis/boundary.geojson"): _s(ALL5),
    ("GET", "/api/admin/gis/parcels/{pnu}"): _s(ALL5),
    ("POST", "/api/admin/gis/boundary"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/gis/parcels-geojson"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/gis/identify"): _s(ADMIN_SET, True),
("POST", "/api/admin/gis/fetch-parcel-shapes/{district_id}"): _s(ADMIN_SET, True),
("POST", "/api/admin/connections/fetch-co-owner-ref/{district_id}"): _s(ADMIN_SET, True),
    # ---- 편입 필지 교차 검증 (docs/22) -------------------------------------------------
    ("POST", "/api/admin/parcel-verification/districts/{district_id}/run"): _s(ADMIN_SET, True),
    ("GET", "/api/admin/parcel-verification/districts/{district_id}/latest"): _s(ADMIN_SET),
    ("GET", "/api/admin/parcel-verification/runs/{run_id}/csv"): _s(ADMIN_SET),
    ("POST", "/api/admin/parcel-verification/runs/{run_id}/apply"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/parcel-verification/batches/{batch_id}/rollback"): _s(ADMIN_SET, True),
    # ---- imports ---------------------------------------------------------------
    ("GET", "/api/admin/imports"): _s(ALL5),
    ("POST", "/api/admin/imports"): _s(DATA_WRITE, True),
    ("GET", "/api/admin/imports/{batch_id}"): _s(ALL5),
    ("GET", "/api/admin/imports/{batch_id}/errors.csv"): _s(ALL5),
    ("POST", "/api/admin/imports/{batch_id}/approve"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/imports/{batch_id}/discard"): _s(DATA_WRITE, True),
    ("POST", "/api/admin/imports/{batch_id}/rollback"): _s(ADMIN_SET, True),
    ("GET", "/api/admin/imports/{batch_id}/roster-rows"): _s(ALL5),
    ("POST", "/api/admin/imports/{batch_id}/roster-decisions"): _s(DATA_WRITE, True),
    # ---- GitHub Pages publishing of the public snapshot (docs/21) ---------------
    ("GET", "/api/admin/publish/status"): _s(ADMIN_SET),
    ("POST", "/api/admin/publish/preview"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/publish"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/publish/token"): _s(SUPER_ONLY, True),
    ("DELETE", "/api/admin/publish/token"): _s(SUPER_ONLY, True),
    # ---- connections (external API keys) --------------------------------------
    ("GET", "/api/admin/connections"): _s(ALL5),
    ("GET", "/api/admin/connections/templates"): _s(ALL5),
    ("GET", "/api/admin/connections/{connection_id}/logs"): _s(ALL5),
    ("POST", "/api/admin/connections"): _s(SUPER_ONLY, True),
    ("PUT", "/api/admin/connections/{connection_id}"): _s(SUPER_ONLY, True),
    ("PATCH", "/api/admin/connections/{connection_id}/enabled"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/connections/{connection_id}/test"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/connections/{connection_id}/sync"): _s(ADMIN_SET, True),
    ("POST", "/api/admin/connections/fill-building-names/{district_id}"): _s(ADMIN_SET, True),
("POST", "/api/admin/connections/sync-district/{district_id}"): _s(ADMIN_SET, True),
}

# Routes that exist but are not part of the OpenAPI schema. Each needs an explicit decision.
UNDOCUMENTED = {
    # public catch-all that answers 405 for every unsafe method (public API is read-only)
    ("DELETE", "/api/public/{rest:path}"): "PUBLIC_405",
    ("OPTIONS", "/api/public/{rest:path}"): "PUBLIC_405",
    ("PATCH", "/api/public/{rest:path}"): "PUBLIC_405",
    ("POST", "/api/public/{rest:path}"): "PUBLIC_405",
    ("PUT", "/api/public/{rest:path}"): "PUBLIC_405",
}
# FastAPI's built-in documentation routes (served only when docs are enabled, i.e. APP_ENV=dev).
DOC_ROUTES = {"/docs", "/docs/oauth2-redirect", "/openapi.json", "/redoc"}


def iter_routes(routes, prefix=""):
    """Yield (method, path, include_in_schema) for every route, recursing into
    included routers (FastAPI ``_IncludedRouter``) and mounts."""
    for r in routes:
        if hasattr(r, "original_router"):
            yield from iter_routes(
                r.original_router.routes, prefix + r.include_context.prefix
            )
        elif hasattr(r, "routes") and hasattr(r, "path") and not isinstance(r, APIRoute):
            yield from iter_routes(r.routes, prefix + r.path)
        else:
            path = prefix + getattr(r, "path", "")
            methods = set(getattr(r, "methods", None) or ())
            methods.discard("HEAD")
            for m in sorted(methods):
                yield m, path, getattr(r, "include_in_schema", True)


def app_routes(app) -> set[tuple[str, str, bool]]:
    return set(iter_routes(app.routes))


PATH_VALUES = {
    "user_id": lambda: str(uuid.uuid4()),
    "parcel_id": lambda: str(uuid.uuid4()),
    "building_id": lambda: str(uuid.uuid4()),
    "unit_id": lambda: str(uuid.uuid4()),
    "owner_id": lambda: str(uuid.uuid4()),
    "ownership_id": lambda: str(uuid.uuid4()),
    "district_id": lambda: str(uuid.uuid4()),
    "connection_id": lambda: str(uuid.uuid4()),
    "batch_id": lambda: str(uuid.uuid4()),
    "run_id": lambda: str(uuid.uuid4()),
    "voter_id": lambda: "no-such-voter",
    "version": lambda: "9999",
    "check": lambda: "no-such-check",
    "report": lambda: "parcels",
    "pnu": lambda: "1" * 19,
}


def fill(path: str) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: PATH_VALUES[m.group(1)](), path)


def staff_routes():
    return [(m, p) for (m, p), pol in POLICY.items() if pol.kind == STAFF]


def csrf_routes():
    return [(m, p) for (m, p), pol in POLICY.items() if pol.csrf]
