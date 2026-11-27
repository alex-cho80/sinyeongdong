"""(C) Per-세대 consent entry on the units list: each 호 shows its UNIT owners (or none) and,
once an owner exists and the unit is in the calculation, the consent row of the voter unit
it belongs to (same shape as /api/admin/consents rows, so the existing PUT is reused).
Listing never creates owners."""
import pytest
from sqlalchemy import func, select

from app.models import AssetType, BuildingParcel, Owner, Ownership
from app.security import crypto
from tests import factories as f
from tests.leaks import has_phone, has_token, json_keys

H = "X-CSRF-Token"
BASE = "/api/admin/assets"
C_LAND = "/api/admin/consents?population=LAND"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-uc@example.com", role=role)
        return full_login(made[role])

    return _go


@pytest.fixture
def world(db_session):
    p = f.parcel(db_session, "1111018600102140039")
    f.official_list(db_session, p)  # confirmed list: the unit is in the calculation
    b = f.building(db_session, "R-UC", p)
    u1, u2 = f.unit(db_session, b, "101"), f.unit(db_session, b, "102")
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    return b, u1, u2


@pytest.fixture
def building_lots(db_session, world):
    """(0013) The 대지권 of a 호 owner sits on a building lot, which by default is no 토지 동의율
    input. These tests are about the 대지권 mechanism itself, so they run with the policy switch on
    (owners of building lots counted); the default is covered in test_land_population.py."""
    f.approve_policy_land(db_session, building_lots=True)
    f.rebuild_and_recalc(db_session)
    db_session.commit()


def _units(sclient, b):
    r = sclient.get(f"{BASE}/buildings/{b.id}/units")
    assert r.status_code == 200, r.text
    return {i["ho"]: i for i in r.json()["items"]}


def test_unowned_units_show_no_owner_and_no_consent(sclient, login_as, world, db_session):
    b, _u1, _u2 = world
    login_as()
    n0 = db_session.scalar(select(func.count()).select_from(Owner))
    items = _units(sclient, b)
    assert items["101"]["owners"] == [] and items["101"]["consent"] is None
    assert db_session.scalar(select(func.count()).select_from(Owner)) == n0  # nothing fabricated


def test_assigning_an_owner_enables_consent_through_the_existing_put(sclient, login_as, world, building_lots):
    b, u1, _u2 = world
    csrf = login_as()
    o = sclient.post("/api/admin/people/owners",
                     json={"kind": "PRIVATE", "display_name": "김소유"}, headers={H: csrf}).json()
    r = sclient.post("/api/admin/people/ownerships",
                     json={"owner_id": o["id"], "asset_type": "UNIT", "asset_id": str(u1.id),
                           "verified": False}, headers={H: csrf})
    assert r.status_code == 201, r.text
    row = _units(sclient, b)["101"]
    assert row["owners"] == [{"owner_id": o["id"], "display_name": "김소유", "is_provisional": False, "kind": "PRIVATE"}]
    c = row["consent"]
    assert c["result"] == "UNKNOWN" and c["voter_id"].startswith("B-") and c["owner_count"] == 1
    (m,) = c["members"]
    assert m["owner_id"] == o["id"] and m["intent"] == "UNKNOWN"
    # (0012) the 호 owner also got an UNVERIFIED 대지권 share of the building's lot
    r = sclient.get(C_LAND)
    (land,) = r.json()["items"]
    assert [mm["owner_id"] for mm in land["members"]] == [o["id"]]
    r = sclient.put(f"/api/admin/consents/owners/{o['id']}",
                    json={"intent": "AGREE", "version": m["version"]}, headers={H: csrf})
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    # entered once, counted in both rates
    assert s["building_rate"]["intent_agree"] == 1 and s["land_rate"]["intent_agree"] == 1
    assert _units(sclient, b)["101"]["consent"]["result"] == "AGREE"
    assert _units(sclient, b)["102"]["consent"] is None


def test_several_ho_owners_are_several_building_units_and_one_land_unit(
    sclient, login_as, world, building_lots
):
    """User decision (d): the 호 owners of a 다세대 are the 대지권 holders of its lot — co-owners of
    that parcel -> ONE 토지 unit (공유 대표 rule), while each 호 stays its own 건물 unit."""
    b, u1, u2 = world
    csrf = login_as()
    ids = []
    for name, u in (("가소유", u1), ("나소유", u2)):
        o = sclient.post("/api/admin/people/owners",
                         json={"kind": "PRIVATE", "display_name": name}, headers={H: csrf}).json()
        r = sclient.post("/api/admin/people/ownerships",
                         json={"owner_id": o["id"], "asset_type": "UNIT", "asset_id": str(u.id),
                               "verified": True}, headers={H: csrf})
        assert r.status_code == 201, r.text
        ids.append(o["id"])
    r = sclient.get("/api/admin/consents")
    assert r.json()["counts"] == {"BUILDING": 2, "LAND": 1}
    (land,) = sclient.get(C_LAND).json()["items"]
    assert sorted(m["owner_id"] for m in land["members"]) == sorted(ids)
    assert land["threshold"] == "3/4"
    r = sclient.put(f"/api/admin/consents/owners/{ids[0]}", json={"intent": "AGREE", "version": 1},
                    headers={H: csrf})
    s = r.json()["summary"]
    assert s["building_rate"]["intent_agree"] == 1  # 1 of 2 호
    assert s["land_rate"]["intent_agree"] == 0      # 1 of 2 co-owners < 3/4
    r = sclient.put(f"/api/admin/consents/owners/{ids[1]}", json={"intent": "AGREE", "version": 1},
                    headers={H: csrf})
    s = r.json()["summary"]
    assert s["building_rate"]["intent_agree"] == 2 and s["land_rate"]["intent_agree"] == 1
    # the 대지권 shares are unverified: both rates stay 잠정
    assert s["land_rate"]["provisional"] and "UNVERIFIED_ASSETS" in s["land_rate"]["reasons"]


def test_land_share_is_not_duplicated_when_the_owner_already_holds_the_lot(
    sclient, login_as, world, db_session
):
    b, u1, _u2 = world
    csrf = login_as()
    o = f.owner(db_session, "땅주인")
    lot = db_session.scalars(select(BuildingParcel.parcel_id).where(
        BuildingParcel.building_id == b.id)).one()
    db_session.add(Ownership(owner_id=o.id, asset_type=AssetType.LAND, asset_id=lot,
                             share_num=1, share_den=1, verified=True))
    db_session.commit()
    r = sclient.post("/api/admin/people/ownerships",
                     json={"owner_id": str(o.id), "asset_type": "UNIT", "asset_id": str(u1.id),
                           "verified": True}, headers={H: csrf})
    assert r.status_code == 201, r.text
    lands = db_session.scalars(select(Ownership).where(
        Ownership.owner_id == o.id, Ownership.asset_type == AssetType.LAND)).all()
    assert len(lands) == 1 and lands[0].verified is True


def test_read_only_sees_owner_names_but_never_contact(sclient, login_as, world, db_session):
    b, u1, _u2 = world
    o = f.owner(db_session, "박소유", contact_encrypted=crypto.encrypt("010-1234-5678"))
    f.own(db_session, o, AssetType.UNIT, u1)
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    login_as("READ_ONLY")
    r = sclient.get(f"{BASE}/buildings/{b.id}/units")
    assert "contact" not in json_keys(r.json())
    assert not has_phone(r.text) and not has_token(r.text, "010-1234-5678")
    by_ho = {i["ho"]: i for i in r.json()["items"]}
    assert by_ho["101"]["owners"][0]["display_name"] == "박소유"


def test_owner_outside_the_calculation_has_no_consent_row(sclient, login_as, db_session):
    """A unit on a parcel outside the official list: the owner shows, consent does not."""
    p_in, p_out = f.parcel(db_session, "1" * 19), f.parcel(db_session, "2" * 19)
    f.official_list(db_session, p_in)
    b = f.building(db_session, "R-OUT", p_out)
    u = f.unit(db_session, b, "301")
    f.own(db_session, f.owner(db_session, "밖소유"), AssetType.UNIT, u)
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    login_as()
    row = _units(sclient, b)["301"]
    assert row["owners"][0]["display_name"] == "밖소유" and row["consent"] is None
