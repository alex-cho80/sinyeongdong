"""B5: data validation summary and drill-down lists (read roles, no contact)."""
from datetime import UTC, datetime

import pytest

from app.engine.types import OwnerKind
from app.models import (
    AssetType,
    BatchStatus,
    Building,
    BuildingParcel,
    BuildingUnit,
    District,
    DistrictBoundary,
    DistrictParcel,
    HousingType,
    ImportBatch,
    Owner,
    Ownership,
    Parcel,
    Source,
)
from app.security import crypto

S = "/api/admin/validation"
CONTACT = "010-4444-3333"
READ_ROLES = ("SUPER_ADMIN", "ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY")
SQUARE = "SRID=4326;MULTIPOLYGON(((127 37,127.001 37,127.001 37.001,127 37.001,127 37)))"


@pytest.fixture
def as_role(sclient, make_user, full_login):
    def _go(role="READ_ONLY"):
        sclient.cookies.clear()
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


def _owner(db, name, **kw):
    o = Owner(kind=OwnerKind.PRIVATE, display_name=name, contact_encrypted=crypto.encrypt(CONTACT), **kw)
    db.add(o)
    db.flush()
    return o


def _own(db, owner, t, asset, verified=True):
    db.add(Ownership(owner_id=owner.id, asset_type=t, asset_id=asset.id,
                     share_num=1, share_den=1, verified=verified))
    db.flush()


@pytest.fixture
def seeded(db_session):
    db = db_session
    a = _owner(db, "동명이인")
    b = _owner(db, "동명이인")  # same name, different person: never merged
    _owner(db, "소유없음")  # no ownerships
    lost = _owner(db, "소재불명인", whereabouts_unknown=True)
    p_ok = Parcel(pnu="1" * 19, address="신영동 1", source=Source.API, jimok="대", area_m2=10)
    p_unv = Parcel(pnu="2" * 19, address="신영동 2", source=Source.IMPORT)
    p_orphan = Parcel(pnu="3" * 19, address="신영동 3", source=Source.MANUAL, geom=SQUARE)
    db.add_all([p_ok, p_unv, p_orphan])
    db.flush()
    _own(db, a, AssetType.LAND, p_ok)
    _own(db, b, AssetType.LAND, p_unv, verified=False)
    _own(db, lost, AssetType.LAND, p_ok)
    # buildings: lonely (no units, no ownership), owned (no units, BUILDING ownership),
    # with units (one owned, one not)
    lonely = Building(register_id="R-LONELY", name="외딴집", housing_type=HousingType.UNCLASSIFIED,
                      housing_type_suggested="DETACHED", housing_type_warnings=["대장 용도와 이름 불일치"])
    owned = Building(register_id="R-OWNED", housing_type=HousingType.MULTI_UNIT,
                     housing_type_suggested="ROW_HOUSE", housing_type_warnings=[])
    withunits = Building(register_id="R-UNITS", name="유닛빌라", housing_type=HousingType.MULTI_UNIT,
                         housing_type_suggested="MULTI_UNIT")
    db.add_all([lonely, owned, withunits])
    db.flush()
    db.add(BuildingParcel(building_id=lonely.id, parcel_id=p_ok.id))
    _own(db, a, AssetType.BUILDING, owned)
    u1 = BuildingUnit(building_id=withunits.id, dong="가", ho="101")
    u2 = BuildingUnit(building_id=withunits.id, dong="가", ho="102")
    db.add_all([u1, u2])
    db.flush()
    _own(db, b, AssetType.UNIT, u1)
    db.add(ImportBatch(kind="parcels", filename="x.csv", status=BatchStatus.PREVIEW))
    db.add(ImportBatch(kind="parcels", filename="y.csv", status=BatchStatus.APPROVED,
                       approved_at=datetime.now(UTC)))
    db.flush()
    return dict(a=a, b=b, p_ok=p_ok, p_unv=p_unv, p_orphan=p_orphan, lonely=lonely,
                owned=owned, withunits=withunits, u2=u2)


EXPECTED_ALWAYS = {
    "official_list_missing": 1,  # C1: no DistrictParcel rows yet -> blocker
    "mock_data_present": 0,  # I5: a real 0 (the seeded rows are not MOCK)
    "official_list_unconfirmed": 0,  # no list at all: missing, not unconfirmed
    "unverified_ownerships": 1,
    "parcels_without_ownership": 1,
    "buildings_without_ownership": 1,
    "units_without_ownership": 1,
    "unclassified_buildings": 1,
    "suggestion_differs_from_confirmed": 1,
    "housing_type_warnings": 1,
    "owners_whereabouts_unknown": 1,
    "owners_without_ownerships": 1,
    "same_name_owners": 1,
    "import_batches_preview_pending": 1,
    "joint_partial": 0,  # (0012) covered in test_joint_counts.py
    "legacy_joint_consents": 0,  # (0012) covered in test_legacy_snapshot.py
    "co_owner_count_mismatch": 0,
    "provisional_owners": 0,  # (G) covered in test_provisional_owner.py
    "duplicate_owner_names": 1,  # (P) the seeded 동명이인 pair (covered in test_owner_dedup.py)  # (D') no 공유지연명 reference fetched (test_co_owner_checks.py)
    "public_land_private_owner": 0,
}
CONDITIONAL = ("parcels_without_geometry", "parcels_outside_official_list",
               "official_parcels_not_fetched", "ownerships_outside_scope")


def _summary(sclient):
    r = sclient.get(f"{S}/summary")
    assert r.status_code == 200, r.text
    return {i["check"]: i for i in r.json()["items"]}


def test_summary_counts_without_boundary_or_official_list(sclient, as_role, seeded):
    as_role()
    rows = _summary(sclient)
    assert set(rows) == set(EXPECTED_ALWAYS) | set(CONDITIONAL)
    for k, n in EXPECTED_ALWAYS.items():
        assert rows[k]["count"] == n, (k, rows[k])
    # no boundary / no official list yet: not applicable -> null, never 0
    for k in CONDITIONAL:
        assert rows[k]["count"] is None and rows[k]["available"] is False, k
    for r in rows.values():
        assert r["severity"] in {"blocker", "warning", "info"}
        assert r["label_ko"] and r["description_ko"]
    assert {k for k, r in rows.items() if r["severity"] == "blocker"} == {
        "official_list_missing", "official_list_unconfirmed", "mock_data_present",
        "unverified_ownerships", "parcels_without_ownership",
        "buildings_without_ownership", "units_without_ownership"}
    assert rows["same_name_owners"]["severity"] == "info"
    assert rows["owners_without_ownerships"]["severity"] == "info"


def test_blocker_counts_match_the_provisional_rule(sclient, as_role, seeded, db_session):
    from app.services.consent_service import unverified_asset_count

    from app.services.data_checks import BLOCKER_KEYS, blocker_codes

    as_role()
    rows = _summary(sclient)
    # count-type blockers = the provisional rule's 소유권 미확인 total
    assert sum(rows[k]["count"] for k in BLOCKER_KEYS) == unverified_asset_count(db_session) == 4
    # data-level blockers (no official list) are reported separately, never as a count
    assert rows["official_list_missing"]["count"] == 1
    assert blocker_codes(db_session) == ["OFFICIAL_LIST_MISSING"]
    others = {k for k, r in rows.items() if r["severity"] == "blocker"} - set(BLOCKER_KEYS)
    assert others == {"official_list_missing", "official_list_unconfirmed", "mock_data_present"}


def test_conditional_checks_once_boundary_and_official_list_exist(sclient, as_role, seeded, db_session):
    d = District(name="신영동")
    db_session.add(d)
    db_session.flush()
    db_session.add(DistrictBoundary(district_id=d.id, geom=SQUARE, version=1, version_label="v1"))
    db_session.add(DistrictParcel(district_id=d.id, parcel_id=seeded["p_ok"].id))
    db_session.add(DistrictParcel(district_id=d.id, parcel_id=seeded["p_unv"].id))
    db_session.flush()
    as_role()
    rows = _summary(sclient)
    assert rows["parcels_without_geometry"]["count"] == 2  # p_ok, p_unv
    assert rows["parcels_outside_official_list"]["count"] == 1  # p_orphan
    assert rows["official_parcels_not_fetched"]["count"] == 1  # p_unv (IMPORT, no API data)
    lst = sclient.get(f"{S}/parcels_outside_official_list").json()
    assert [i["pnu"] for i in lst["items"]] == ["3" * 19]


def test_lists_rows_and_links(sclient, as_role, seeded):
    as_role("DATA_ENTRY")
    d = sclient.get(f"{S}/buildings_without_ownership").json()
    assert d["total"] == 1 and d["items"][0]["register_id"] == "R-LONELY"
    assert d["items"][0]["building_id"] == str(seeded["lonely"].id)
    d = sclient.get(f"{S}/units_without_ownership").json()
    assert d["total"] == 1
    assert d["items"][0]["unit_id"] == str(seeded["u2"].id) and d["items"][0]["ho"] == "102"
    assert d["items"][0]["building_label"] == "유닛빌라 (R-UNITS)"
    d = sclient.get(f"{S}/unverified_ownerships").json()
    item = d["items"][0]
    assert item["asset_type"] == "LAND" and "2" * 19 in item["asset_label"]
    assert item["owner_display_name"] == "동명이인" and item["share"] == "1/1"
    d = sclient.get(f"{S}/suggestion_differs_from_confirmed").json()
    assert d["items"][0]["register_id"] == "R-OWNED"
    assert d["items"][0]["suggested_type"] == "ROW_HOUSE" and d["items"][0]["housing_type"] == "MULTI_UNIT"
    d = sclient.get(f"{S}/housing_type_warnings").json()
    assert d["items"][0]["warnings"] == ["대장 용도와 이름 불일치"]
    d = sclient.get(f"{S}/import_batches_preview_pending").json()
    assert d["total"] == 1 and d["items"][0]["filename"] == "x.csv"
    d = sclient.get(f"{S}/owners_without_ownerships").json()
    assert [i["display_name"] for i in d["items"]] == ["소유없음"]


def test_same_name_owners_are_listed_not_merged(sclient, as_role, seeded):
    as_role()
    d = sclient.get(f"{S}/same_name_owners").json()
    assert d["total"] == 1
    g = d["items"][0]
    assert g["display_name"] == "동명이인" and g["owner_count"] == 2
    assert sorted(g["owner_ids"]) == sorted([str(seeded["a"].id), str(seeded["b"].id)])
    owners = sclient.get("/api/admin/people/owners", params={"q": "동명이인"}).json()
    assert owners["total"] == 2  # still two owners


def test_lists_paging_unknown_check_and_no_contact(sclient, as_role, seeded):
    as_role("ADMIN")  # contact-capable role, still no contact here
    for check in list(EXPECTED_ALWAYS) + list(CONDITIONAL):
        r = sclient.get(f"{S}/{check}")
        assert r.status_code == 200, (check, r.text)
        assert CONTACT not in r.text and "contact" not in r.text
    assert sclient.get(f"{S}/nope").status_code == 404
    two = sclient.get(f"{S}/owners_whereabouts_unknown", params={"page_size": 1, "page": 2}).json()
    assert two["total"] == 1 and two["items"] == []
    assert sclient.get(f"{S}/unclassified_buildings", params={"page_size": 999}).status_code == 422


@pytest.mark.parametrize("role", READ_ROLES)
def test_validation_role_gates(sclient, as_role, role):
    as_role(role)
    assert sclient.get(f"{S}/summary").status_code == 200
    assert sclient.get(f"{S}/unverified_ownerships").status_code == 200


def test_validation_requires_login(sclient):
    assert sclient.get(f"{S}/summary").status_code == 401
    assert sclient.get(f"{S}/unverified_ownerships").status_code == 401
