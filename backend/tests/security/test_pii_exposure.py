"""Personal-data exposure (spec 14: unauthorised PII access, masking, no RRN, PII-free logs).

Everything is synthetic. The scan walks every endpoint that can touch owners and
checks the raw response text for the seeded contact strings (and digit-only /
re-formatted variants) for every role.
"""
import logging
import re
from pathlib import Path

import pyotp
import pytest
from sqlalchemy import select, text

from app.main import app
from app.models import AuditLog
from app.services import export_service
from app.services.data_checks import CHECKS
from tests.security import world as W
from tests.security.repo import require_repo
from tests.security.route_policy import ALL_ROLES
from tests.leaks import has_token

H = "X-CSRF-Token"
ADMIN_SET = {"ADMIN", "SUPER_ADMIN"}
BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(db_session, sclient, make_user, full_login):
    return W.seed_world(db_session, sclient, make_user, full_login)


def endpoints(w):
    """(label, path, params) for every GET that can touch owners/personal data."""
    A = "/api/admin"
    e = [
        ("owners.list", f"{A}/people/owners", {"page_size": 200}),
        ("owners.search", f"{A}/people/owners", {"q": "보안"}),
        ("owners.detail.A", f"{A}/people/owners/{w.owner_ids['A']}", {}),
        ("owners.detail.B", f"{A}/people/owners/{w.owner_ids['B']}", {}),
        ("consents.list", f"{A}/consents", {"page_size": 200}),
        ("consents.superseded", f"{A}/consents/superseded", {}),
        ("consents.explain", f"{A}/consents/{w.voter_ids[0]}/explain", {}),
        ("policies", f"{A}/policies", {}),
        ("history.consents", f"{A}/history/consents", {"page_size": 200}),
        ("history.ownerships", f"{A}/history/ownerships", {"page_size": 200}),
        ("validation.summary", f"{A}/validation/summary", {}),
        ("dashboard", f"{A}/dashboard", {}),
        ("districts", f"{A}/districts", {}),
        ("assets.parcels", f"{A}/assets/parcels", {}),
        ("assets.parcel", f"{A}/assets/parcels/{w.parcel_ids[0]}", {}),
        ("assets.buildings", f"{A}/assets/buildings", {}),
        ("assets.building", f"{A}/assets/buildings/{w.building_id}", {}),
        ("assets.units", f"{A}/assets/buildings/{w.building_id}/units", {}),
        ("assets.units.all", f"{A}/assets/units", {}),
        ("assets.units.standalone", f"{A}/assets/standalone-buildings", {}),
        ("assets.units.land_only", f"{A}/assets/land-only-parcels", {"all_land": "true"}),
        ("assets.unit", f"{A}/assets/units/{w.unit_id}", {}),
        ("housing", f"{A}/housing/unconfirmed", {}),
        ("gis.status", f"{A}/gis/status", {}),
        ("gis.parcels", f"{A}/gis/parcels.geojson", {}),
        ("gis.parcel.detail", f"{A}/gis/parcels/{w.pnus[0]}", {}),
        ("gis.parcel.detail2", f"{A}/gis/parcels/{w.pnus[1]}", {}),
        ("imports.list", f"{A}/imports", {}),
        ("imports.ok", f"{A}/imports/{w.batch_ids['ok']}", {}),
        ("imports.bad", f"{A}/imports/{w.batch_ids['bad']}", {}),
        ("imports.ok.errors", f"{A}/imports/{w.batch_ids['ok']}/errors.csv", {}),
        ("imports.bad.errors", f"{A}/imports/{w.batch_ids['bad']}/errors.csv", {}),
        ("connections", f"{A}/connections", {}),
        ("connections.templates", f"{A}/connections/templates", {}),
        ("auth.me", "/api/auth/me", {}),
        ("public.summary", "/api/public/summary", {}),
    ]
    e += [(f"validation.{k}", f"{A}/validation/{k}", {"page_size": 200}) for k in CHECKS]
    for rep in export_service.REPORTS:
        for fmt in ("csv", "xlsx"):
            e.append((f"export.{rep}.{fmt}", f"{A}/exports/{rep}", {"format": fmt}))
    return e


SUPER_EP = [
    ("super.users", "/api/super/users", {}),
    ("super.audit", "/api/super/audit-logs", {"page_size": 200}),
]
# Endpoints documented to carry owner CONTACT, and only for ADMIN/SUPER_ADMIN.
CONTACT_OK = {"owners.list", "owners.detail.A", "owners.detail.B", "owners.search"}
OTHER_CONTACT = "010-1200-3400"  # created through the API in seed_world
ALL_CONTACTS = W.CONTACTS + [OTHER_CONTACT]

# Responses documented to show owner DISPLAY NAMES to every read role (owner register,
# consent/owner tables, map panel, validation drill-downs, history, and the 세대 list —
# GET .../buildings/{id}/units shows each 호's owner names for per-세대 consent entry).
NAME_LABEL_PREFIXES = ("owners.", "consents.", "history.", "gis.parcel.detail", "validation.",
                       "assets.units")
NAME_EXPORTS = ("export.voter_units.", "export.consents.")  # ADMIN/SUPER_ADMIN only
ALL_NAMES = W.NAMES + ["최등록테스트"]


def _name_allowed(label: str) -> bool:
    return label.startswith(NAME_LABEL_PREFIXES) or label.startswith(NAME_EXPORTS)


def _login(sclient, make_user, full_login, role, tag="p"):
    sclient.cookies.clear()
    return full_login(make_user(f"{role.lower()}-{tag}@example.com", role=role))


# ----------------------------------------------------------------------- (a) contact
@pytest.mark.parametrize("role", ALL_ROLES)
def test_contact_absent_from_every_endpoint_except_owner_register_for_admins(
    sclient, make_user, full_login, world, role
):
    _login(sclient, make_user, full_login, role)
    bad, checked = [], 0
    for label, path, params in endpoints(world) + SUPER_EP:
        r = sclient.get(path, params=params)
        leaks = W.find_leaks(W.body_text(r), ALL_CONTACTS)
        checked += 1
        if leaks and not (label in CONTACT_OK and role in ADMIN_SET):
            bad.append((label, r.status_code, leaks))
    assert checked > 60
    assert not bad, bad


def test_positive_control_admin_sees_contact_others_do_not(sclient, make_user, full_login, world):
    """Guards against a vacuous scan: the scan must be able to find the contact."""
    for role in ALL_ROLES:
        _login(sclient, make_user, full_login, role, "pc")
        r = sclient.get(f"/api/admin/people/owners/{world.owner_ids['A']}")
        assert r.status_code == 200
        assert (W.CONTACT_A in r.text) == (role in ADMIN_SET), role
        assert ("contact" in r.json()) == (role in ADMIN_SET), role


def test_contact_cannot_be_searched_or_sorted_out_of_the_register(
    sclient, make_user, full_login, world
):
    _login(sclient, make_user, full_login, "READ_ONLY", "srch")
    for q in (W.CONTACT_A, "01073512486", "7351", "2486"):
        r = sclient.get("/api/admin/people/owners", params={"q": q})
        assert r.status_code == 200 and r.json()["total"] == 0, q
    assert sclient.get("/api/admin/people/owners", params={"sort": "contact"}).status_code == 422
    assert sclient.get(
        "/api/admin/people/owners", params={"sort": "contact_encrypted"}
    ).status_code == 422


def test_non_admin_writers_cannot_set_or_read_contact(sclient, make_user, full_login, world):
    csrf = _login(sclient, make_user, full_login, "DATA_ENTRY", "w")
    r = sclient.post("/api/admin/people/owners", headers={H: csrf},
                     json={"kind": "PRIVATE", "display_name": "무연락처", "contact": "010-0000-0001"})
    assert r.status_code == 403
    r = sclient.post("/api/admin/people/owners", headers={H: csrf},
                     json={"kind": "PRIVATE", "display_name": "무연락처"})
    assert r.status_code == 201 and "contact" not in r.json()
    a = world.owner_ids["A"]
    r = sclient.put(f"/api/admin/people/owners/{a}", headers={H: csrf},
                    json={"contact": "010-0000-0002"})
    assert r.status_code == 403
    r = sclient.put(f"/api/admin/people/owners/{a}", headers={H: csrf},
                    json={"whereabouts_note": "메모"})
    assert r.status_code == 200 and W.find_leaks(r.text, ALL_CONTACTS) == []
    # the stored contact was not touched by the forbidden attempts
    _login(sclient, make_user, full_login, "ADMIN", "w2")
    assert sclient.get(f"/api/admin/people/owners/{a}").json()["contact"] == W.CONTACT_A


def _all_rows(db_session):
    tables = db_session.execute(text(
        "select table_name from information_schema.tables where table_schema='public' "
        "and table_type='BASE TABLE'")).scalars().all()
    for t in tables:
        for (row,) in db_session.execute(text(f'select row_to_json(x)::text from "{t}" x')):
            yield t, row


def test_contact_stored_encrypted_and_in_no_other_column(db_session, world):
    """Whole-database scan: the plaintext contacts exist in no table (imports/history/audit/...)."""
    stored = [v for v in db_session.execute(
        text("select contact_encrypted from owners")).scalars() if v]
    assert len(stored) >= 4 and all(v.startswith("gAAAA") for v in stored)
    bad = sorted({t for t, row in _all_rows(db_session) if W.find_leaks(row, ALL_CONTACTS)})
    assert not bad, bad


def test_import_preview_and_errors_never_echo_contact(sclient, make_user, full_login, world):
    for role in ("ADMIN", "DATA_ENTRY"):
        csrf = _login(sclient, make_user, full_login, role, "imp")
        csv = (f"owner_key,kind,display_name,contact\nK-{role},PRIVATE,임포트{role}테스트,"
               "010-3333-4444\n").encode()
        r = sclient.post("/api/admin/imports", files={"file": ("o.csv", csv, "text/csv")},
                         data={"kind": "owners"}, headers={H: csrf})
        assert r.status_code == 201, r.text
        bid = r.json()["id"]
        assert W.find_leaks(r.text, ["010-3333-4444"]) == []
        for path in (f"/api/admin/imports/{bid}", f"/api/admin/imports/{bid}/errors.csv"):
            assert W.find_leaks(sclient.get(path).text, ["010-3333-4444"]) == [], (role, path)
        if role == "DATA_ENTRY":  # the contact column is refused for non-admin roles
            assert r.json()["summary"]["valid"] == 0


# ----------------------------------------------------------------- (b) public surface
FORBIDDEN_TOKENS = {"owner", "name", "phone", "contact", "document", "voter_id", "unit", "ho",
                    "dong", "email", "address", "voter"}
# aggregate counts only: (I) the number of imported 전유 호 and of the buildings they cover
ALLOWED_PUBLIC_FIELDS = {"voter_units", "households", "dwellings", "exclusive_units", "exclusive_units_buildings"}


def _tokens(field: str) -> set[str]:
    parts = [t for t in re.split(r"[^a-z]+", field.lower()) if t]
    return set(parts) | {p[:-1] for p in parts if p.endswith("s")}


def _schema_fields(schema, defs, seen=None):
    seen = seen if seen is not None else set()
    names = set()
    if isinstance(schema, dict):
        if "$ref" in schema:
            ref = schema["$ref"].split("/")[-1]
            if ref not in seen:
                seen.add(ref)
                names |= _schema_fields(defs[ref], defs, seen)
        names |= set(schema.get("properties", {}))
        for v in schema.values():
            if isinstance(v, (dict, list)):
                names |= _schema_fields(v, defs, seen)
    elif isinstance(schema, list):
        for v in schema:
            names |= _schema_fields(v, defs, seen)
    return names


def _json_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _json_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _json_keys(v)


def test_public_openapi_schemas_have_no_personal_field_names():
    spec = app.openapi()
    defs = spec.get("components", {}).get("schemas", {})
    pub = {p: ops for p, ops in spec["paths"].items() if p.startswith("/api/public")}
    assert "/api/public/summary" in pub
    bad = []
    for path, ops in pub.items():
        for method, op in ops.items():
            for resp in op.get("responses", {}).values():
                for n in _schema_fields(resp.get("content", {}), defs) - ALLOWED_PUBLIC_FIELDS:
                    if _tokens(n) & FORBIDDEN_TOKENS:
                        bad.append((method, path, n))
    assert not bad, bad


def test_live_public_response_is_personal_data_free(sclient, world):
    from app.api.public import reset_public_cache

    reset_public_cache()
    r = sclient.get("/api/public/summary")
    assert r.status_code == 200
    keys = set(_json_keys(r.json())) - ALLOWED_PUBLIC_FIELDS
    assert not [k for k in keys if _tokens(k) & FORBIDDEN_TOKENS], keys
    t = W.body_text(r)
    assert not [n for n in ALL_NAMES if n in t]
    assert W.find_leaks(t, ALL_CONTACTS) == []
    for needle in ("서울 종로구 보안로", "SEC-B1", world.voter_ids[0], str(world.owner_ids["A"])):
        assert needle not in t


def test_every_non_public_get_is_401_anonymously(sclient):
    public_get = {"/api/health", "/api/health/db", "/api/public/summary"}
    checked = 0
    for path, ops in app.openapi()["paths"].items():
        if "get" not in ops or path in public_get:
            continue
        r = sclient.get(re.sub(r"\{[^}]+\}", "1", path))
        assert r.status_code == 401, (path, r.status_code)
        checked += 1
    assert checked > 30


# ----------------------------------------------------------------- (c) names
@pytest.mark.parametrize("role", ALL_ROLES)
def test_owner_names_only_in_documented_responses(sclient, make_user, full_login, world, role):
    _login(sclient, make_user, full_login, role, "nm")
    bad = []
    for label, path, params in endpoints(world) + SUPER_EP:
        t = W.body_text(sclient.get(path, params=params))
        found = [n for n in ALL_NAMES if n in t]
        if found and not _name_allowed(label):
            bad.append((label, found))
    assert not bad, bad


def test_name_reports_are_admin_only(sclient, make_user, full_login, world):
    for role in ALL_ROLES:
        _login(sclient, make_user, full_login, role, "ex")
        for rep in export_service.NAME_REPORTS:
            r = sclient.get(f"/api/admin/exports/{rep}")
            assert r.status_code == (200 if role in ADMIN_SET else 403), (role, rep)
            assert (role in ADMIN_SET) or not [n for n in ALL_NAMES if n in r.text]
        for rep in set(export_service.REPORTS) - set(export_service.NAME_REPORTS):
            r = sclient.get(f"/api/admin/exports/{rep}")
            assert r.status_code == 200
            assert not [n for n in ALL_NAMES if n in W.body_text(r)], (role, rep)


def test_audit_rows_never_carry_names_or_contact(db_session, world):
    rows = db_session.scalars(select(AuditLog)).all()
    assert rows
    blob = " ".join(f"{r.action} {r.target} {r.detail}" for r in rows)
    assert not [n for n in ALL_NAMES if n in blob]
    assert W.find_leaks(blob, ALL_CONTACTS) == []


# ----------------------------------------------------------------- (d) no RRN
RRN_RE = re.compile(
    r"(rrn|jumin|\bssn\b|resident[_ -]?(reg|id|no|num)|주민등록|주민번호)", re.IGNORECASE)
# the boolean `rrn_absent_in_register` (and its UI state `rrnAbsent` / `setRrnAbsent`)
RRN_ALLOWED_TOKEN = re.compile(r"rrn_?absent(_?in_?register)?", re.IGNORECASE)
# The only free-text mentions allowed: documentation that says RRN is NOT collected.
RRN_ALLOWED_LINES = (
    "No resident registration number column, by design.",
    "개인 식별번호(주민번호 등)는 이 시스템에 저장하거나 표시하지 않습니다.",
)
BACKEND_SOURCE_DIRS = [BACKEND / "app", BACKEND / "alembic"]
FRONTEND_SOURCE_DIRS = ["app", "components", "lib"]
SOURCE_EXT = {".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".sql", ".yml", ".yaml"}


def _rrn_field(name: str) -> bool:
    return bool(RRN_RE.search(name)) and not RRN_ALLOWED_TOKEN.search(name)


def test_no_rrn_columns_in_database_schema(db_session):
    cols = db_session.execute(text(
        "select table_name, column_name from information_schema.columns "
        "where table_schema='public'")).all()
    assert not [(t, c) for t, c in cols if _rrn_field(c)]
    assert ("owners", "rrn_absent_in_register") in {(t, c) for t, c in cols}


def test_no_rrn_in_models_and_request_schemas():
    from app.models.base import Base

    assert not [(t.name, c.name) for t in Base.metadata.tables.values()
                for c in t.columns if _rrn_field(c.name)]
    spec = app.openapi()
    defs = spec.get("components", {}).get("schemas", {})
    fields = {f for sch in defs.values() for f in sch.get("properties", {})}
    assert not [f for f in fields if _rrn_field(f)], fields
    params = {p["name"] for ops in spec["paths"].values() for op in ops.values()
              for p in op.get("parameters", [])}
    assert not [p for p in params if _rrn_field(p)]


def _scan_rrn(dirs, rel_to):
    bad, scanned = [], 0
    for d in dirs:
        for f in d.rglob("*"):
            if (not f.is_file() or f.suffix not in SOURCE_EXT or "node_modules" in f.parts
                    or ".next" in f.parts or "__pycache__" in f.parts):
                continue
            scanned += 1
            for n, line in enumerate(f.read_text(errors="ignore").splitlines(), 1):
                rest = RRN_ALLOWED_TOKEN.sub("", line)
                if RRN_RE.search(rest) and not any(a in line for a in RRN_ALLOWED_LINES):
                    bad.append(f"{f.relative_to(rel_to)}:{n}: {line.strip()[:100]}")
    return bad, scanned


def test_no_rrn_in_backend_sources_and_migrations():
    bad, scanned = _scan_rrn(BACKEND_SOURCE_DIRS, BACKEND)
    assert scanned > 50
    assert not bad, bad


def test_no_rrn_in_frontend_sources():
    root = require_repo()
    bad, scanned = _scan_rrn([root / "frontend" / d for d in FRONTEND_SOURCE_DIRS], root)
    assert scanned > 50
    assert not bad, bad


def test_no_rrn_values_stored_anywhere(db_session, world):
    """No 13-digit resident-number-shaped value in any table of the seeded database."""
    rrn_value = re.compile(r"(?<!\d)\d{6}-?[1-4]\d{6}(?!\d)")
    # Hex digests/tokens (sessions.token_hash, input hashes: >= 32 hex chars) contain
    # random digit runs that match the pattern by chance (~4% per sha256): strip them.
    hexes = re.compile(r"[0-9a-f]{32,}")
    bad = sorted({t for t, row in _all_rows(db_session)
                  if t != "spatial_ref_sys"
                  and rrn_value.search(re.sub(r"\d{14,}", "", hexes.sub("", row)))})
    assert not bad, bad


def test_requests_carrying_rrn_style_fields_are_rejected(
    sclient, make_user, full_login, db_session, world
):
    csrf = _login(sclient, make_user, full_login, "SUPER_ADMIN", "rrn")
    for field in ("rrn", "resident_registration_number", "jumin", "주민등록번호"):
        r = sclient.post("/api/admin/people/owners", headers={H: csrf},
                         json={"kind": "PRIVATE", "display_name": "x", field: "900101-1234567"})
        assert r.status_code == 422, field
    csv = "owner_key,kind,display_name,rrn\nK-9,PRIVATE,주민필드,900101-1234567\n".encode()
    r = sclient.post("/api/admin/imports", files={"file": ("o.csv", csv, "text/csv")},
                     data={"kind": "owners"}, headers={H: csrf})
    assert r.status_code in (201, 422)
    if r.status_code == 201:
        # (item U) a personal-identifier column is REFUSED (row error, cells never read): not
        # echoed, not stored anywhere; the rows can only be approved by skipping them
        assert not has_token(r.text, "900101-1234567") and not has_token(r.text, "900101")
        assert r.json()["summary"]["error_rows"] == 1
        assert r.json()["summary"]["errors"][0]["field"] == "personal_id"
        bid = r.json()["id"]
        assert sclient.post(f"/api/admin/imports/{bid}/approve",
                            json={"skip_error_rows": False}, headers={H: csrf}).status_code == 409
        assert sclient.post(f"/api/admin/imports/{bid}/approve",
                            json={"skip_error_rows": True}, headers={H: csrf}).status_code == 200
        assert "900101" not in sclient.get(f"/api/admin/imports/{bid}").text
    assert not [t for t, row in _all_rows(db_session) if "900101" in row]


# ----------------------------------------------------------------- (e) logs
def test_logs_and_audit_never_contain_secrets_or_contact(
    sclient, make_user, full_login, db_session, caplog
):
    PW = "Pw-Secret-For-Log-Test-1!"
    WRONG = "Wrong-Pass-9999-x"
    KEY = "TEST-KEY-LOG-9f8e7d6c5b4a"
    CT = "010-8080-4242"
    caplog.set_level(logging.DEBUG)
    u = make_user("logflow@example.com", role="SUPER_ADMIN", password=PW)
    r = sclient.post("/api/auth/login", json={"email": u.email, "password": PW})
    pending_csrf = r.json()["csrf_token"]
    code = pyotp.TOTP(u.totp).now()
    r = sclient.post("/api/auth/mfa/verify", json={"code": code}, headers={H: pending_csrf})
    csrf = r.json()["csrf_token"]
    token = sclient.cookies.get("sid")
    assert token
    sclient.post("/api/auth/login", json={"email": u.email, "password": WRONG})
    sclient.post("/api/admin/people/owners", headers={H: csrf},
                 json={"kind": "PRIVATE", "display_name": "로그흐름테스트", "contact": CT})
    csv = f"owner_key,kind,display_name,contact\nK-LOG,PRIVATE,로그임포트테스트,{CT}\n".encode()
    r = sclient.post("/api/admin/imports", files={"file": ("o.csv", csv, "text/csv")},
                     data={"kind": "owners"}, headers={H: csrf})
    assert r.status_code == 201
    sclient.post(f"/api/admin/imports/{r.json()['id']}/approve",
                 json={"skip_error_rows": False}, headers={H: csrf})
    sclient.get("/api/admin/exports/voter_units")
    sclient.get("/api/admin/exports/parcels", params={"format": "xlsx"})
    r = sclient.post("/api/admin/connections", headers={H: csrf}, json={
        "service_kind": "MOCK", "provider": "mock", "service_name": "m",
        "endpoint": "mock://local", "api_key": KEY, "enabled": True})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    sclient.post(f"/api/admin/connections/{cid}/test", headers={H: csrf})
    sclient.post(f"/api/admin/connections/{cid}/sync", headers={H: csrf})
    sclient.post("/api/auth/logout", headers={H: csrf})

    secrets = {"password": PW, "wrong password": WRONG, "totp": code, "session token": token,
               "pending csrf": pending_csrf, "csrf": csrf, "api key": KEY, "contact": CT}
    # SQLAlchemy engine echo is not enabled by the app; scan application/uvicorn/httpx records
    log_text = "\n".join(
        f"{rec.getMessage()} {rec.exc_text or ''} {rec.args}"
        for rec in caplog.records if not rec.name.startswith("sqlalchemy"))
    leaks = [k for k, v in secrets.items() if v in log_text]
    assert not leaks, leaks
    audit = "\n".join(f"{a.action} {a.target} {a.detail}" for a in db_session.scalars(select(AuditLog)))
    leaks = [k for k, v in secrets.items() if v in audit]
    assert not leaks, leaks
    assert W.find_leaks(audit, [CT]) == []
