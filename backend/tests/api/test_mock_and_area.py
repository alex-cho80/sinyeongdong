"""I5: MOCK rows never feed an OFFICIAL result. I4: the area rule is not implemented, so a
policy that needs it cannot be approved (and an approved one keeps results provisional);
the basic area metrics are reported with unknown values as null + a missing count."""
import csv
import io
from decimal import Decimal

import pytest

from app.models import ConsentPolicy, DistrictParcel, Source
from app.services import consent_service as svc
from tests import factories as f

H = "X-CSRF-Token"
POL = "/api/admin/policies"


def _official_world(db, source=Source.MANUAL, n=5):
    owners = [f.owner(db, f"소유자{i}") for i in range(n)]
    parcels = [f.parcel(db, f"{i + 1}" * 19, o) for i, o in enumerate(owners)]
    f.official_list(db, *parcels)
    f.approve_policy_land(db)  # (0012) land owners: the policy needs a land target to be official
    f.rebuild_and_recalc(db)
    f.agree_all_verified(db)
    return owners, parcels


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="SUPER_ADMIN"):
        sclient.cookies.clear()
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


# ---- I5 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["parcel", "owner", "ownership", "building", "unit"])
def test_mock_row_in_scope_keeps_the_result_provisional(db_session, what):
    db = db_session
    owners, parcels = _official_world(db)
    assert svc.recalculate(db).result["provisional"] is False
    if what == "parcel":
        parcels[0].source = Source.MOCK
    elif what == "owner":
        owners[1].source = Source.MOCK
    elif what == "ownership":
        from sqlalchemy import select

        from app.models import Ownership

        db.scalars(select(Ownership).limit(1)).first().source = Source.MOCK
    else:
        b = f.building(db, "R-M", parcels[2], source=Source.MOCK if what == "building" else Source.MANUAL)
        f.own(db, owners[2], f.AssetType.BUILDING, b)
        if what == "unit":
            u = f.unit(db, b, "101", source=Source.MOCK)
            f.own(db, owners[2], f.AssetType.UNIT, u)
    db.flush()
    r = f.rebuild_and_recalc(db).result
    assert r["provisional"] is True
    assert "MOCK_DATA_PRESENT" in r["blockers"] and "MOCK_DATA_PRESENT" in r["reasons"]


def test_mock_row_outside_scope_does_not_block(db_session):
    db = db_session
    _official_world(db)
    f.parcel(db, "9" * 19, source=Source.MOCK)  # not on the official list
    r = f.rebuild_and_recalc(db).result
    assert r["provisional"] is False and "MOCK_DATA_PRESENT" not in r["blockers"]


def test_validation_lists_mock_rows_as_blocker(sclient, login_as, db_session):
    db = db_session
    owners, parcels = _official_world(db)
    parcels[0].source = Source.MOCK
    owners[3].source = Source.MOCK
    db.flush()
    login_as("READ_ONLY")
    items = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}
    assert items["mock_data_present"]["severity"] == "blocker"
    assert items["mock_data_present"]["count"] == 2
    rows = sclient.get("/api/admin/validation/mock_data_present").json()["items"]
    assert sorted(r["kind"] for r in rows) == ["OWNER", "PARCEL"]


# ---- I4.1 ----------------------------------------------------------------------------------
def _body(**kw):
    return {"target_ratio": "3/4", "target_op": "GTE", "joint_rep_threshold": "3/4",
            "area_requirement_applies": True, "law_refs": ["확인 필요"], **kw}


def test_policy_with_area_rule_cannot_be_approved(sclient, login_as, db_session):
    csrf = login_as()
    r = sclient.put(POL, json=_body(approved=True), headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "AREA_RULE_NOT_IMPLEMENTED"
    r = sclient.put(POL, json=_body(), headers={H: csrf})  # a draft may record it
    assert r.status_code == 201, r.text
    v = r.json()["version"]
    r = sclient.post(f"{POL}/{v}/approve", headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "AREA_RULE_NOT_IMPLEMENTED"


def test_an_approved_area_policy_keeps_results_provisional(db_session):
    db = db_session
    _official_world(db)
    db.add(ConsentPolicy(version=9, approved=True, target_num=1, target_den=2, target_op="GTE",
                         joint_num=3, joint_den=4, area_requirement_applies=True, law_refs=["x"],
                         land_target_num=1, land_target_den=2, land_target_op="GTE"))
    db.flush()
    r = svc.recalculate(db).result
    assert r["provisional"] is True
    assert "AREA_RULE_NOT_IMPLEMENTED" in r["blockers"]
    for k in ("building_rate", "land_rate"):
        assert r[k]["target_reached"] is None and "AREA_RULE_NOT_IMPLEMENTED" in r[k]["reasons"]


# ---- I4.2 ----------------------------------------------------------------------------------
def test_area_metrics_unknown_until_every_value_is_known(sclient, login_as, db_session):
    db = db_session
    owners, parcels = _official_world(db, n=3)
    login_as("READ_ONLY")
    m = sclient.get("/api/admin/dashboard").json()["area"]
    assert m["land_area_m2"] is None and m["land_area_missing"] == 3
    assert m["included_area_m2"] is None and m["included_area_missing"] == 3
    for i, p in enumerate(parcels):
        p.area_m2 = Decimal("100.50") + i
    for dp in db.query(DistrictParcel).all():
        dp.included_area_m2 = Decimal("50.25")
    db.flush()
    m = sclient.get("/api/admin/dashboard").json()["area"]
    assert m["land_area_m2"] == "304.50" and m["land_area_missing"] == 0
    assert m["included_area_m2"] == "150.75" and m["included_area_missing"] == 0
    assert m["area_consent_rate"] is None  # Phase-2 gap: never computed or shown as 0


def test_area_metrics_without_official_list(sclient, login_as, db_session):
    f.parcel(db_session, "1" * 19, area_m2=Decimal("10"))
    login_as("READ_ONLY")
    m = sclient.get("/api/admin/dashboard").json()["area"]
    assert m["land_area_m2"] == "10.00"
    assert m["included_area_m2"] is None and m["official_list"] is False


def test_calculation_export_includes_area_and_blockers(sclient, login_as, db_session):
    _official_world(db_session, n=2)
    login_as("ADMIN")
    f.rebuild_and_recalc(db_session)
    rows = {r["item"]: r["value"] for r in csv.DictReader(io.StringIO(
        sclient.get("/api/admin/exports/calculation?format=csv").content.decode("utf-8-sig")))}
    assert rows["area.land_area_m2"] == "" and rows["area.land_area_missing"] == "2"
    assert "blockers" in rows
