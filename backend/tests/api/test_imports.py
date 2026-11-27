import io
import json
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from app.models import (
    AuditLog,
    Building,
    BuildingUnit,
    ConsentHistory,
    OwnerConsent,
    ImportBatch,
    Owner,
    Ownership,
    Parcel,
    VoterUnitRow,
)
from app.security import crypto
from app.services import consent_service as svc
from app.services import consent_service, import_service
from tests.leaks import has_token

H = "X-CSRF-Token"
URL = "/api/admin/imports"
FIX = Path(__file__).resolve().parents[1] / "fixtures"
PHONE = "010-9876-5432"


def pnu(n: int) -> str:
    return f"{1111010100100010000 + n:019d}"


def csv_bytes(header, rows, encoding="utf-8") -> bytes:
    lines = [",".join(header)] + [",".join(str(c) for c in r) for r in rows]
    return ("\n".join(lines) + "\n").encode(encoding)


def xlsx_bytes(header, rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(list(header))
    for r in rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        user = make_user(f"{role.lower()}@example.com", role=role)
        return full_login(user), user

    return _go


@pytest.fixture
def up(sclient):
    def _up(csrf, kind, content, filename="data.csv", column_map=None, ctype="text/csv"):
        data = {"kind": kind}
        if column_map is not None:
            data["column_map"] = json.dumps(column_map)
        return sclient.post(
            URL, files={"file": (filename, content, ctype)}, data=data, headers={H: csrf}
        )

    return _up


def parcels_csv(n=3, start=0):
    return csv_bytes(
        ["pnu", "address", "jimok", "area_m2"],
        [[pnu(start + i), f"addr{i}", "대", "100.50"] for i in range(n)],
    )


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def approve(sclient, csrf, bid, skip=False):
    return sclient.post(f"{URL}/{bid}/approve", json={"skip_error_rows": skip}, headers={H: csrf})


def rollback(sclient, csrf, bid, force=False):
    return sclient.post(
        f"{URL}/{bid}/rollback", json={"force_partial": force}, headers={H: csrf}
    )


@pytest.fixture
def spy_recalc(monkeypatch):
    calls = {"recalc": 0, "rebuild": 0}
    real_r, real_b = consent_service.recalculate, consent_service.rebuild_voter_units

    def r(*a, **k):
        calls["recalc"] += 1
        return real_r(*a, **k)

    def b(*a, **k):
        calls["rebuild"] += 1
        return real_b(*a, **k)

    monkeypatch.setattr("app.services.consent_service.recalculate", r)
    monkeypatch.setattr("app.services.consent_service.rebuild_voter_units", b)
    return calls


# ---- brief tests ------------------------------------------------------------
def test_preview_does_not_write_business_rows(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    r = up(csrf, "parcels", parcels_csv(3))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "PREVIEW"
    assert body["summary"]["rows"] == 3 and body["summary"]["valid"] == 3
    assert body["summary"]["errors"] == [] and body["summary"]["duplicates"] == 0
    assert count(db_session, Parcel) == 0
    assert db_session.scalar(select(func.count()).select_from(ImportBatch)) == 1


def test_fixture_files_utf8_and_cp949(sclient, login_as, up):
    csrf, _ = login_as()
    for name in ("parcels_ok.csv", "parcels_cp949.csv"):
        r = up(csrf, "parcels", (FIX / name).read_bytes(), filename=name)
        assert r.status_code == 201, (name, r.text)
        assert r.json()["summary"]["valid"] == 3


def test_invalid_pnu_reported_with_row_number(sclient, login_as, up):
    csrf, _ = login_as()
    content = csv_bytes(
        ["pnu", "address"], [[pnu(1), "a"], ["12345", "b"], [pnu(3), "c"], ["abc" + pnu(4)[3:], "d"]]
    )
    r = up(csrf, "parcels", content)
    s = r.json()["summary"]
    assert s["valid"] == 2 and s["rows"] == 4
    assert [(e["row"], e["field"]) for e in s["errors"]] == [(3, "pnu"), (5, "pnu")]
    assert not has_token(json.dumps(s), "12345")  # values are not echoed


def test_approve_applies_rows_and_rollback_removes_them(
    sclient, login_as, up, db_session, spy_recalc
):
    csrf, admin = login_as()
    bid = up(csrf, "parcels", parcels_csv(3)).json()["id"]
    r = approve(sclient, csrf, bid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"
    parcels = db_session.scalars(select(Parcel)).all()
    assert len(parcels) == 3
    assert all(p.source.value == "IMPORT" and str(p.import_batch_id) == bid for p in parcels)
    assert spy_recalc == {"recalc": 1, "rebuild": 1}
    audit = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "import.approve")
    ).one()
    assert audit.detail["kind"] == "parcels" and audit.detail["applied"] == 3
    assert "addr0" not in json.dumps(audit.detail)

    r = rollback(sclient, csrf, bid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ROLLED_BACK"
    assert count(db_session, Parcel) == 0
    assert spy_recalc == {"recalc": 2, "rebuild": 2}
    # approving a rolled back / already approved batch is refused
    assert approve(sclient, csrf, bid).status_code == 409


def test_rollback_after_manual_edit_of_imported_row_reports_conflict(
    sclient, login_as, up, db_session
):
    csrf, _ = login_as()
    bid = up(csrf, "parcels", parcels_csv(3)).json()["id"]
    approve(sclient, csrf, bid)
    edited = db_session.scalars(select(Parcel).where(Parcel.pnu == pnu(1))).one()
    r = sclient.put(
        f"/api/admin/assets/parcels/{edited.id}", json={"address": "edited"}, headers={H: csrf}
    )
    assert r.status_code == 200
    r = rollback(sclient, csrf, bid)
    assert r.status_code == 409
    conflicts = r.json()["detail"]["conflicts"]
    assert len(conflicts) == 1 and conflicts[0]["id"] == str(edited.id)
    assert count(db_session, Parcel) == 3  # no partial rollback
    assert db_session.get(ImportBatch, bid).status.value == "APPROVED"

    r = rollback(sclient, csrf, bid, force=True)
    assert r.status_code == 200, r.text
    assert len(r.json()["rollback"]["conflicts"]) == 1
    assert r.json()["rollback"]["removed"] == 2
    left = db_session.scalars(select(Parcel)).all()
    assert [p.pnu for p in left] == [pnu(1)]
    assert db_session.get(ImportBatch, bid).status.value == "ROLLED_BACK"


def test_oversize_upload_rejected_413(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    # just over the limit: enforced by the handler's chunked read
    big = b"pnu\n" + b"1" * (5 * 1024 * 1024)
    assert up(csrf, "parcels", big).status_code == 413
    # far over the limit: stopped by the transport-level size guard
    huge = b"pnu\n" + b"1" * (7 * 1024 * 1024)
    assert up(csrf, "parcels", huge).status_code == 413
    assert count(db_session, ImportBatch) == 0


def test_renamed_exe_as_xlsx_rejected(sclient, login_as, up):
    csrf, _ = login_as()
    assert up(csrf, "parcels", b"MZ\x90\x00" + b"\x00" * 200, filename="a.xlsx").status_code == 422
    # a zip that is not a workbook
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "hi")
    assert up(csrf, "parcels", buf.getvalue(), filename="a.xlsx").status_code == 422
    # a workbook uploaded as .csv, and wrong extensions
    assert up(csrf, "parcels", xlsx_bytes(["pnu"], [[pnu(1)]]), filename="a.csv").status_code == 422
    assert up(csrf, "parcels", parcels_csv(), filename="a.exe").status_code == 422
    assert up(csrf, "parcels", parcels_csv(), filename="a.xls").status_code == 422


def test_csv_with_wrong_encoding_gives_422_not_500(sclient, login_as, up):
    csrf, _ = login_as()
    r = up(csrf, "parcels", b"pnu,address\n" + pnu(1).encode() + b",\xff\xff\xfe\n")
    assert r.status_code == 422
    # UTF-8 with BOM and CP949 are accepted
    bom = b"\xef\xbb\xbf" + parcels_csv(2)
    assert up(csrf, "parcels", bom).status_code == 201
    cp = csv_bytes(["pnu", "address"], [[pnu(1), "서울 종로구"]], encoding="cp949")
    assert up(csrf, "parcels", cp).status_code == 201


def test_reimport_same_file_detects_duplicates(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    content = parcels_csv(3)
    bid = up(csrf, "parcels", content).json()["id"]
    approve(sclient, csrf, bid)
    s = up(csrf, "parcels", content).json()["summary"]
    assert s["duplicates"] == 3 and s["valid"] == 0


# ---- duplicates / create-only per kind ---------------------------------------
def test_duplicates_are_never_overwritten_parcels(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    db_session.add(Parcel(pnu=pnu(1), address="original"))
    db_session.flush()
    bid = up(csrf, "parcels", parcels_csv(3)).json()["id"]
    assert approve(sclient, csrf, bid).status_code == 200
    assert db_session.scalars(select(Parcel).where(Parcel.pnu == pnu(1))).one().address == "original"
    assert count(db_session, Parcel) == 3


def test_in_file_duplicate_key_skipped(sclient, login_as, up):
    csrf, _ = login_as()
    c = csv_bytes(["pnu"], [[pnu(1)], [pnu(1)], [pnu(2)]])
    s = up(csrf, "parcels", c).json()["summary"]
    assert (s["rows"], s["valid"], s["duplicates"]) == (3, 2, 1)


def buildings_csv(extra=None):
    header = ["register_id", "name", "main_use_name", "floors", "household_count"]
    rows = [["B-1", "A동", "다세대주택", 4, 8], ["B-2", "B동", "단독주택", 2, 1]]
    return csv_bytes(header + (extra or []), [r + ["x"] * len(extra or []) for r in rows])


def test_buildings_import_suggests_but_never_writes_housing_type(
    sclient, login_as, up, db_session
):
    csrf, _ = login_as()
    bid = up(csrf, "buildings", buildings_csv()).json()["id"]
    assert approve(sclient, csrf, bid).status_code == 200
    b = db_session.scalars(select(Building).where(Building.register_id == "B-1")).one()
    assert b.housing_type.value == "UNCLASSIFIED"
    assert b.housing_type_suggested == "MULTI_UNIT"
    assert b.housing_type_confirmed_by is None and b.housing_type_confirmed_at is None
    assert b.source.value == "IMPORT"
    # re-import -> duplicates, existing building untouched
    s = up(csrf, "buildings", buildings_csv()).json()["summary"]
    assert s["duplicates"] == 2 and s["valid"] == 0


def test_housing_type_column_rejected(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    r = up(csrf, "buildings", buildings_csv(["housing_type"]))
    s = r.json()["summary"]
    assert s["valid"] == 0 and s["rows"] == 2
    assert {e["field"] for e in s["errors"]} == {"housing_type"}
    assert approve(sclient, csrf, r.json()["id"]).status_code == 409
    assert count(db_session, Building) == 0


def owners_csv(rows=None, extra_header=None):
    header = ["owner_key", "kind", "display_name", "agency_id"] + (extra_header or [])
    rows = rows or [["O-1", "PRIVATE", "Test Owner One", ""], ["O-2", "PUBLIC", "Test Agency", "AG-1"]]
    return csv_bytes(header, rows)


def test_owners_public_requires_agency_and_duplicates(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    c = owners_csv([["O-1", "PUBLIC", "No Agency", ""], ["O-2", "PRIVATE", "Fine", ""],
                    ["O-2", "PRIVATE", "Fine again", ""]])
    s = up(csrf, "owners", c).json()["summary"]
    assert s["valid"] == 1 and s["duplicates"] == 1 and len(s["errors"]) == 1
    assert s["errors"][0]["row"] == 2
    bid = up(csrf, "owners", owners_csv()).json()["id"]
    assert approve(sclient, csrf, bid).status_code == 200
    o = db_session.scalars(select(Owner).where(Owner.external_key == "O-1")).one()
    assert o.source.value == "IMPORT" and str(o.import_batch_id) == bid
    # known key -> duplicate, never overwritten
    s = up(csrf, "owners", owners_csv([["O-1", "PRIVATE", "Overwrite?", ""]])).json()["summary"]
    assert s["duplicates"] == 1
    assert db_session.scalars(select(Owner).where(Owner.external_key == "O-1")).one().display_name == "Test Owner One"


@pytest.fixture
def base_assets(db_session):
    p = Parcel(pnu=pnu(1), address="a")
    b = Building(register_id="B-1")
    db_session.add_all([p, b])
    db_session.flush()
    u = BuildingUnit(building_id=b.id, dong="1", ho="101")
    db_session.add(u)
    db_session.flush()
    return p, b, u


def ownerships_csv(rows):
    header = ["owner_key", "asset_type", "pnu", "register_id", "dong", "ho",
              "share_num", "share_den", "verified"]
    return csv_bytes(header, rows)


def test_ownerships_import_resolves_refs_and_duplicates(
    sclient, login_as, up, db_session, base_assets, spy_recalc
):
    csrf, _ = login_as()
    assert approve(sclient, csrf, up(csrf, "owners", owners_csv()).json()["id"]).status_code == 200
    spy_recalc["recalc"] = 0
    rows = [
        ["O-1", "LAND", pnu(1), "", "", "", 1, 2, "true"],
        ["O-2", "LAND", pnu(1), "", "", "", 1, 2, "true"],
        ["O-1", "BUILDING", "", "B-1", "", "", "", "", "false"],
        ["O-2", "UNIT", "", "B-1", "1", "101", 1, 1, "true"],
        ["NOPE", "LAND", pnu(1), "", "", "", 1, 1, "true"],      # unknown owner
        ["O-1", "LAND", pnu(2), "", "", "", 1, 1, "true"],       # unknown parcel
        ["O-1", "UNIT", "", "B-1", "9", "999", 1, 1, "true"],    # unknown unit
        ["O-1", "LAND", pnu(1), "", "", "", 1, 1, "true"],       # in-file duplicate key
        ["O-2", "BUILDING", "", "B-1", "", "", 1, "", "true"],   # share pair incomplete
    ]
    r = up(csrf, "ownerships", ownerships_csv(rows))
    s = r.json()["summary"]
    assert s["valid"] == 4 and s["duplicates"] == 1
    assert sorted(e["row"] for e in s["errors"]) == [6, 7, 8, 10]
    assert approve(sclient, csrf, r.json()["id"], skip=False).status_code == 409
    r2 = approve(sclient, csrf, r.json()["id"], skip=True)
    assert r2.status_code == 200, r2.text
    assert count(db_session, Ownership) == 4
    assert spy_recalc["recalc"] == 1
    assert db_session.scalars(select(Ownership)).first().source.value == "IMPORT"
    assert count(db_session, VoterUnitRow) >= 1  # rebuilt
    # re-import: all duplicates
    s = up(csrf, "ownerships", ownerships_csv(rows[:4])).json()["summary"]
    assert s["duplicates"] == 4


def test_ownership_verified_column_required(sclient, login_as, up):
    csrf, _ = login_as()
    c = csv_bytes(["owner_key", "asset_type", "pnu"], [["O-1", "LAND", pnu(1)]])
    assert up(csrf, "ownerships", c).status_code == 422


# ---- contact -----------------------------------------------------------------
def test_contact_rejected_for_data_entry(sclient, login_as, up, db_session):
    csrf, _ = login_as("DATA_ENTRY")
    c = owners_csv([["O-1", "PRIVATE", "Name", "", PHONE]], extra_header=["contact"])
    r = up(csrf, "owners", c)
    assert r.status_code == 201
    s = r.json()["summary"]
    assert s["valid"] == 0 and {e["field"] for e in s["errors"]} == {"contact"}
    assert PHONE not in r.text
    batch = db_session.get(ImportBatch, r.json()["id"])
    assert PHONE not in json.dumps(batch.parsed_rows, ensure_ascii=False)


def test_contact_encrypted_for_admin_and_never_echoed(sclient, login_as, up, db_session):
    csrf, _ = login_as("ADMIN")
    c = owners_csv([["O-1", "PRIVATE", "Name", "", PHONE]], extra_header=["contact"])
    r = up(csrf, "owners", c)
    assert r.status_code == 201 and r.json()["summary"]["valid"] == 1
    assert PHONE not in r.text
    batch = db_session.get(ImportBatch, r.json()["id"])
    assert PHONE not in json.dumps(batch.parsed_rows, ensure_ascii=False)
    bid = r.json()["id"]
    r = approve(sclient, csrf, bid)
    assert PHONE not in r.text
    o = db_session.scalars(select(Owner).where(Owner.external_key == "O-1")).one()
    assert o.contact_encrypted and o.contact_encrypted != PHONE
    assert crypto.decrypt(o.contact_encrypted) == PHONE
    for a in db_session.scalars(select(AuditLog)):
        assert PHONE not in json.dumps(a.detail or {}, ensure_ascii=False)
    r = sclient.get(f"{URL}/{bid}/errors.csv")
    assert PHONE not in r.text and PHONE not in sclient.get(f"{URL}/{bid}").text
    r = sclient.get("/api/admin/exports/parcels?format=csv")
    assert PHONE not in r.text


# ---- consents ----------------------------------------------------------------
@pytest.fixture
def voters(db_session, make_user):
    """Two owners with land (one consent record each, 0012); returns their owner ids."""
    p1, p2 = Parcel(pnu=pnu(1)), Parcel(pnu=pnu(2))
    o1, o2 = Owner(kind="PRIVATE", display_name="Owner A"), Owner(kind="PRIVATE", display_name="Owner B")
    db_session.add_all([p1, p2, o1, o2])
    db_session.flush()
    db_session.add_all([
        Ownership(owner_id=o1.id, asset_type="LAND", asset_id=p1.id, share_num=1, share_den=1, verified=True),
        Ownership(owner_id=o2.id, asset_type="LAND", asset_id=p2.id, share_num=1, share_den=1, verified=True),
    ])
    db_session.flush()
    svc.rebuild_voter_units(db_session)
    return [str(o1.id), str(o2.id)]


def consents_csv(rows, header=("owner_id", "intent", "document_submitted", "confirmed_on", "method", "note")):
    return csv_bytes(list(header), rows)


def rec(db, oid):
    return db.scalars(
        select(OwnerConsent).where(OwnerConsent.owner_id == oid)
        .execution_options(populate_existing=True)
    ).one()


def test_consents_import_updates_and_resets_verification(
    sclient, login_as, up, db_session, voters, spy_recalc
):
    csrf, admin = login_as("ADMIN")
    v1, v2 = voters
    r1 = rec(db_session, v1)
    r1.intent, r1.document_submitted, r1.document_verified = "AGREE", True, True
    db_session.flush()
    rows = [[v1, "DISAGREE", "true", "2026-11-01", "visit", "n1"], [v2, "AGREE", "true", "2026-11-02", "", ""]]
    r = up(csrf, "consents", consents_csv(rows))
    assert r.status_code == 201 and r.json()["summary"]["valid"] == 2, r.text
    assert approve(sclient, csrf, r.json()["id"]).status_code == 200
    a = rec(db_session, v1)
    assert a.intent.value == "DISAGREE" and a.document_verified is False  # reset
    assert a.method == "visit" and a.confirmed_on.isoformat() == "2026-11-01"
    b = rec(db_session, v2)
    assert b.intent.value == "AGREE" and b.document_submitted and not b.document_verified
    assert b.agreed_on is not None
    hist = db_session.scalars(
        select(ConsentHistory).where(ConsentHistory.owner_id == v1, ConsentHistory.changed_by == admin.id)
    ).all()
    assert len(hist) == 1
    assert spy_recalc["recalc"] == 1  # once for the whole batch, not per row


def test_consents_import_cannot_set_verified_or_withdrawn(
    sclient, login_as, up, db_session, voters
):
    csrf, _ = login_as("ADMIN")
    v1, _ = voters
    for col in ("document_verified", "withdrawn"):
        c = consents_csv([[v1, "AGREE", "true", "true"]], header=("owner_id", "intent", "document_submitted", col))
        r = up(csrf, "consents", c)
        s = r.json()["summary"]
        assert s["valid"] == 0 and {e["field"] for e in s["errors"]} == {col}
        assert approve(sclient, csrf, r.json()["id"]).status_code == 409
    assert rec(db_session, v1).intent.value == "UNKNOWN"


def test_consents_unknown_voter_is_row_error_and_roles(sclient, login_as, up, make_user, full_login):
    csrf, _ = login_as("ADMIN")
    s = up(csrf, "consents", consents_csv([["V-NOPE", "AGREE", "", "", "", ""]])).json()["summary"]
    assert s["valid"] == 0 and s["errors"][0]["field"] == "owner_id"
    zero = "00000000-0000-0000-0000-000000000000"
    s = up(csrf, "consents", consents_csv([[zero, "AGREE", "", "", "", ""]])).json()["summary"]
    assert s["valid"] == 0 and s["errors"][0]["field"] == "owner_id"
    s = up(csrf, "consents", consents_csv([["AGREE"]], header=("intent",))).json()["summary"]
    assert s["valid"] == 0 and s["errors"][0]["field"] == "owner_key"
    de = full_login(make_user("de2@example.com", role="DATA_ENTRY"))
    assert up(de, "consents", consents_csv([["V-1", "AGREE", "", "", "", ""]])).status_code == 403
    assert up(de, "parcels", parcels_csv()).status_code == 201


def test_consents_duplicate_voter_in_file_is_conflict(sclient, login_as, up, voters):
    csrf, _ = login_as("ADMIN")
    v1, _ = voters
    s = up(csrf, "consents", consents_csv([[v1, "AGREE", "", "", "", ""], [v1, "DISAGREE", "", "", "", ""]])).json()["summary"]
    assert s["conflicts"] == 1 and s["valid"] == 1


def test_consents_rollback_restores_previous_values(sclient, login_as, up, db_session, voters, spy_recalc):
    csrf, admin = login_as("ADMIN")
    v1, v2 = voters
    r1 = rec(db_session, v1)
    r1.intent, r1.document_submitted, r1.document_verified, r1.method = "AGREE", True, True, "old"
    db_session.flush()
    rows = [[v1, "DISAGREE", "false", "2026-11-01", "new", "x"], [v2, "AGREE", "true", "", "", ""]]
    bid = up(csrf, "consents", consents_csv(rows)).json()["id"]
    assert approve(sclient, csrf, bid).status_code == 200
    spy_recalc["recalc"] = 0
    assert rollback(sclient, csrf, bid).status_code == 200
    a = rec(db_session, v1)
    assert (a.intent.value, a.document_submitted, a.document_verified, a.method) == ("AGREE", True, True, "old")
    assert a.confirmed_on is None and a.note is None
    assert rec(db_session, v2).intent.value == "UNKNOWN"
    hist = db_session.scalars(
        select(ConsentHistory).where(ConsentHistory.owner_id == v1).order_by(ConsentHistory.created_at.desc())
    ).first()
    assert hist.after.get("rollback_of_batch") == bid and hist.changed_by == admin.id
    assert spy_recalc["recalc"] == 1


def test_consents_rollback_conflict_when_edited_since(sclient, login_as, up, db_session, voters):
    csrf, _ = login_as("ADMIN")
    v1, v2 = voters
    bid = up(csrf, "consents", consents_csv([[v1, "AGREE", "", "", "", ""], [v2, "AGREE", "", "", "", ""]])).json()["id"]
    approve(sclient, csrf, bid)
    version = rec(db_session, v1).version
    r = sclient.put(f"/api/admin/consents/owners/{v1}", json={"intent": "DISAGREE", "version": version}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert rollback(sclient, csrf, bid).status_code == 409
    assert rec(db_session, v2).intent.value == "AGREE"


# ---- approve / atomicity ------------------------------------------------------
def test_approve_refused_with_error_rows_unless_skip(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    c = csv_bytes(["pnu"], [[pnu(1)], ["bad"], [pnu(3)]])
    bid = up(csrf, "parcels", c).json()["id"]
    r = approve(sclient, csrf, bid)
    assert r.status_code == 409 and count(db_session, Parcel) == 0
    assert db_session.get(ImportBatch, bid).status.value == "PREVIEW"
    r = approve(sclient, csrf, bid, skip=True)
    assert r.status_code == 200 and count(db_session, Parcel) == 2


def test_approve_is_atomic(sclient, login_as, up, db_session, monkeypatch):
    csrf, _ = login_as()
    bid = up(csrf, "parcels", parcels_csv(3)).json()["id"]

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.services.consent_service.rebuild_voter_units", boom)
    with pytest.raises(RuntimeError):
        approve(sclient, csrf, bid)
    assert count(db_session, Parcel) == 0
    assert db_session.get(ImportBatch, bid).status.value == "PREVIEW"
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == "import.approve")).first() is None


def test_rollback_conflict_when_other_batch_references_row(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    bid = up(csrf, "parcels", parcels_csv(2)).json()["id"]
    approve(sclient, csrf, bid)
    owner = Owner(kind="PRIVATE", display_name="X")
    db_session.add(owner)
    db_session.flush()
    p = db_session.scalars(select(Parcel).where(Parcel.pnu == pnu(0))).one()
    db_session.add(Ownership(owner_id=owner.id, asset_type="LAND", asset_id=p.id, share_num=1, share_den=1, verified=False))
    db_session.flush()
    r = rollback(sclient, csrf, bid)
    assert r.status_code == 409
    assert r.json()["detail"]["conflicts"][0]["id"] == str(p.id)
    assert count(db_session, Parcel) == 2


# ---- roles / reads -------------------------------------------------------------
def test_role_matrix(sclient, login_as, up, make_user, full_login):
    admin, _ = login_as("ADMIN")
    bid = up(admin, "parcels", parcels_csv()).json()["id"]
    de = full_login(make_user("de@example.com", role="DATA_ENTRY"))
    assert approve(sclient, de, bid).status_code == 403
    assert rollback(sclient, de, bid).status_code == 403
    assert up(de, "parcels", parcels_csv(1, 20)).status_code == 201
    for role in ("READ_ONLY", "CONSENT_REVIEWER"):
        c = full_login(make_user(f"{role.lower()}@example.com", role=role))
        assert up(c, "parcels", parcels_csv()).status_code == 403
        assert approve(sclient, c, bid).status_code == 403
        assert sclient.get(URL).status_code == 200
        r = sclient.get(f"{URL}/{bid}")
        assert r.status_code == 200 and "parsed_rows" not in r.text and "undo" not in r.text
        assert sclient.get(f"{URL}/{bid}/errors.csv").status_code == 200


def test_requires_auth_and_csrf(sclient, login_as):
    assert sclient.get(URL).status_code in (401, 403)
    csrf, _ = login_as()
    r = sclient.post(URL, files={"file": ("a.csv", parcels_csv(), "text/csv")}, data={"kind": "parcels"})
    assert r.status_code == 403


def test_errors_csv_content_and_escaping(sclient, login_as, up):
    from app.services.export_service import safe_cell

    csrf, _ = login_as()
    c = csv_bytes(["pnu"], [["bad1"], [pnu(2)], ["bad3"]])
    bid = up(csrf, "parcels", c).json()["id"]
    r = sclient.get(f"{URL}/{bid}/errors.csv")
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in r.headers["content-disposition"]
    lines = r.content.decode("utf-8-sig").strip().splitlines()
    assert lines[0] == "row,field,message" and lines[1].startswith("2,pnu,") and lines[2].startswith("4,pnu,")
    assert "bad1" not in r.text
    for bad in ("=1+1", "+1", "-1", "@x", "\tx", "\rx"):
        assert safe_cell(bad) == "'" + bad
    assert safe_cell("ok") == "ok" and safe_cell(5) == 5 and safe_cell(None) is None


def test_list_and_get_batches_summary_only(sclient, login_as, up):
    csrf, _ = login_as()
    bid = up(csrf, "parcels", parcels_csv()).json()["id"]
    lst = sclient.get(URL).json()
    assert lst["total"] == 1 and lst["items"][0]["id"] == bid
    one = sclient.get(f"{URL}/{bid}").json()
    assert one["kind"] == "parcels" and one["filename"] == "data.csv"
    assert sclient.get(f"{URL}/00000000-0000-0000-0000-000000000000").status_code == 404


# ---- parsing hardening -----------------------------------------------------------
def test_xlsx_import_works_and_ignores_formulas(sclient, login_as, up):
    csrf, _ = login_as()
    wb = Workbook()
    ws = wb.active
    ws.append(["pnu", "address", "area_m2"])
    ws.append([pnu(1), "=HYPERLINK(\"http://x\")", 10.5])
    ws.append([pnu(2), "=1+1", 7])
    buf = io.BytesIO()
    wb.save(buf)
    r = up(csrf, "parcels", buf.getvalue(), filename="a.xlsx")
    assert r.status_code == 201, r.text
    assert r.json()["summary"]["valid"] == 2


def test_zip_bomb_rejected(sclient, login_as, up):
    csrf, _ = login_as()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/worksheets/sheet1.xml", b"\x00" * (60 * 1024 * 1024))
    assert buf.tell() < 5 * 1024 * 1024
    assert up(csrf, "parcels", buf.getvalue(), filename="a.xlsx").status_code == 422
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        for i in range(210):
            z.writestr(f"xl/x{i}.xml", "<a/>")
    assert up(csrf, "parcels", buf.getvalue(), filename="a.xlsx").status_code == 422


def test_xml_entity_expansion_rejected(sclient, login_as, up):
    csrf, _ = login_as()
    good = io.BytesIO(xlsx_bytes(["pnu"], [[pnu(1)]]))
    out = io.BytesIO()
    with zipfile.ZipFile(good) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in zin.namelist():
            d = zin.read(n)
            if n == "xl/workbook.xml":
                d = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>' + d.split(b"?>", 1)[-1]
            zout.writestr(n, d)
    assert up(csrf, "parcels", out.getvalue(), filename="a.xlsx").status_code == 422


def test_too_many_rows_and_columns(sclient, login_as, up):
    csrf, _ = login_as()
    many = b"pnu\n" + b"1\n" * 50_001
    assert up(csrf, "parcels", many).status_code == 422
    wide = ",".join(f"c{i}" for i in range(101)).encode() + b"\n" + b",".join([b"1"] * 101) + b"\n"
    assert up(csrf, "parcels", wide).status_code == 422


def test_nul_bytes_and_empty_file_rejected(sclient, login_as, up):
    csrf, _ = login_as()
    assert up(csrf, "parcels", b"pnu\n" + pnu(1).encode() + b"\x00\n").status_code == 422
    assert up(csrf, "parcels", b"").status_code == 422
    assert up(csrf, "parcels", b"pnu\n").status_code == 422  # header only, no rows


def test_column_map_and_missing_required_column(sclient, login_as, up):
    csrf, _ = login_as()
    c = csv_bytes(["필지번호", "주소", "지목"], [[pnu(1), "a", "대"], [pnu(2), "b", "답"]])
    r = up(csrf, "parcels", c, column_map={"필지번호": "pnu", "주소": "address"})
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["valid"] == 2 and s["ignored_columns"] == ["지목"]  # names, shown by the wizard
    assert up(csrf, "parcels", c).status_code == 422  # pnu column not found
    assert up(csrf, "parcels", c, column_map={"필지번호": "nonsense"}).status_code == 422
    assert up(csrf, "parcels", c, column_map={"필지번호": "pnu", "주소": "pnu"}).status_code == 422
    assert up(csrf, "bogus", c).status_code == 422


def test_control_characters_are_cleaned(sclient, login_as, up, db_session):
    csrf, _ = login_as()
    c = ('pnu,address\n' + pnu(1) + ',"a\x07b\x1bc"\n').encode()
    bid = up(csrf, "parcels", c).json()["id"]
    approve(sclient, csrf, bid)
    assert db_session.scalars(select(Parcel)).one().address == "a b c"


# ---- review fixes: numeric identifiers -------------------------------------------
def test_numeric_identifier_cells_are_row_errors(sclient, login_as, up):
    csrf, _ = login_as()
    wb = Workbook()
    ws = wb.active
    ws.append(["pnu", "address"])
    ws.append([1111010100100010000, "int"])
    ws.append([1111010100100010000.0, "float"])
    ws.append([pnu(3), "text"])
    buf = io.BytesIO()
    wb.save(buf)
    r = up(csrf, "parcels", buf.getvalue(), filename="a.xlsx")
    s = r.json()["summary"]
    assert s["valid"] == 1
    assert [(e["row"], e["field"]) for e in s["errors"]] == [(2, "pnu"), (3, "pnu")]
    assert "must be a text cell" in s["errors"][0]["message"]
    assert "1111010100100" not in json.dumps(s)


def test_numeric_ho_ok_but_owner_key_numeric_rejected(
    sclient, login_as, up, db_session, base_assets
):
    csrf, _ = login_as()
    assert approve(sclient, csrf, up(csrf, "owners", owners_csv()).json()["id"]).status_code == 200
    wb = Workbook()
    ws = wb.active
    ws.append(["owner_key", "asset_type", "register_id", "dong", "ho", "verified"])
    ws.append(["O-1", "UNIT", "B-1", "1", 101, "true"])
    ws.append([12345, "UNIT", "B-1", "1", 101, "true"])
    ws.append(["O-2", "UNIT", "B-1", "1", 10 ** 7, "true"])
    buf = io.BytesIO()
    wb.save(buf)
    s = up(csrf, "ownerships", buf.getvalue(), filename="a.xlsx").json()["summary"]
    assert s["valid"] == 1
    assert [(e["row"], e["field"]) for e in s["errors"]] == [(3, "owner_key"), (4, "ho")]


# ---- review fixes: preview retention -----------------------------------------------
def _no_names(batch):
    txt = json.dumps(batch.parsed_rows, ensure_ascii=False)
    assert "Test Owner" not in txt and "contact_enc" not in txt and '"data"' not in txt


def test_discard_by_creator_and_admin_and_other_user(
    sclient, login_as, up, db_session, make_user, full_login
):
    de, _ = login_as("DATA_ENTRY")
    bid = up(de, "owners", owners_csv()).json()["id"]
    r = sclient.post(f"{URL}/{bid}/discard", headers={H: de})
    assert r.status_code == 200 and r.json()["status"] == "DISCARDED"
    db_session.expire_all()
    _no_names(db_session.get(ImportBatch, bid))
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == "import.discard")).one()
    assert sclient.post(f"{URL}/{bid}/discard", headers={H: de}).status_code == 409

    bid2 = up(de, "owners", owners_csv()).json()["id"]
    other = full_login(make_user("de_other@example.com", role="DATA_ENTRY"))
    assert sclient.post(f"{URL}/{bid2}/discard", headers={H: other}).status_code == 403
    admin = full_login(make_user("adm2@example.com", role="ADMIN"))
    assert sclient.post(f"{URL}/{bid2}/discard", headers={H: admin}).status_code == 200
    assert approve(sclient, admin, bid2).status_code == 409


def test_discard_approved_batch_conflict(sclient, login_as, up):
    csrf, _ = login_as()
    bid = up(csrf, "parcels", parcels_csv()).json()["id"]
    approve(sclient, csrf, bid)
    assert sclient.post(f"{URL}/{bid}/discard", headers={H: csrf}).status_code == 409


def test_preview_expires_and_approve_refused(sclient, login_as, up, db_session):
    from datetime import UTC, datetime, timedelta

    old = datetime.now(UTC) - timedelta(days=8)
    csrf, _ = login_as()
    bid = up(csrf, "owners", owners_csv()).json()["id"]
    db_session.get(ImportBatch, bid).created_at = old
    db_session.flush()
    r = approve(sclient, csrf, bid)
    assert r.status_code == 409 and r.json()["detail"] == "preview_expired"
    db_session.expire_all()
    b = db_session.get(ImportBatch, bid)
    assert b.status.value == "EXPIRED"
    _no_names(b)
    assert count(db_session, Owner) == 0
    bid2 = up(csrf, "owners", owners_csv()).json()["id"]
    db_session.get(ImportBatch, bid2).created_at = old
    db_session.flush()
    assert sclient.get(f"{URL}/{bid2}").json()["status"] == "EXPIRED"
    bid3 = up(csrf, "owners", owners_csv()).json()["id"]
    db_session.get(ImportBatch, bid3).created_at = old
    db_session.flush()
    items = {i["id"]: i["status"] for i in sclient.get(URL).json()["items"]}
    assert items[bid3] == "EXPIRED"


def test_per_user_preview_cap(sclient, login_as, up):
    csrf, _ = login_as()
    for i in range(5):
        assert up(csrf, "parcels", parcels_csv(1, i)).status_code == 201
    r = up(csrf, "parcels", parcels_csv(1, 9))
    assert r.status_code == 429 and r.json()["detail"] == "too_many_previews"


def test_rollback_integrity_error_maps_to_409(sclient, login_as, up, db_session, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    csrf, _ = login_as()
    bid = up(csrf, "parcels", parcels_csv(2)).json()["id"]
    approve(sclient, csrf, bid)

    def boom(*a, **k):
        raise IntegrityError("x", {}, Exception("fk"))

    monkeypatch.setattr(import_service, "_rollback_created", boom)
    r = rollback(sclient, csrf, bid)
    assert r.status_code == 409 and r.json()["detail"] == "rollback_conflict"
    assert count(db_session, Parcel) == 2
    assert db_session.get(ImportBatch, bid).status.value == "APPROVED"


def test_a_consent_batch_from_before_0012_cannot_be_rolled_back(sclient, login_as, db_session):
    """Its undo entries name voter units whose records no longer drive the rates (Ruling)."""
    from app.models import BatchStatus

    csrf, admin = login_as("ADMIN")
    b = ImportBatch(kind="consents", filename="old.csv", status=BatchStatus.APPROVED,
                    summary={"rows": 1}, created_by=admin.id,
                    undo={"consents": [{"voter_id": "V-old", "before": {}, "after_version": 2}]})
    db_session.add(b)
    db_session.commit()
    r = rollback(sclient, csrf, str(b.id))
    assert r.status_code == 409 and "0012" in r.text
