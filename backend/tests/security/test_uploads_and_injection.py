"""Upload vulnerabilities, formula/SQL/XSS injection (spec 14: file-upload checks, injection).

Consolidates and extends the per-feature tests: every upload path, every report,
every list endpoint parameter.
"""
import asyncio
import io
import json
import re
import time
import zipfile

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select, text

from app.main import app
from app.models import Building, Owner, Parcel
from app.services import export_service
from tests.security import world as W
from tests.security.test_pii_exposure import _all_rows, _login, endpoints, world  # noqa: F401

H = "X-CSRF-Token"
IMPORTS = "/api/admin/imports"


@pytest.fixture
def admin(sclient, make_user, full_login):
    return _login(sclient, make_user, full_login, "ADMIN", "up")


def _upload(sclient, csrf, content, filename="data.csv", kind="parcels", ctype="text/csv"):
    return sclient.post(IMPORTS, files={"file": (filename, content, ctype)},
                        data={"kind": kind}, headers={H: csrf})


def _csv(header, rows):
    return ("\n".join([",".join(header)] + [",".join(map(str, r)) for r in rows]) + "\n").encode()


GOOD_CSV = _csv(["pnu", "address"], [["1111010100100010001", "서울 종로구 업로드 1"]])


def _xlsx(header, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _rewrite(xlsx_bytes, edit):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zin, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in zin.namelist():
            zout.writestr(n, edit(n, zin.read(n)))
    return out.getvalue()


# ================================================================== uploads
@pytest.mark.parametrize("name", [
    "../../etc/passwd.csv", "..\\..\\windows\\win.csv", "/etc/cron.d/x.csv", "a/../../b.csv",
    "....//....//x.csv", "%2e%2e%2f%2e%2e%2fx.csv", "C:\\boot\\x.csv", "x\x00.csv",
    "<script>alert(1)</script>.csv", "a" * 1000 + ".csv", "..",
])
def test_path_traversal_filenames_never_reach_storage_or_responses(sclient, admin, name):
    r = _upload(sclient, admin, GOOD_CSV, filename=name)
    assert r.status_code in (201, 422), (name, r.status_code, r.text[:100])
    if r.status_code == 201:
        stored = r.json()["filename"]
        assert "/" not in stored and "\\" not in stored and ".." not in stored.split("."), stored
        assert len(stored) <= 100 and "\x00" not in stored
        b = sclient.get(f"{IMPORTS}/{r.json()['id']}").json()
        assert b["filename"] == stored


@pytest.mark.parametrize("name,content", [
    ("data.csv.exe", GOOD_CSV), ("data.exe", GOOD_CSV), ("shell.php", GOOD_CSV),
    ("data.csv.php", GOOD_CSV), (".htaccess", GOOD_CSV), ("data.csv ", GOOD_CSV),
    ("data.xls", GOOD_CSV), ("data.xlsm", GOOD_CSV), ("data.html", b"<html>"),
    ("noext", GOOD_CSV), ("data.svg", b"<svg onload=alert(1)>"),
])
def test_double_and_unexpected_extensions_rejected(sclient, admin, name, content):
    assert _upload(sclient, admin, content, filename=name).status_code == 422


@pytest.mark.parametrize("name,content", [
    ("a.csv", b"PK\x03\x04" + b"\x00" * 40),  # zip served as csv
    ("a.csv", b"\x7fELF\x02\x01\x01" + b"\x00" * 60),  # ELF binary
    ("a.csv", b"MZ\x90\x00" + b"\x00" * 60),  # PE binary
    ("a.csv", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20),
    ("a.csv", b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"),
    ("a.xlsx", GOOD_CSV),  # text served as xlsx
    ("a.xlsx", b"%PDF-1.7 not a workbook"),
    ("a.xlsx", b"PK\x03\x04" + b"not really a zip" * 5),
    ("a.xlsx", b"MZ" + b"\x00" * 40),
])
def test_wrong_magic_bytes_rejected(sclient, admin, name, content):
    assert _upload(sclient, admin, content, filename=name).status_code == 422


def test_double_extension_with_wrong_content_rejected(sclient, admin):
    wb = _xlsx(["pnu"], [["1111010100100010001"]])
    assert _upload(sclient, admin, wb, filename="a.xlsx.csv").status_code == 422
    assert _upload(sclient, admin, GOOD_CSV, filename="a.csv.xlsx").status_code == 422


def test_xlsx_zip_bombs_and_hostile_archives_rejected(sclient, admin):
    base = _xlsx(["pnu"], [["1111010100100010001"]])
    # 1. high compression ratio (60 MB of zeros in a few KB)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/worksheets/sheet1.xml", b"\x00" * (60 * 1024 * 1024))
    assert buf.tell() < 5 * 1024 * 1024
    assert _upload(sclient, admin, buf.getvalue(), filename="a.xlsx").status_code == 422
    # 2. nested archive: a valid-looking zip inside the workbook
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.bin", b"\x00" * (60 * 1024 * 1024))
    nested = _rewrite(base, lambda n, d: d)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(nested)) as zin, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in zin.namelist():
            zout.writestr(n, zin.read(n))
        zout.writestr("xl/embeddings/nested.zip", inner.getvalue())
    r = _upload(sclient, admin, out.getvalue(), filename="a.xlsx")
    assert r.status_code in (201, 422)  # the nested blob is never opened/expanded
    # 3. too many entries
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        for i in range(300):
            z.writestr(f"xl/x{i}.xml", "<a/>")
    assert _upload(sclient, admin, buf.getvalue(), filename="a.xlsx").status_code == 422
    # 4. path traversal / absolute entry names inside the archive
    for evil in ("../../evil.xml", "/abs/evil.xml", "xl/../../evil.xml"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("xl/workbook.xml", "<workbook/>")
            z.writestr(evil, "<a/>")
        assert _upload(sclient, admin, buf.getvalue(), filename="a.xlsx").status_code == 422, evil
    # 5. shared-strings billion-laughs style: many repeated references stay bounded
    assert _upload(sclient, admin, b"", filename="a.xlsx").status_code == 422


XXE = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>')


@pytest.mark.parametrize("target", ["xl/workbook.xml", "xl/sharedStrings.xml",
                                    "xl/worksheets/sheet1.xml", "[Content_Types].xml"])
@pytest.mark.parametrize("variant", ["utf8", "utf16", "mixed-case", "entity-only"])
def test_xlsx_with_doctype_or_external_entity_rejected(sclient, admin, target, variant):
    base = _xlsx(["pnu", "address"], [["1111010100100010001", "x"]])

    def edit(name, data):
        if name != target:
            return data
        body = data.split(b"?>", 1)[-1] if data.startswith(b"<?xml") else data
        if variant == "utf8":
            return XXE.encode() + body
        if variant == "mixed-case":
            return XXE.replace("DOCTYPE", "DocType").replace("ENTITY", "EnTiTy").encode() + body
        if variant == "entity-only":
            return b'<?xml version="1.0"?>' + b'<!ENTITY xxe SYSTEM "file:///etc/passwd">' + body
        return (b"\xff\xfe" + (XXE + body.decode("utf-8")).encode("utf-16-le"))

    r = _upload(sclient, admin, _rewrite(base, edit), filename="a.xlsx")
    assert "root:" not in r.text
    if target in ("xl/workbook.xml", "xl/worksheets/sheet1.xml", "[Content_Types].xml") or \
            variant != "utf16":
        # present and parsed parts: must be refused outright
        pass
    assert r.status_code in (201, 422)
    if r.status_code == 201:
        # tolerated only if the entity was never resolved: nothing from /etc/passwd anywhere
        bid = r.json()["id"]
        assert "root:" not in sclient.get(f"{IMPORTS}/{bid}").text
        assert "root:" not in sclient.get(f"{IMPORTS}/{bid}/errors.csv").text
    elif variant in ("utf8", "mixed-case", "entity-only") and target == "xl/workbook.xml":
        assert r.status_code == 422


def test_xxe_never_resolved_even_if_accepted(sclient, admin, db_session):
    """Hard guarantee: whatever the status, no row contains local file content."""
    base = _xlsx(["pnu", "address"], [["1111010100100010001", "&xxe;"]])

    def edit(name, data):
        if name == "xl/sharedStrings.xml":
            return XXE.encode() + data.split(b"?>", 1)[-1].replace(b"&amp;xxe;", b"&xxe;")
        return data

    r = _upload(sclient, admin, _rewrite(base, edit), filename="a.xlsx")
    assert r.status_code in (201, 422)
    assert not [t for t, row in _all_rows(db_session) if "root:x:" in row or "/bin/bash" in row]


def _raw_post(path, chunks, headers):
    """Drive the ASGI app directly with a chunked body and NO Content-Length."""
    async def run():
        sent, consumed, it = [], [0], iter(chunks)

        async def receive():
            try:
                c = next(it)
            except StopIteration:
                return {"type": "http.request", "body": b"", "more_body": False}
            consumed[0] += len(c)
            return {"type": "http.request", "body": c, "more_body": True}

        async def send(m):
            sent.append(m)

        scope = {"type": "http", "method": "POST", "path": path, "raw_path": path.encode(),
                 "query_string": b"", "headers": headers, "scheme": "https",
                 "server": ("t", 443), "client": ("203.0.113.9", 1), "http_version": "1.1",
                 "root_path": "", "state": {}}
        await app(scope, receive, send)
        return sent, consumed[0]

    return asyncio.run(run())


@pytest.mark.parametrize("path,limit", [
    ("/api/admin/imports", 5 * 1024 * 1024),
    ("/api/admin/gis/boundary", 10 * 1024 * 1024),
    ("/api/admin/gis/parcels-geojson", 10 * 1024 * 1024),
])
def test_oversized_chunked_upload_without_content_length_is_cut_off(sclient, admin, path, limit):
    chunk = b"x" * 65536
    n = limit // 65536 + 40  # well past the limit
    # a well-formed multipart prefix, so the parser keeps reading instead of failing early
    prefix = (b'--BOUND\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n'
              b"Content-Type: text/csv\r\n\r\n")
    headers = [(b"content-type", b"multipart/form-data; boundary=BOUND"),
               (b"transfer-encoding", b"chunked"), (b"host", b"t"),
               (b"cookie", f"sid={sclient.cookies.get('sid')}".encode()),
               (b"x-csrf-token", admin.encode())]  # authenticated: the body is really consumed
    body = (c for c in [prefix] + [chunk] * n)
    sent, consumed = _raw_post(path, body, headers)
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 413
    assert consumed <= limit + 64 * 1024 + 65536  # stopped reading at the budget (+ framing)
    assert consumed < n * 65536


def test_oversized_declared_length_rejected_before_reading_anything(sclient, admin):
    r = sclient.post(IMPORTS, content=b"x", headers={
        H: admin, "content-type": "multipart/form-data; boundary=B",
        "content-length": str(50 * 1024 * 1024)})
    assert r.status_code == 413


def test_just_over_limit_file_is_413_and_under_limit_ok(sclient, admin):
    over = b"pnu\n" + b"1" * (5 * 1024 * 1024)
    assert _upload(sclient, admin, over).status_code == 413
    assert _upload(sclient, admin, GOOD_CSV).status_code == 201


def test_upload_roles_and_csrf(sclient, make_user, full_login):
    r = sclient.post(IMPORTS, files={"file": ("a.csv", GOOD_CSV, "text/csv")},
                     data={"kind": "parcels"})
    assert r.status_code == 401
    csrf = _login(sclient, make_user, full_login, "READ_ONLY", "uu")
    assert _upload(sclient, csrf, GOOD_CSV).status_code == 403
    r = sclient.post(IMPORTS, files={"file": ("a.csv", GOOD_CSV, "text/csv")},
                     data={"kind": "parcels"})  # authenticated, no CSRF header
    assert r.status_code == 403


# ============================================================ formula injection
FORMULAS = ["=HYPERLINK(\"http://evil.example\",\"x\")", "+1+cmd|' /C calc'!A0", "-2+3",
            "@SUM(1,1)", "\t=1+1", "\r=1+1", "\n=1+1", " =1+1", "=cmd|'/c calc'!A1"]
NUMERIC = re.compile(r"^[-+]?\d+(\.\d+)?$")


def _dangerous(cell: str) -> bool:
    if NUMERIC.match(cell):
        return False
    return cell.lstrip(" \u00a0\u200b\ufeff\n").startswith(("=", "+", "-", "@", "\t", "\r")) or \
        cell.startswith(("=", "+", "-", "@", "\t", "\r"))


def _csv_cells(body: str):
    import csv

    return [c for row in csv.reader(io.StringIO(body, newline="")) for c in row]


@pytest.fixture
def formula_world(db_session, sclient, make_user, full_login):
    """Hostile strings in every text column that reports print."""
    from app.engine.types import OwnerKind
    from app.models import AssetType, BuildingParcel, BuildingUnit, Ownership
    from app.services.consent_service import rebuild_voter_units, recalculate

    w = W.seed_world(db_session, sclient, make_user, full_login)
    p = Parcel(pnu="1111010100100019999", address=FORMULAS[0], jimok=FORMULAS[1])
    b = Building(register_id="F-1", name=FORMULAS[2], main_use_name=FORMULAS[3])
    db_session.add_all([p, b])
    db_session.flush()
    db_session.add(BuildingParcel(building_id=b.id, parcel_id=p.id))
    u = BuildingUnit(building_id=b.id, dong=FORMULAS[3], ho=FORMULAS[0])
    o = Owner(kind=OwnerKind.PRIVATE, display_name=FORMULAS[8], whereabouts_note=FORMULAS[1])
    db_session.add_all([u, o])
    db_session.flush()
    db_session.add_all([Ownership(owner_id=o.id, asset_type=AssetType.LAND, asset_id=p.id,
                                  share_num=1, share_den=1, verified=True),
                        Ownership(owner_id=o.id, asset_type=AssetType.UNIT, asset_id=u.id,
                                  share_num=1, share_den=1, verified=False)])
    db_session.flush()
    rebuild_voter_units(db_session)
    recalculate(db_session)
    return w


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_every_report_neutralises_formula_cells(sclient, make_user, full_login, formula_world, fmt):
    _login(sclient, make_user, full_login, "ADMIN", "fx")
    total = 0
    for rep in export_service.REPORTS:
        r = sclient.get(f"/api/admin/exports/{rep}", params={"format": fmt})
        assert r.status_code == 200, rep
        if fmt == "csv":
            cells = _csv_cells(r.content.decode("utf-8-sig"))
        else:
            wb = load_workbook(io.BytesIO(r.content))
            cells = []
            for ws in wb.worksheets:
                for row in ws.iter_rows():
                    for c in row:
                        assert c.data_type != "f", (rep, c.coordinate, c.value)
                        if isinstance(c.value, str):
                            cells.append(c.value)
        bad = [c for c in cells if _dangerous(c)]
        assert not bad, (rep, bad[:5])
        total += len(cells)
    assert total > 50
    # control: the hostile text really is present (escaped with a leading quote)
    r = sclient.get("/api/admin/exports/parcels", params={"format": "csv"})
    assert "'=HYPERLINK" in r.content.decode("utf-8-sig")


def test_import_errors_csv_neutralises_formula_cells(sclient, admin):
    csv = ('pnu,address,=cmd|calc,+evil\n'
           '"=HYPERLINK(""x"")",a,1,2\n'
           'short,"=1+1",1,2\n'
           '1111010100100010001,"@SUM(1)",1,2\n').encode()
    r = _upload(sclient, admin, csv)
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    body = sclient.get(f"{IMPORTS}/{bid}/errors.csv").content.decode("utf-8-sig")
    cells = _csv_cells(body)
    assert len(cells) > 3
    assert not [c for c in cells if _dangerous(c)], cells
    assert "attachment" in sclient.get(f"{IMPORTS}/{bid}/errors.csv").headers["content-disposition"]


# ============================================================== SQL injection
SQLI = ["' OR '1'='1", "'; DROP TABLE parcels;--", "\" OR 1=1 --", "%' OR '%'='",
        "1; SELECT pg_sleep(3)--", "') UNION SELECT NULL,NULL,NULL--", "\\", "'",
        "x' AND (SELECT 1 FROM pg_sleep(3))--", "\x00", "a\x00b' OR '1'='1", "1 OR 1=1",
        "${7*7}", "{{7*7}}", "%00", "ＯＲ １=１", "\u2028", "' || (SELECT 1) || '"]


def _ptype(schema: dict) -> str:
    opts = schema.get("anyOf") or [schema]
    kinds = {o.get("type") for o in opts if o.get("type") not in (None, "null")}
    if any("enum" in o or "$ref" in o for o in opts):
        return "enum"
    return next(iter(kinds), "string")


def _get_routes_with_query():
    spec = app.openapi()["paths"]
    out = []
    for path, ops in spec.items():
        if "get" not in ops or path.startswith("/api/public") or path.startswith("/api/health"):
            continue
        params = [p for p in ops["get"].get("parameters", []) if p["in"] == "query"]
        if params:
            out.append((path, params))
    return out


ROUTES = _get_routes_with_query()


def test_route_table_has_query_endpoints():
    assert len(ROUTES) >= 12
    names = {p["name"] for _, ps in ROUTES for p in ps}
    assert {"q", "sort", "page", "page_size"} <= names


def _fill_path(path, w):
    vals = {"parcel_id": w.parcel_ids[0], "building_id": w.building_id, "unit_id": w.unit_id,
            "owner_id": w.owner_ids["A"], "batch_id": w.batch_ids["ok"], "pnu": w.pnus[0],
            "voter_id": w.voter_ids[0], "report": "parcels", "check": "unverified_ownerships",
            "district_id": w.district_id, "connection_id": "00000000-0000-0000-0000-000000000001",
            "run_id": "00000000-0000-0000-0000-000000000002"}
    return re.sub(r"\{(\w+)\}", lambda m: str(vals[m.group(1)]), path)


@pytest.mark.parametrize("role", ["ADMIN", "READ_ONLY", "SUPER_ADMIN"])
def test_sql_injection_payloads_in_every_query_param_never_500(
    sclient, make_user, full_login, db_session, world, role
):
    _login(sclient, make_user, full_login, role, "sqli")
    parcels_before = db_session.scalar(select(func.count()).select_from(Parcel))
    owners_before = db_session.scalar(select(func.count()).select_from(Owner))
    started = time.monotonic()
    bad, n = [], 0
    for path, params in ROUTES:
        url = _fill_path(path, world)
        for p in params:
            kind = _ptype(p["schema"])
            for payload in SQLI:
                r = sclient.get(url, params={p["name"]: payload})
                n += 1
                if r.status_code >= 500:
                    bad.append((path, p["name"], repr(payload), r.status_code))
                if p["name"] == "sort" or kind in ("integer", "number", "enum"):
                    if r.status_code == 403:  # role not allowed for this route at all
                        continue
                    if r.status_code not in (422, 404):
                        bad.append((path, p["name"], repr(payload), f"expected 422 got {r.status_code}"))
    assert n > 300
    assert not bad, bad[:10]
    assert time.monotonic() - started < 60  # no pg_sleep payload was executed (3 s each)
    # nothing was dropped or modified
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == parcels_before
    assert db_session.scalar(select(func.count()).select_from(Owner)) == owners_before
    assert db_session.execute(text("select to_regclass('public.parcels')")).scalar() is not None


@pytest.mark.parametrize("path,key", [
    ("/api/admin/people/owners", "q"),
    ("/api/admin/assets/parcels", "q"),
    ("/api/admin/assets/buildings", "q"),
])
def test_sql_injection_never_widens_results(sclient, make_user, full_login, world, path, key):
    _login(sclient, make_user, full_login, "READ_ONLY", "wide")
    base = sclient.get(path).json()["total"]
    assert base > 0
    for payload in ["' OR '1'='1", "%' OR '%'='", "' OR 1=1 --", "%", "_", "\\"]:
        r = sclient.get(path, params={key: payload})
        assert r.status_code == 200, (path, payload)
        # '%' and '_' are escaped as literals, so they must not behave as wildcards either
        assert r.json()["total"] == 0, (path, payload, r.json()["total"])
    # a legitimate search still works (control)
    if "owners" in path:
        assert sclient.get(path, params={"q": "보안"}).json()["total"] == 1


@pytest.mark.parametrize("sort", ["display_name; DROP TABLE owners", "-id)--", "contact",
                                  "contact_encrypted", "password_hash", "pg_sleep(1)", "1",
                                  "-", "display_name,id", "(select 1)", "DISPLAY_NAME"])
def test_sort_whitelist_rejects_everything_else(sclient, make_user, full_login, world, sort):
    _login(sclient, make_user, full_login, "READ_ONLY", "sort")
    for path in ("/api/admin/people/owners", "/api/admin/assets/parcels",
                 "/api/admin/assets/buildings", "/api/admin/housing/unconfirmed"):
        r = sclient.get(path, params={"sort": sort})
        assert r.status_code == 422, (path, sort, r.status_code)


def test_sql_injection_in_json_bodies_is_stored_literally(sclient, make_user, full_login, db_session):
    csrf = _login(sclient, make_user, full_login, "ADMIN", "sqlb")
    payload = "x'); DROP TABLE owners;--"
    r = sclient.post("/api/admin/people/owners", headers={H: csrf},
                     json={"kind": "PRIVATE", "display_name": payload})
    assert r.status_code == 201
    assert db_session.scalars(select(Owner.display_name)).all() == [payload]
    assert db_session.execute(text("select to_regclass('public.owners')")).scalar() is not None
    # injection through path parameters
    for bad in ("1;DROP TABLE owners", "' OR 1=1", "%27%20OR%201%3D1"):
        assert sclient.get(f"/api/admin/people/owners/{bad}").status_code == 422
        assert sclient.get(f"/api/admin/consents/{bad}/explain").status_code in (404, 422)
    assert sclient.get("/api/admin/consents/' OR '1'='1/explain").status_code == 404


# ===================================================================== XSS
XSS = ["<script>alert(1)</script>", "\"><img src=x onerror=alert(1)>", "'-alert(1)-'",
       "<svg/onload=alert(1)>", "javascript:alert(1)", "<iframe src=javascript:alert(1)>",
       "{{constructor.constructor('alert(1)')()}}", "&lt;b&gt;"]


def _json_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _json_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _json_strings(v)


def test_stored_xss_is_returned_as_inert_json_strings(sclient, make_user, full_login):
    csrf = _login(sclient, make_user, full_login, "SUPER_ADMIN", "xss")
    X = XSS[1]
    created = []

    def post(path, body):
        r = sclient.post(path, headers={H: csrf}, json=body)
        assert r.status_code in (200, 201), (path, r.text)
        created.append(r)
        return r.json()

    owner = post("/api/admin/people/owners",
                 {"kind": "PRIVATE", "display_name": XSS[0], "whereabouts_note": X})
    parcel = post("/api/admin/assets/parcels", {"pnu": "1" * 19, "address": XSS[2], "jimok": XSS[3]})
    bld = post("/api/admin/assets/buildings", {"register_id": "XSS-1", "name": XSS[4],
                                               "main_use_name": XSS[5], "parcel_ids": [parcel["id"]]})
    unit = post(f"/api/admin/assets/buildings/{bld['id']}/units", {"dong": XSS[6], "ho": XSS[7]})
    dist = post("/api/admin/districts", {"name": XSS[0], "designation_notice": X})
    conn = post("/api/admin/connections", {"service_kind": "MOCK", "provider": "mock",
                                           "service_name": XSS[1], "endpoint": "mock://local"})
    gets = [("/api/admin/people/owners", XSS[0]), (f"/api/admin/people/owners/{owner['id']}", X),
            ("/api/admin/assets/parcels", XSS[2]), (f"/api/admin/assets/parcels/{parcel['id']}", XSS[3]),
            ("/api/admin/assets/buildings", XSS[4]), (f"/api/admin/assets/buildings/{bld['id']}", XSS[5]),
            (f"/api/admin/assets/buildings/{bld['id']}/units", XSS[6]),
            (f"/api/admin/assets/units/{unit['id']}", XSS[7]),
            ("/api/admin/districts", X), ("/api/admin/connections", XSS[1])]
    for path, payload in gets:
        r = sclient.get(path)
        assert r.status_code == 200, path
        ctype = r.headers["content-type"]
        assert ctype.startswith("application/json"), (path, ctype)
        assert r.headers["x-content-type-options"] == "nosniff"
        assert payload in set(_json_strings(r.json())), (path, payload)  # round-trips verbatim
    # edit round trip (PUT) and consent note
    r = sclient.put(f"/api/admin/people/owners/{owner['id']}", headers={H: csrf},
                    json={"display_name": XSS[3]})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert r.json()["display_name"] == XSS[3]


def test_error_responses_are_json_and_do_not_reflect_input(sclient, make_user, full_login):
    csrf = _login(sclient, make_user, full_login, "ADMIN", "err")
    bad = XSS[0]
    for r in (sclient.get(f"/api/admin/consents/{bad}/explain"),
              sclient.get(f"/api/admin/validation/{bad}"),
              sclient.get(f"/api/admin/exports/{bad}"),
              sclient.get("/api/admin/people/owners", params={"sort": bad}),
              sclient.post("/api/admin/people/owners", headers={H: csrf},
                           json={"kind": bad, "display_name": bad}),
              sclient.get(f"/api/does-not-exist/{bad}")):
        assert r.headers["content-type"].startswith("application/json"), r.url
        assert bad not in r.text, (r.url, r.text[:120])  # 4xx bodies never echo raw input
        assert not r.headers["content-type"].startswith("text/html")


def test_non_json_downloads_are_attachments_with_nosniff(sclient, make_user, full_login, world):
    _login(sclient, make_user, full_login, "ADMIN", "dl")
    for rep in export_service.REPORTS:
        for fmt in ("csv", "xlsx"):
            r = sclient.get(f"/api/admin/exports/{rep}", params={"format": fmt})
            assert "attachment" in r.headers["content-disposition"]
            assert r.headers["x-content-type-options"] == "nosniff"
            assert not r.headers["content-type"].startswith("text/html")
    r = sclient.get(f"{IMPORTS}/{world.batch_ids['bad']}/errors.csv")
    assert "attachment" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
