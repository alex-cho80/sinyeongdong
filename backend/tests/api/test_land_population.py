"""(0013) The 토지 동의율 population is the in-scope parcels WITHOUT a building (the '토지만 있는 필지'
list, any 지목); LAND ownerships of lots under buildings (대지권 of 호 owners, the lot of a 단독/근생
owner) never create a land unit unless the policy flag ``land_include_building_lots`` is set.

Fixture (all in the confirmed 편입 필지 list):
  free_a   지목 대, no building, owner A (PRIVATE, verified)
  free_b   지목 대, no building, NO owner                      -> 토지만 tab '미지정'
  road     지목 도로, no building, owner R (PUBLIC agency G1) -> counts (assigned), shown only with all_land
  road2    지목 도로, no building, NO owner                    -> no unit (like today)
  vlot     지목 대, under 빌라 (호 101 owned by H)             -> building lot
  hlot     지목 대, under 단독 (BUILDING owned by S)           -> building lot
"""
import pytest
from sqlalchemy import delete, select

from app.engine.types import Intent, OwnerKind
from app.models import AssetType, CalculationSnapshot, HousingType, Ownership
from app.services.land_share import add_land_shares
from tests import factories as f

H = "X-CSRF-Token"
TAB = "/api/admin/assets/land-only-parcels"
POL = "/api/admin/policies"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="SUPER_ADMIN", email=None):
        return full_login(make_user(email or f"{role.lower()}@example.com", role=role))

    return _go


@pytest.fixture
def lots(db_session):
    db = db_session
    a = f.owner(db, "토지갑")
    r = f.owner(db, "종로구(도로)", kind=OwnerKind.PUBLIC, agency="G1")
    h = f.owner(db, "빌라호주")
    s = f.owner(db, "단독주")
    free_a = f.parcel(db, "1111018200100010000", a, jimok="대")
    free_b = f.parcel(db, "1111018200100020000", jimok="대")
    road = f.parcel(db, "1111018200100030000", r, jimok="도로")
    road2 = f.parcel(db, "1111018200100040000", jimok="도로")
    vlot = f.parcel(db, "1111018200100050000", jimok="대")
    hlot = f.parcel(db, "1111018200100060000", jimok="대")
    villa = f.building(db, "R-VILLA", vlot)
    u101 = f.unit(db, villa, "101")
    f.own(db, h, AssetType.UNIT, u101)
    house = f.building(db, "R-HOUSE", hlot, housing_type=HousingType.DETACHED)
    f.own(db, s, AssetType.BUILDING, house)
    f.official_list(db, free_a, free_b, road, road2, vlot, hlot)
    f.approve_policy_land(db)  # land target 3/10 (a TEST value), flag default (false)
    f.rebuild_and_recalc(db)
    db.flush()
    return {"a": a, "r": r, "h": h, "s": s, "free_a": free_a, "free_b": free_b, "road": road,
            "road2": road2, "vlot": vlot, "hlot": hlot, "villa": villa, "house": house}


def _rates(db):
    snap = f.rebuild_and_recalc(db)
    return snap.result["building_rate"], snap.result["land_rate"], snap.result


def _land_parcels(db):
    """parcel ids held by the active 토지 units (asset keys LAND:<id>)."""
    out = set()
    for u in f.units_of(db, "LAND"):
        out |= {k.split(":", 1)[1] for k in u.asset_ids if k.startswith("LAND:")}
    return out


def _stable(rate):
    keys = ("denominator", "counts_by_result", "intent_agree", "official_agree", "provisional",
            "reasons", "target_reached", "additional_needed", "joint_units", "joint_partial")
    return {k: rate[k] for k in keys}


def test_land_population_is_buildingless_parcels_only(db_session, lots):
    b, land, res = _rates(db_session)
    # 토지: A (free_a) and the agency G1 (road); the unowned free_b / road2 create no unit
    assert land["denominator"] == 2 and land["land_basis"] == "BUILDINGLESS"
    assert _land_parcels(db_session) == {str(lots["free_a"].id), str(lots["road"].id)}
    # 건물: the 호 (H) and the 단독 (S)
    assert b["denominator"] == 2
    assert "land_basis" not in b


def test_building_lot_land_ownerships_change_neither_rate(db_session, lots):
    """대지권 for the 호 owner and the 단독 owner's lot (what the app creates, UNVERIFIED) — adding
    and removing them changes nothing in either rate while the flag is false."""
    db = db_session
    f.set_intent(db, lots["a"], Intent.AGREE, verified=True)
    f.set_intent(db, lots["h"], Intent.AGREE, verified=True)
    b0, l0, r0 = _rates(db)
    made = add_land_shares(db, None, lots["h"].id, lots["villa"].id)
    made += add_land_shares(db, None, lots["s"].id, lots["house"].id)
    assert len(made) == 2 and all(not m.verified for m in made)
    b1, l1, r1 = _rates(db)
    assert (_stable(b1), _stable(l1)) == (_stable(b0), _stable(l0))
    assert r1["unverified_breakdown"] == r0["unverified_breakdown"]
    assert _land_parcels(db) == {str(lots["free_a"].id), str(lots["road"].id)}
    db.execute(delete(Ownership).where(Ownership.id.in_([m.id for m in made])))
    db.flush()
    b2, l2, _ = _rates(db)
    assert (_stable(b2), _stable(l2)) == (_stable(b0), _stable(l0))


def test_flag_true_counts_the_owners_of_lots_under_buildings(db_session, lots):
    db = db_session
    add_land_shares(db, None, lots["h"].id, lots["villa"].id)
    add_land_shares(db, None, lots["s"].id, lots["house"].id)
    f.approve_policy_land(db, version=2, building_lots=True)
    _, land, _ = _rates(db)
    assert land["land_basis"] == "ALL_LOTS"
    assert land["denominator"] == 4  # A, agency G1, H (대지권 of vlot), S (hlot)
    assert _land_parcels(db) == {str(lots[k].id) for k in ("free_a", "road", "vlot", "hlot")}
    # the unverified placeholders now are calculation inputs again -> provisional
    assert "UNVERIFIED_ASSETS" in land["reasons"]


def test_tab_counts_match_the_land_rate_inputs(sclient, login_as, db_session, lots):
    """The 토지만 tab (all 지목) lists exactly the parcels the land rate is computed over: the
    parcels with an owner are those held by the land units, the unowned ones create none, and the
    tab's 동의 count equals the rate's AGREE units (one owner per parcel here)."""
    db = db_session
    f.set_intent(db, lots["a"], Intent.AGREE)
    f.set_intent(db, lots["r"], Intent.AGREE)
    add_land_shares(db, None, lots["h"].id, lots["villa"].id)  # must not appear anywhere
    _, land, _ = _rates(db)
    db.commit()
    login_as("ADMIN")
    tab = sclient.get(TAB, params={"all_land": "true", "page_size": 200}).json()
    assert tab["summary"] == {"parcels": 4, "owner_missing": 2, "agree": 2}
    listed = {i["id"] for i in tab["items"]}
    owned = {i["id"] for i in tab["items"] if i["owners"]}
    assert listed == {str(lots[k].id) for k in ("free_a", "free_b", "road", "road2")}
    assert owned == _land_parcels(db)
    assert land["denominator"] == len({i["consent"]["voter_id"] for i in tab["items"] if i["consent"]})
    assert land["counts_by_result"]["AGREE"] == tab["summary"]["agree"]
    # the tab's default view (지목 '대' only) is a display filter: free_a, free_b
    dae = sclient.get(TAB).json()["summary"]
    assert dae == {"parcels": 2, "owner_missing": 1, "agree": 1}
    # the explain / units endpoints agree with the read model
    units = sclient.get("/api/admin/consents", params={"population": "LAND"}).json()
    assert units["counts"]["LAND"] == land["denominator"]


def test_zero_land_denominator_is_unavailable_never_zero_percent(sclient, login_as, db_session):
    db = db_session
    o = f.owner(db, "호주")
    lot = f.parcel(db, "1111018200100090000", jimok="대")
    bld = f.building(db, "R-ONLY", lot)
    f.own(db, o, AssetType.UNIT, f.unit(db, bld, "201"))
    f.own(db, o, AssetType.LAND, lot, verified=False)  # 대지권 placeholder on the building lot
    f.official_list(db, lot)
    f.approve_policy_land(db)
    _, land, _ = _rates(db)
    db.commit()
    assert land["denominator"] == 0 and land["intent_rate"] is None
    assert "ZERO_DENOMINATOR" in land["reasons"]
    from app.api.public import reset_public_cache

    reset_public_cache()  # the public summary is cached across requests (and tests)
    pub = sclient.get("/api/public/summary").json()["land"]
    assert pub["status"] == "UNAVAILABLE" and pub["intent_rate"] is None
    assert pub["land_basis"] == "BUILDINGLESS"
    login_as("ADMIN")
    snap = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert snap["land_rate"]["land_basis"] == "BUILDINGLESS" and snap["land_rate"]["intent_rate"] is None
    assert "land_basis" not in snap["building_rate"]


def test_policy_flag_round_trips_and_approval_rebuilds(sclient, login_as, db_session, lots):
    db = db_session
    add_land_shares(db, None, lots["h"].id, lots["villa"].id)
    db.commit()
    csrf = login_as("SUPER_ADMIN")
    body = {"target_ratio": "3/4", "target_op": "GTE", "joint_rep_threshold": "3/4",
            "area_requirement_applies": False, "law_refs": ["시행령 제33조"],
            "land_target_ratio": "3/10", "land_target_op": "GTE"}
    r = sclient.put(POL, json={**body, "approved": False}, headers={H: csrf})
    assert r.status_code == 201 and r.json()["land_include_building_lots"] is False
    r = sclient.put(POL, json={**body, "approved": True, "land_include_building_lots": True},
                    headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["land_include_building_lots"] is True
    items = sclient.get(POL).json()["items"]
    assert [i["land_include_building_lots"] for i in items][:2] == [True, False]
    snap = db.scalars(select(CalculationSnapshot).order_by(
        CalculationSnapshot.created_at.desc())).first()
    assert snap.result["land_rate"]["land_basis"] == "ALL_LOTS"
    assert snap.result["policy"]["land_include_building_lots"] is True
    assert snap.result["land_rate"]["denominator"] == 3  # A, G1, H (대지권 of vlot)
    # a non-boolean is refused
    assert sclient.put(POL, json={**body, "land_include_building_lots": "maybe"},
                       headers={H: csrf}).status_code == 422
