"""(L) 단독·건물 소유자/동의: in-scope buildings WITHOUT a 호 list (단독·다가구·근생 …) and parcels with no
building ('토지만 있는 필지') get the same owner + consent flow as the 세대 list (F/G).

- lists: cross-building, filters (소유자 상태, 동의 상태, 용도, 지번 search), counts, names only (no contact)
- a provisional owner from a BUILDING row gets the BUILDING ownership AND a LAND ownership on each of
  the building's in-scope parcels that has NO owner yet (house + lot = ONE voter unit); a lot that
  already has an owner is untouched (its owner is offered as 'same owner as the lot')
- 409 when the building/parcel already has an owner, or when the building has a 호 list (호 flow),
  or the parcel has a building (building flow); ADMIN-only bulk; replace re-creates the consent target;
  a provisional owner never makes a rate OFFICIAL
"""
import pytest
from sqlalchemy import func, select

from app.models import AssetType, AuditLog, ConsentHistory, Owner, Ownership, VoterUnitRow
from app.services import consent_service as svc
from tests import factories as f
from tests.leaks import has_phone

H = "X-CSRF-Token"
A = "/api/admin/assets"
SY = "1111018600"


def pnu(main, sub=0):
    return f"{SY}1{main:04d}{sub:04d}"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-sa@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def world(db_session):
    db = db_session
    p1 = f.parcel(db, pnu(213, 3), address="서울특별시 종로구 신영동 213-3", jimok="대")
    x = f.owner(db, "김기존")  # already owns the lot p2
    p2 = f.parcel(db, pnu(213, 4), x, address="서울특별시 종로구 신영동 213-4", jimok="대")
    road = f.parcel(db, pnu(900), address="서울특별시 종로구 신영동 900", jimok="도로")
    bare = f.parcel(db, pnu(214, 9), address="서울특별시 종로구 신영동 214-9", jimok="대")
    p5 = f.parcel(db, pnu(215), address="서울특별시 종로구 신영동 215", jimok="대")
    f.official_list(db, p1, p2, road, bare, p5)
    house = f.building(db, "R-HOUSE", p1, main_use_name="단독주택", household_count=0, dwelling_count=1)
    shop = f.building(db, "R-SHOP", p2, name="가상상회", main_use_name="제2종근린생활시설")
    apt = f.building(db, "R-APT", p5, name="가빌라", main_use_name="공동주택")
    f.unit(db, apt, "101")
    f.rebuild_and_recalc(db)
    db.commit()
    return {"p1": p1, "p2": p2, "road": road, "bare": bare, "house": house, "shop": shop, "apt": apt, "x": x, "p5": p5}


def _list(sclient, url, **params):
    r = sclient.get(url, params={"page_size": 200, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _units(db):
    return db.scalar(select(func.count()).select_from(VoterUnitRow).where(VoterUnitRow.active.is_(True)))


def test_buildings_without_a_ho_list_with_filters_counts_and_lot_owners(sclient, login_as, world):
    login_as("READ_ONLY")
    body = _list(sclient, f"{A}/standalone-buildings")
    regs = sorted(i["register_id"] for i in body["items"])
    assert regs == ["R-HOUSE", "R-SHOP"]  # the apartment with a 호 list is not here
    assert body["summary"] == {"buildings": 2, "owner_missing": 2, "agree": 0}
    shop = next(i for i in body["items"] if i["register_id"] == "R-SHOP")
    assert [o["display_name"] for o in shop["lot_owners"]] == ["김기존"]  # 'same owner as the lot'
    house = next(i for i in body["items"] if i["register_id"] == "R-HOUSE")
    assert (house["main_use_name"], house["household_count"], house["dwelling_count"]) == ("단독주택", 0, 1)
    assert house["parcel_address"].endswith("213-3") and house["owners"] == [] and house["consent"] is None
    assert [i["register_id"] for i in _list(sclient, f"{A}/standalone-buildings", use="단독")["items"]] == ["R-HOUSE"]
    assert [i["register_id"] for i in _list(sclient, f"{A}/standalone-buildings", q="213-3")["items"]] == ["R-HOUSE"]
    assert "contact" not in str(body) and not has_phone(str(body))


def test_land_only_parcels_default_to_jimok_dae_with_a_toggle(sclient, login_as, world, db_session):
    world["road"].parcel_ownership_class = "LOCAL_GOV"
    world["road"].parcel_owner_ref_at = func.now()
    world["road"].parcel_owner_ref_source = "API_VWORLD_CNRDLN"
    db_session.commit()
    login_as("READ_ONLY")
    body = _list(sclient, f"{A}/land-only-parcels")
    assert [i["pnu"] for i in body["items"]] == [pnu(214, 9)]  # roads hidden by default
    assert body["summary"] == {"parcels": 1, "owner_missing": 1, "agree": 0}
    allp = _list(sclient, f"{A}/land-only-parcels", all_land="true")
    road = next(i for i in allp["items"] if i["pnu"] == pnu(900))
    assert road["jimok"] == "도로" and road["parcel_ownership_class"] == "LOCAL_GOV"


def test_provisional_owner_from_a_building_owns_house_and_free_lot_lot_not_in_land_rate(sclient, login_as, world, db_session):
    csrf = login_as("DATA_ENTRY")
    before = _units(db_session)
    r = sclient.post(f"{A}/buildings/{world['house'].id}/provisional-owner", headers={H: csrf})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["display_name"] == "신영동 213-3 소유자(미확인)" and body["lots_added"] == 1
    c = body["consent"]
    assert c["result"] == "UNKNOWN" and c["owner_count"] == 1 and c["population"] == "BUILDING"
    # (0013) one 건물 unit (the house); the lot is kept (unverified LAND ownership, needed if the
    # policy switch is ever turned on) but a lot under a building forms no 토지 unit by default
    assert _units(db_session) == before + 1
    row = db_session.scalar(select(VoterUnitRow).where(VoterUnitRow.voter_id == c["voter_id"]))
    assert [k.split(":")[0] for k in row.asset_ids] == ["BUILDING"]
    owns = db_session.scalars(select(Ownership).where(Ownership.owner_id == body["owner_id"])).all()
    assert {(o.asset_type, o.verified) for o in owns} == {(AssetType.BUILDING, False), (AssetType.LAND, False)}
    (m,) = c["members"]
    r = sclient.put(f"/api/admin/consents/owners/{m['owner_id']}", json={"intent": "AGREE", "version": m["version"]}, headers={H: csrf})
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert s["building_rate"]["intent_agree"] == 1 and s["land_rate"]["intent_agree"] == 0
    item = next(i for i in _list(sclient, f"{A}/standalone-buildings")["items"] if i["id"] == str(world["house"].id))
    assert item["consent"]["result"] == "AGREE"
    assert item["land_consents"] == []  # its lot is no 토지 unit (building lot)
    # with the switch (owners of building lots counted) the same one consent counts in both rates
    from app.models import ConsentPolicy

    newest = db_session.scalar(select(func.max(ConsentPolicy.version))) or 0
    f.approve_policy_land(db_session, version=newest + 1, building_lots=True)
    s = f.rebuild_and_recalc(db_session).result
    assert s["building_rate"]["intent_agree"] == 1 and s["land_rate"]["intent_agree"] == 1
    a = db_session.scalar(select(AuditLog).where(AuditLog.action == "owner.create_provisional"))
    assert a.detail["building_id"] == str(world["house"].id) and "213" not in str(a.detail)


def test_an_owned_lot_is_untouched_and_the_building_owner_is_separate(sclient, login_as, world, db_session):
    csrf = login_as()
    before = _units(db_session)
    body = sclient.post(f"{A}/buildings/{world['shop'].id}/provisional-owner", headers={H: csrf}).json()
    assert body["display_name"] == "가상상회 소유자(미확인)" and body["lots_added"] == 0
    land = db_session.scalars(select(Ownership).where(Ownership.asset_type == AssetType.LAND,
                                                      Ownership.asset_id == world["p2"].id)).all()
    assert [o.owner_id for o in land] == [world["x"].id]
    assert _units(db_session) == before + 1  # the stand-in owns only the building


def test_rbac_csrf_409_and_404(sclient, login_as, world):
    for role in ("READ_ONLY", "CONSENT_REVIEWER"):
        csrf = login_as(role)
        assert sclient.post(f"{A}/buildings/{world['house'].id}/provisional-owner", headers={H: csrf}).status_code == 403
    csrf = login_as()
    assert sclient.post(f"{A}/buildings/{world['house'].id}/provisional-owner").status_code == 403  # CSRF
    assert sclient.post(f"{A}/buildings/{world['house'].id}/provisional-owner", headers={H: csrf}).status_code == 201
    r = sclient.post(f"{A}/buildings/{world['house'].id}/provisional-owner", headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "building_has_owner"
    r = sclient.post(f"{A}/buildings/{world['apt'].id}/provisional-owner", headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "building_has_units"
    r = sclient.post(f"{A}/parcels/{world['p1'].id}/provisional-owner", headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "parcel_has_building"
    assert sclient.post(f"{A}/buildings/00000000-0000-0000-0000-000000000000/provisional-owner",
                        headers={H: csrf}).status_code == 404


def test_land_only_parcel_provisional_owner(sclient, login_as, world, db_session):
    csrf = login_as()
    before = _units(db_session)
    r = sclient.post(f"{A}/parcels/{world['bare'].id}/provisional-owner", headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["display_name"] == "신영동 214-9 소유자(미확인)"
    assert _units(db_session) == before + 1
    r = sclient.post(f"{A}/parcels/{world['bare'].id}/provisional-owner", headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "parcel_has_owner"


def test_bulk_is_admin_only(sclient, login_as, world, db_session):
    url = f"{A}/buildings/provisional-owners"
    ids = [str(world["house"].id), str(world["shop"].id), str(world["apt"].id)]
    csrf = login_as("DATA_ENTRY")
    assert sclient.post(url, json={"building_ids": ids}, headers={H: csrf}).status_code == 403
    csrf = login_as()
    r = sclient.post(url, json={"building_ids": ids}, headers={H: csrf})
    assert r.status_code == 200 and r.json() == {"created": 2, "skipped": 1}


def test_replace_moves_building_and_lot_to_the_real_owner(sclient, login_as, world, db_session):
    csrf = login_as()
    body = sclient.post(f"{A}/buildings/{world['house'].id}/provisional-owner", headers={H: csrf}).json()
    old = body["consent"]
    (m,) = old["members"]
    sclient.put(f"/api/admin/consents/owners/{m['owner_id']}", json={"intent": "AGREE", "version": m["version"]}, headers={H: csrf})
    real = sclient.post("/api/admin/people/owners", json={"kind": "PRIVATE", "display_name": "박실명"}, headers={H: csrf}).json()
    r = sclient.post(f"{A}/buildings/{world['house'].id}/replace-provisional-owner",
                     json={"owner_id": real["id"], "verified": False}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["consent_reentry_required"] is True and r.json()["consent"]["voter_id"] != old["voter_id"]
    assert r.json()["old_owner_id"] == m["owner_id"]
    # the stand-in's consent is closed in the history (owner_id kept), never moved to the real owner
    hist = db_session.scalars(select(ConsentHistory).where(ConsentHistory.owner_id == m["owner_id"])
                              .order_by(ConsentHistory.created_at, ConsentHistory.id)).all()
    assert hist[-1].after["removed"] is True and hist[-1].after["replaced_by_owner"] == real["id"]
    assert r.json()["consent"]["members"][0]["intent"] == "UNKNOWN"
    owns = db_session.scalars(select(Ownership).where(Ownership.owner_id == real["id"])).all()
    assert sorted(o.asset_type.value for o in owns) == ["BUILDING", "LAND"]
    assert db_session.scalar(select(Owner).where(Owner.display_name == body["display_name"])) is None


def test_dashboard_work_counts_buildings_and_land_without_owner(sclient, login_as, world):
    login_as("READ_ONLY")
    w = sclient.get("/api/admin/dashboard").json()["work"]
    assert w["buildings_without_owner"] == 2 and w["land_only_without_owner"] == 1


def test_building_provisional_owner_never_official(db_session, world):
    """Every other asset owned and verified + an approved policy -> official-capable; the house's
    stand-in (unverified BUILDING + LAND) keeps the result provisional (UNVERIFIED_ASSETS)."""
    from app.models import BuildingUnit

    db = db_session
    y = f.owner(db, "을")
    for key in ("road", "bare", "p5"):
        f.own(db, y, AssetType.LAND, world[key])
    f.own(db, y, AssetType.BUILDING, world["shop"])
    f.own(db, y, AssetType.UNIT, db.scalar(select(BuildingUnit).where(BuildingUnit.building_id == world["apt"].id)))
    f.own(db, y, AssetType.LAND, world["p1"])
    f.own(db, y, AssetType.BUILDING, world["house"])
    f.approve_policy_land(db, target=(1, 2), land=(1, 2))  # both rates official-capable
    svc.rebuild_voter_units(db)
    f.agree_all_verified(db)
    base = svc.recalculate(db).result
    assert base["provisional"] is False, (base.get("reasons"), base.get("blockers"))  # official-capable
    # the house's owner is replaced by a stand-in (as the 단독 flow would create it)
    db.execute(Ownership.__table__.delete().where(Ownership.asset_id == world["house"].id))
    stand_in = f.owner(db, "신영동 213-3 소유자(미확인)", is_provisional=True)
    f.own(db, stand_in, AssetType.BUILDING, world["house"], verified=False)
    svc.rebuild_voter_units(db)
    f.agree_all_verified(db)
    r = svc.recalculate(db).result
    assert r["provisional"] is True and "UNVERIFIED_ASSETS" in r["reasons"]
