import io
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.models import (
    AuditLog,
    Building,
    Owner,
    Ownership,
    Parcel,
)
from app.services import consent_service as svc

E = "/api/admin/exports"
FORMULA = '=HYPERLINK("x")'
SECRET_CONTACT = "010-1111-2222"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


@pytest.fixture
def data(db_session):
    from app.security import crypto

    p1 = Parcel(pnu="1" * 19, address="addr", area_m2=Decimal("10.50"))
    p2 = Parcel(pnu="2" * 19, address="=cmd|'/c calc'!A1")
    b1 = Building(register_id="B-1", name="-bad name")  # UNCLASSIFIED
    owner = Owner(kind="PRIVATE", display_name=FORMULA,
                  contact_encrypted=crypto.encrypt(SECRET_CONTACT))
    db_session.add_all([p1, p2, b1, owner])
    db_session.flush()
    db_session.add(Ownership(owner_id=owner.id, asset_type="LAND", asset_id=p1.id,
                             share_num=1, share_den=1, verified=False))
    db_session.flush()
    svc.rebuild_voter_units(db_session)
    svc.recalculate(db_session)
    return p1, p2, b1, owner


def test_export_escapes_formula_cells(sclient, login_as, data):
    login_as()
    r = sclient.get(f"{E}/voter_units?format=csv")
    assert r.status_code == 200
    text = r.content.decode("utf-8-sig")
    assert "'" + FORMULA in text.replace('""', '"')
    assert r.content.startswith(b"\xef\xbb\xbf")
    r = sclient.get(f"{E}/parcels?format=csv")
    assert "'=cmd" in r.text
    # xlsx: no formula cell may be written
    r = sclient.get(f"{E}/voter_units?format=xlsx")
    ws = load_workbook(io.BytesIO(r.content)).active
    cells = [c for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert any(c.value.startswith("'=HYPERLINK") for c in cells)
    assert all(c.data_type != "f" for c in cells)
    r = sclient.get(f"{E}/buildings?format=xlsx")
    ws = load_workbook(io.BytesIO(r.content)).active
    assert "'-bad name" in {c.value for row in ws.iter_rows() for c in row}


def test_export_is_audited_and_role_checked(
    sclient, login_as, data, db_session, make_user, full_login
):
    login_as("ADMIN")
    r = sclient.get(f"{E}/parcels?format=csv")
    assert r.status_code == 200
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "export")).one()
    assert a.detail == {"report": "parcels", "format": "csv", "rows": 2}
    assert a.actor_id is not None
    assert sclient.get(f"{E}/voter_units?format=xlsx").status_code == 200
    n = len(db_session.scalars(select(AuditLog).where(AuditLog.action == "export")).all())
    assert n == 2

    full_login(make_user("ro@example.com", role="READ_ONLY"))
    for rep in ("voter_units", "consents"):
        assert sclient.get(f"{E}/{rep}?format=csv").status_code == 403
    for rep in ("parcels", "buildings", "calculation", "data_gaps"):
        assert sclient.get(f"{E}/{rep}?format=csv").status_code == 200
    # denied attempts wrote no export audit row
    rows = db_session.scalars(select(AuditLog).where(AuditLog.action == "export")).all()
    assert len(rows) == 2 + 4
    assert {r.detail["report"] for r in rows if r.actor_id != a.actor_id} == {
        "parcels", "buildings", "calculation", "data_gaps"}
    assert sclient.get(f"{E}/nope?format=csv").status_code == 404
    assert sclient.get(f"{E}/parcels?format=pdf").status_code == 422


def test_role_matrix_for_owner_name_reports(sclient, data, make_user, full_login):
    for role, ok in (("SUPER_ADMIN", True), ("ADMIN", True), ("DATA_ENTRY", False),
                     ("CONSENT_REVIEWER", False), ("READ_ONLY", False)):
        full_login(make_user(f"{role.lower()}@x.com", role=role))
        for rep in ("voter_units", "consents"):
            assert (sclient.get(f"{E}/{rep}?format=csv").status_code == 200) is ok, (role, rep)
        assert sclient.get(f"{E}/parcels?format=csv").status_code == 200, role


def test_unauthenticated_export_denied(sclient, data, db_session):
    assert sclient.get(f"{E}/parcels?format=csv").status_code in (401, 403)
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == "export")).first() is None


def test_contact_is_never_exported(sclient, login_as, data):
    login_as()
    for rep in ("parcels", "buildings", "voter_units", "consents", "calculation", "data_gaps"):
        for fmt in ("csv", "xlsx"):
            r = sclient.get(f"{E}/{rep}?format={fmt}")
            assert r.status_code == 200, (rep, fmt)
            assert SECRET_CONTACT.encode() not in r.content
            assert b"contact" not in r.content.lower()


def test_download_headers(sclient, login_as, data):
    login_as()
    r = sclient.get(f"{E}/parcels?format=csv")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    cd = r.headers["content-disposition"]
    assert cd.startswith("attachment;") and "parcels-" in cd and cd.endswith('.csv"')
    assert r.headers["content-type"].startswith("text/csv")
    r = sclient.get(f"{E}/parcels?format=xlsx")
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert r.content[:2] == b"PK"


def test_data_gaps_content(sclient, login_as, data):
    login_as()
    r = sclient.get(f"{E}/data_gaps?format=csv")
    rows = [line.split(",") for line in r.content.decode("utf-8-sig").strip().splitlines()]
    assert rows[0] == ["type", "asset_type", "key", "detail"]
    kinds = {(row[0], row[2]) for row in rows[1:]}
    assert ("UNVERIFIED_OWNERSHIP", "1" * 19) in kinds
    assert ("PARCEL_WITHOUT_OWNERSHIP", "2" * 19) in kinds
    assert ("BUILDING_UNCLASSIFIED", "B-1") in kinds
    assert ("PARCEL_WITHOUT_OWNERSHIP", "1" * 19) not in kinds
    # provisional rule v0: b1 has no units and no BUILDING ownership
    assert ("BUILDING_WITHOUT_OWNERSHIP", "B-1") in kinds


def test_data_gaps_lists_units_without_ownership(sclient, login_as, data, db_session):
    from app.models import BuildingUnit

    _p1, _p2, b1, _o = data
    db_session.add(BuildingUnit(building_id=b1.id, dong="1", ho="101"))
    db_session.flush()
    login_as()
    r = sclient.get(f"{E}/data_gaps?format=csv")
    kinds = {(row.split(",")[0], row.split(",")[2])
             for row in r.content.decode("utf-8-sig").strip().splitlines()[1:]}
    assert ("UNIT_WITHOUT_OWNERSHIP", "B-1/1/101") in kinds
    # a building with units is judged by its units only (no double count)
    assert ("BUILDING_WITHOUT_OWNERSHIP", "B-1") not in kinds


def test_calculation_report(sclient, login_as, data):
    login_as()
    r = sclient.get(f"{E}/calculation?format=csv")
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0] == "item,value"
    assert "denominator" in text and "provisional" in text


def test_consents_report(sclient, login_as, data):
    login_as()
    r = sclient.get(f"{E}/consents?format=csv")
    text = r.content.decode("utf-8-sig")
    # (0012) one row per OWNER consent with the units (both populations) it counts in
    assert text.splitlines()[0].startswith("owner_id,owner_name,building_units,land_units,intent")
    assert "UNKNOWN" in text


def test_calculation_report_has_two_rates_and_no_combined_rate(sclient, login_as, data):
    login_as()
    text = sclient.get(f"{E}/calculation?format=csv").content.decode("utf-8-sig")
    keys = {line.split(",", 1)[0] for line in text.splitlines()[1:]}
    assert {"building.denominator", "land.denominator", "building.intent_rate_float",
            "land.official_rate_float", "building.target", "land.reasons"} <= keys
    assert not {"denominator", "intent_rate_float", "official_rate_float",
                "agree_incomplete_joint"} & keys


def test_streaming_large_export(sclient, login_as, db_session):
    login_as()
    db_session.add_all([Parcel(pnu=f"{i:019d}", address=f"a{i}") for i in range(10_500)])
    db_session.flush()
    r = sclient.get(f"{E}/parcels?format=csv")
    assert r.status_code == 200
    assert len(r.content.decode("utf-8-sig").strip().splitlines()) == 10_501
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "export")).one()
    assert a.detail["rows"] == 10_500
    r = sclient.get(f"{E}/parcels?format=xlsx")
    ws = load_workbook(io.BytesIO(r.content), read_only=True).active
    assert sum(1 for _ in ws.iter_rows()) == 10_501


NASTY = ["\x01=HYPERLINK(1)", " =1+1", "​=cmd", "\n@SUM(1)", " +1", "\t-2"]


def test_safe_cell_strips_controls_then_checks_leading_whitespace():
    from app.services.export_service import safe_cell

    for v in NASTY:
        out = safe_cell(v)
        assert out.startswith("'"), repr(v)
        assert "\x01" not in out
    assert safe_cell("plain") == "plain" and safe_cell(" ok") == " ok"


def test_writers_emit_inert_text_in_header_and_cells():
    import csv as _csv

    from app.services.export_service import write_csv, write_xlsx

    spool, _ = write_csv(NASTY, [NASTY])
    rows = list(_csv.reader(io.StringIO(spool.read().decode("utf-8-sig"), newline="")))
    assert len(rows) == 2
    for line in rows:
        assert all(c.startswith("'") for c in line)
    spool, _ = write_xlsx(NASTY, [NASTY])
    ws = load_workbook(io.BytesIO(spool.read())).active
    cells = [c for row in ws.iter_rows() for c in row]
    assert len(cells) == 2 * len(NASTY)
    assert all(c.data_type != "f" and str(c.value).startswith("'") for c in cells)


def test_export_of_nasty_stored_values_is_inert(sclient, login_as, db_session):
    login_as()
    db_session.add(Parcel(pnu="3" * 19, address="\x01=HYPERLINK(1)"))
    db_session.flush()
    r = sclient.get(f"{E}/parcels?format=xlsx")
    ws = load_workbook(io.BytesIO(r.content)).active
    cells = [c for row in ws.iter_rows() for c in row if c.value is not None]
    assert all(c.data_type != "f" for c in cells)
    assert any(str(c.value).startswith("'=HYPERLINK") for c in cells)
