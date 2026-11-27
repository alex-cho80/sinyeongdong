import io
import json
import uuid
from decimal import Decimal

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from app.models import (
    AuditLog,
    District,
    DistrictParcel,
    ImportBatch,
    Owner,
    Ownership,
    Parcel,
)
from app.services import consent_service, import_service

H = "X-CSRF-Token"
D = "/api/admin/districts"
IMP = "/api/admin/imports"
ALL_ROLES = ("ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY", "SUPER_ADMIN")


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


def pnu(n: int) -> str:
    return f"{1111010100100010000 + n:019d}"


def csv_bytes(header, rows) -> bytes:
    lines = [",".join(header)] + [",".join(str(c) for c in r) for r in rows]
    return ("\n".join(lines) + "\n").encode()


def mk_district(db, name="테스트구역"):
    d = District(name=name, boundary_status="UNAVAILABLE")
    db.add(d)
    db.commit()  # rejected uploads issue db.rollback(); keep the setup
    return d


def upload(sclient, csrf, content, district_id=None, kind="district_parcels", filename="d.csv",
           source="시험 목록"):
    data = {"kind": kind}
    if district_id is not None:
        data["district_id"] = str(district_id)
    if kind == "district_parcels" and source is not None:
        data["parcel_list_source"] = source  # required since the list source/status feature
    return sclient.post(
        IMP, files={"file": (filename, content, "text/csv")}, data=data, headers={H: csrf}
    )


def approve(sclient, csrf, bid, skip=False):
    return sclient.post(f"{IMP}/{bid}/approve", json={"skip_error_rows": skip}, headers={H: csrf})


def rollback(sclient, csrf, bid, force=False):
    return sclient.post(f"{IMP}/{bid}/rollback", json={"force_partial": force}, headers={H: csrf})


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


# ---- district CRUD ----------------------------------------------------------
def test_no_seeded_district(sclient, login_as):
    login_as()
    r = sclient.get(D)
    assert r.status_code == 200 and r.json() == []


def test_create_district_boundary_unavailable_and_audited(sclient, login_as, db_session):
    csrf = login_as()
    r = sclient.post(
        D,
        json={"name": "A구역", "designation_notice": "고시 X", "change_notice": None},
        headers={H: csrf},
    )
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["name"] == "A구역" and b["designation_notice"] == "고시 X"
    assert b["change_notice"] is None
    assert b["boundary_status"] == "UNAVAILABLE"
    row = db_session.get(District, uuid.UUID(b["id"]))
    assert row.boundary_status == "UNAVAILABLE"
    audit = db_session.scalars(select(AuditLog).where(AuditLog.action == "district.create")).one()
    assert audit.target == f"district:{b['id']}"
    assert "고시 X" not in json.dumps(audit.detail, ensure_ascii=False)


def test_boundary_status_is_server_managed(sclient, login_as, db_session):
    csrf = login_as()
    r = sclient.post(D, json={"name": "A", "boundary_status": "AVAILABLE"}, headers={H: csrf})
    assert r.status_code == 422
    d = mk_district(db_session)
    r = sclient.put(f"{D}/{d.id}", json={"boundary_status": "AVAILABLE"}, headers={H: csrf})
    assert r.status_code == 422
    assert count(db_session, District) == 1


def test_name_required_and_nonblank(sclient, login_as):
    csrf = login_as()
    assert sclient.post(D, json={}, headers={H: csrf}).status_code == 422
    assert sclient.post(D, json={"name": "   "}, headers={H: csrf}).status_code == 422
    assert sclient.post(D, json={"name": "x" * 201}, headers={H: csrf}).status_code == 422


def test_update_district_only_text_fields(sclient, login_as, db_session):
    csrf = login_as()
    d = mk_district(db_session)
    r = sclient.put(
        f"{D}/{d.id}", json={"name": "B구역", "change_notice": "변경 고시"}, headers={H: csrf}
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "B구역" and r.json()["change_notice"] == "변경 고시"
    assert r.json()["designation_notice"] is None
    assert r.json()["boundary_status"] == "UNAVAILABLE"
    assert db_session.scalars(
        select(AuditLog).where(AuditLog.action == "district.update")
    ).one().detail["fields"] == ["change_notice", "name"]
    assert sclient.put(f"{D}/{d.id}", json={"name": None}, headers={H: csrf}).status_code == 422
    assert sclient.put(
        f"{D}/{uuid.uuid4()}", json={"name": "x"}, headers={H: csrf}
    ).status_code == 404


@pytest.mark.parametrize("role", ALL_ROLES)
def test_district_role_matrix(sclient, login_as, db_session, role):
    csrf = login_as(role)
    d = mk_district(db_session)
    assert sclient.get(D).status_code == 200
    can_write = role in ("ADMIN", "SUPER_ADMIN")
    r = sclient.post(D, json={"name": "N"}, headers={H: csrf})
    assert r.status_code == (201 if can_write else 403)
    r = sclient.put(f"{D}/{d.id}", json={"name": "M"}, headers={H: csrf})
    assert r.status_code == (200 if can_write else 403)


def test_districts_require_auth(sclient):
    assert sclient.get(D).status_code == 401
    assert sclient.post(D, json={"name": "x"}).status_code in (401, 403)


# ---- district_parcels import -------------------------------------------------
def test_district_parcels_requires_district_id(sclient, login_as, db_session):
    csrf = login_as()
    r = upload(sclient, csrf, csv_bytes(["pnu"], [[pnu(1)]]))
    assert r.status_code == 422
    r = upload(sclient, csrf, csv_bytes(["pnu"], [[pnu(1)]]), district_id=uuid.uuid4())
    assert r.status_code == 404
    d = mk_district(db_session)
    # district_id is not allowed for other kinds
    r = upload(sclient, csrf, csv_bytes(["pnu"], [[pnu(1)]]), d.id, kind="parcels")
    assert r.status_code == 422
    # and is not a file column
    r = upload(sclient, csrf, csv_bytes(["district_id", "pnu"], [[d.id, pnu(1)]]), d.id)
    assert r.status_code == 201, r.text
    assert r.json()["summary"]["ignored_columns"] == ["district_id"]


def test_district_parcels_preview_writes_nothing(sclient, login_as, db_session):
    csrf = login_as()
    d = mk_district(db_session)
    r = upload(sclient, csrf, csv_bytes(["pnu", "included_area_m2"],
                                        [[pnu(1), "10.5"], [pnu(2), ""], ["123", "1"],
                                         [pnu(3), "-1"], [pnu(1), "2"]]), d.id)
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["rows"] == 5 and s["valid"] == 2 and s["error_rows"] == 2 and s["duplicates"] == 1
    assert {e["row"] for e in s["errors"]} == {4, 5}
    assert count(db_session, Parcel) == 0 and count(db_session, DistrictParcel) == 0


def test_district_parcels_numeric_pnu_cell_rejected(sclient, login_as, db_session):
    csrf = login_as()
    d = mk_district(db_session)
    wb = Workbook()
    ws = wb.active
    ws.append(["pnu"])
    ws.append([1111010100100010000])
    ws.append([pnu(2)])
    buf = io.BytesIO()
    wb.save(buf)
    r = upload(sclient, csrf, buf.getvalue(), d.id, filename="a.xlsx")
    s = r.json()["summary"]
    assert s["valid"] == 1 and "must be a text cell" in s["errors"][0]["message"]


def test_district_parcels_approve_creates_links_and_stubs(
    sclient, login_as, db_session, monkeypatch
):
    calls = {"r": 0, "b": 0}
    rr, rb = consent_service.recalculate, consent_service.rebuild_voter_units

    def r_(*a, **k):
        calls["r"] += 1
        return rr(*a, **k)

    def b_(*a, **k):
        calls["b"] += 1
        return rb(*a, **k)

    monkeypatch.setattr("app.services.consent_service.recalculate", r_)
    monkeypatch.setattr("app.services.consent_service.rebuild_voter_units", b_)
    csrf = login_as()
    d = mk_district(db_session)
    existing = Parcel(pnu=pnu(1), address="기존주소", jimok="대")
    db_session.add(existing)
    db_session.flush()
    r = upload(sclient, csrf, csv_bytes(["pnu", "included_area_m2"],
                                        [[pnu(1), "10.5"], [pnu(2), ""], [pnu(3), "7"]]), d.id)
    bid = r.json()["id"]
    r = approve(sclient, csrf, bid)
    assert r.status_code == 200, r.text
    assert calls == {"r": 1, "b": 1}
    assert count(db_session, Parcel) == 3 and count(db_session, DistrictParcel) == 3
    db_session.expire_all()
    stub = db_session.scalars(select(Parcel).where(Parcel.pnu == pnu(2))).one()
    assert stub.source.value == "IMPORT" and str(stub.import_batch_id) == bid
    assert stub.address is None and stub.jimok is None and stub.area_m2 is None
    assert stub.geom is None
    ex = db_session.scalars(select(Parcel).where(Parcel.pnu == pnu(1))).one()
    assert ex.address == "기존주소" and ex.import_batch_id is None
    links = {p: a for p, a in db_session.execute(
        select(Parcel.pnu, DistrictParcel.included_area_m2)
        .join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == d.id))}
    assert str(links[pnu(1)]) == "10.50" and links[pnu(2)] is None and str(links[pnu(3)]) == "7.00"
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "import.approve")).one()
    assert pnu(1) not in json.dumps(a.detail)
    assert a.detail["district_id"] == str(d.id)


def test_district_parcels_existing_link_is_duplicate(sclient, login_as, db_session):
    csrf = login_as()
    d = mk_district(db_session)
    bid = upload(sclient, csrf, csv_bytes(["pnu"], [[pnu(1)]]), d.id).json()["id"]
    assert approve(sclient, csrf, bid).status_code == 200
    r = upload(sclient, csrf, csv_bytes(["pnu", "included_area_m2"],
                                        [[pnu(1), "99"], [pnu(2), ""]]), d.id)
    assert r.json()["summary"]["duplicates"] == 1 and r.json()["summary"]["valid"] == 1
    assert approve(sclient, csrf, r.json()["id"]).status_code == 200
    link = db_session.scalars(select(DistrictParcel)
                              .join(Parcel, Parcel.id == DistrictParcel.parcel_id)
                              .where(Parcel.pnu == pnu(1))).one()
    assert link.included_area_m2 is None  # create-only: never updated


def test_district_parcels_rollback_removes_links_and_stubs_only(sclient, login_as, db_session):
    csrf = login_as()
    d = mk_district(db_session)
    db_session.add(Parcel(pnu=pnu(1), address="기존"))
    db_session.flush()
    bid = upload(sclient, csrf, csv_bytes(["pnu"], [[pnu(1)], [pnu(2)]]), d.id).json()["id"]
    approve(sclient, csrf, bid)
    r = rollback(sclient, csrf, bid)
    assert r.status_code == 200, r.text
    assert count(db_session, DistrictParcel) == 0
    left = db_session.scalars(select(Parcel)).all()
    assert [p.pnu for p in left] == [pnu(1)]  # pre-existing parcel kept, stub removed
    assert db_session.get(ImportBatch, uuid.UUID(bid)).status.value == "ROLLED_BACK"


def test_district_parcels_rollback_conflict_when_stub_gets_ownership(
    sclient, login_as, db_session
):
    csrf = login_as()
    d = mk_district(db_session)
    bid = upload(sclient, csrf, csv_bytes(["pnu"], [[pnu(1)], [pnu(2)]]), d.id).json()["id"]
    approve(sclient, csrf, bid)
    owner = Owner(kind="PRIVATE", display_name="X")
    db_session.add(owner)
    db_session.flush()
    p = db_session.scalars(select(Parcel).where(Parcel.pnu == pnu(1))).one()
    db_session.add(Ownership(owner_id=owner.id, asset_type="LAND", asset_id=p.id,
                             share_num=1, share_den=1, verified=False))
    db_session.commit()  # a refused rollback issues db.rollback(); keep the setup
    r = rollback(sclient, csrf, bid)
    assert r.status_code == 409
    assert [c["id"] for c in r.json()["detail"]["conflicts"]] == [str(p.id)]
    assert count(db_session, Parcel) == 2 and count(db_session, DistrictParcel) == 2
    r = rollback(sclient, csrf, bid, force=True)
    assert r.status_code == 200, r.text
    # the conflicted stub is kept; both links and the other stub are removed
    assert [x.pnu for x in db_session.scalars(select(Parcel)).all()] == [pnu(1)]
    assert count(db_session, DistrictParcel) == 0


def test_district_parcels_rollback_conflict_when_link_edited(sclient, login_as, db_session):
    csrf = login_as()
    d = mk_district(db_session)
    bid = upload(sclient, csrf, csv_bytes(["pnu"], [[pnu(1)]]), d.id).json()["id"]
    approve(sclient, csrf, bid)
    link = db_session.scalars(select(DistrictParcel)).one()
    link.included_area_m2 = Decimal("5.00")
    db_session.flush()
    r = rollback(sclient, csrf, bid)
    assert r.status_code == 409
    assert r.json()["detail"]["conflicts"][0]["table"] == "district_parcels"


def test_district_parcels_roles(sclient, login_as, db_session, make_user, full_login):
    admin = login_as("ADMIN")
    d = mk_district(db_session)
    bid = upload(sclient, admin, csv_bytes(["pnu"], [[pnu(1)]]), d.id).json()["id"]
    de = full_login(make_user("de@example.com", role="DATA_ENTRY"))
    assert approve(sclient, de, bid).status_code == 403
    assert upload(sclient, de, csv_bytes(["pnu"], [[pnu(2)]]), d.id).status_code == 201
    ro = full_login(make_user("ro@example.com", role="READ_ONLY"))
    assert upload(sclient, ro, csv_bytes(["pnu"], [[pnu(3)]]), d.id).status_code == 403


# ---- numeric contact cell ----------------------------------------------------
def test_numeric_contact_cell_rejected(sclient, login_as):
    csrf = login_as()
    wb = Workbook()
    ws = wb.active
    ws.append(["owner_key", "kind", "display_name", "contact"])
    ws.append(["K1", "PRIVATE", "갑", 1098765432])
    ws.append(["K2", "PRIVATE", "을", "010-1234-5678"])
    buf = io.BytesIO()
    wb.save(buf)
    r = sclient.post(
        IMP, files={"file": ("o.xlsx", buf.getvalue(), "application/octet-stream")},
        data={"kind": "owners"}, headers={H: csrf})
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["valid"] == 1
    assert (s["errors"][0]["row"], s["errors"][0]["field"]) == (2, "contact")
    assert "must be a text cell" in s["errors"][0]["message"]
    assert "1098765432" not in json.dumps(s)
