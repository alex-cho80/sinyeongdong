"""(Item S-4) The 건물 동의 대상 made explainable: the snapshot's ``building_rate.composition`` (admin
dashboard only) says which assets the population has and how they become ``denominator_all``.

Main fixture (no official list: every stored asset is in scope):
  빌라 V (lot pv): 호 101, 102 (H1 — one owner, two 호: 다물권자 1인), 103 (H2), 104 (no owner),
                  105 (Z, 소재불명 → excluded unit), 106 (C1 + C2 co-own: one unit, one asset)
  단독 D1 (pd1)   : S;   단독 D2 (pd2): no owner;   단독 D3 (pd3): H2 (H2 also owns 103)
expected: 호 6 + 단독 3 = 9 assets; unassigned 104 + D2 = 2 (1 호 + 1 building); owned 7;
          counted units H1, H2, S, C = 4; 105 not counted (소재불명) = 1; merged 9-2-1-4 = 2
          identity 9 − 1 − 2 = 6 = 4 + 2 = denominator_all
"""
import pytest
from sqlalchemy import select

from app.engine.types import OwnerKind
from app.models import AssetType, CalculationSnapshot, HousingType
from tests import factories as f


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}-comp@example.com", role=role))

    return _go


def _identity(b: dict) -> None:
    c = b["composition"]
    assert c["assets_total"] == c["units_total"] + c["standalone_total"]
    assert c["unassigned_units"] + c["unassigned_buildings"] == b["unassigned_assets"]
    assert c["owned_assets"] == c["assets_total"] - b["unassigned_assets"]
    assert c["owner_units"] == b["denominator"]
    assert c["merged_by_multi_owner"] is not None and c["merged_by_multi_owner"] >= 0
    assert (c["assets_total"] - c["not_counted_assets"] - c["merged_by_multi_owner"]
            == b["denominator_all"])


@pytest.fixture
def world(db_session):
    db = db_session
    h1, h2, s, c1, c2 = (f.owner(db, n) for n in ("호주1", "호주2", "단독주", "공유갑", "공유을"))
    z = f.owner(db, "소재불명", whereabouts_unknown=True)
    v = f.building(db, "R-V", f.parcel(db, "1111018200100300000", jimok="대"))
    u = {ho: f.unit(db, v, ho) for ho in ("101", "102", "103", "104", "105", "106")}
    f.own(db, h1, AssetType.UNIT, u["101"])
    f.own(db, h1, AssetType.UNIT, u["102"])
    f.own(db, h2, AssetType.UNIT, u["103"])
    f.own(db, z, AssetType.UNIT, u["105"])
    f.own(db, c1, AssetType.UNIT, u["106"])
    f.own(db, c2, AssetType.UNIT, u["106"])
    d = [f.building(db, f"R-D{i}", f.parcel(db, f"11110182001003{i}0000", jimok="대"),
                    housing_type=HousingType.DETACHED) for i in (1, 2, 3)]
    f.own(db, s, AssetType.BUILDING, d[0])
    f.own(db, h2, AssetType.BUILDING, d[2])
    snap = f.rebuild_and_recalc(db)
    db.commit()
    return snap.result


def test_composition_counts_and_identity(world):
    b = world["building_rate"]
    assert b["composition"] == {
        "units_total": 6, "standalone_total": 3, "assets_total": 9, "owned_assets": 7,
        "not_counted_assets": 1, "owner_units": 4, "merged_by_multi_owner": 2,
        "unassigned_units": 1, "unassigned_buildings": 1,
    }
    assert (b["denominator"], b["unassigned_assets"], b["denominator_all"]) == (4, 2, 6)
    _identity(b)


def test_plain_identity_without_exclusions(db_session):
    """No 소재불명 / no excluded owner: assets_total − merged_by_multi_owner = denominator_all."""
    db = db_session
    h, s = f.owner(db, "갑"), f.owner(db, "을")
    v = f.building(db, "R-W", f.parcel(db, "1111018200100400000", jimok="대"))
    a, b_, _c = f.unit(db, v, "201"), f.unit(db, v, "202"), f.unit(db, v, "203")
    f.own(db, h, AssetType.UNIT, a)
    f.own(db, h, AssetType.UNIT, b_)
    d = f.building(db, "R-E", f.parcel(db, "1111018200100410000", jimok="대"), housing_type=HousingType.DETACHED)
    f.own(db, h, AssetType.BUILDING, d)  # the same person: 3 assets -> 1 unit
    f.building(db, "R-F", f.parcel(db, "1111018200100420000", jimok="대"), housing_type=HousingType.DETACHED)
    e = f.building(db, "R-G", f.parcel(db, "1111018200100430000", jimok="대"), housing_type=HousingType.DETACHED)
    f.own(db, s, AssetType.BUILDING, e)
    b = f.rebuild_and_recalc(db).result["building_rate"]
    c = b["composition"]
    assert (c["units_total"], c["standalone_total"], c["assets_total"]) == (3, 3, 6)
    assert (c["owned_assets"], c["owner_units"], c["merged_by_multi_owner"], c["not_counted_assets"]) == (4, 2, 2, 0)
    assert (c["unassigned_units"], c["unassigned_buildings"]) == (1, 1)
    assert c["assets_total"] - c["merged_by_multi_owner"] == b["denominator_all"] == 4
    _identity(b)


def test_official_list_scopes_every_count(db_session):
    """Only assets on listed parcels count (same scope as the engine and unassigned_assets)."""
    db = db_session
    h = f.owner(db, "갑")
    pv = f.parcel(db, "1111018200100500000", jimok="대")
    v = f.building(db, "R-X", pv)
    f.own(db, h, AssetType.UNIT, f.unit(db, v, "101"))
    f.unit(db, v, "102")
    out = f.building(db, "R-OUT", f.parcel(db, "1111018200100510000", jimok="대"), housing_type=HousingType.DETACHED)
    f.own(db, h, AssetType.BUILDING, out)  # outside the list: no asset, no unit
    f.official_list(db, pv)
    b = f.rebuild_and_recalc(db).result["building_rate"]
    c = b["composition"]
    assert (c["units_total"], c["standalone_total"], c["assets_total"], c["owner_units"]) == (2, 0, 2, 1)
    assert c["merged_by_multi_owner"] == 0
    _identity(b)


def test_public_private_shared_unit_makes_merged_unknown_not_negative(db_session):
    """One 호 co-owned by a 재산관리청 and a private owner is two units over one asset: the net
    'merged' figure would be negative, so it is None (unknown), never a negative or a fake 0."""
    db = db_session
    p = f.owner(db, "갑")
    g = f.owner(db, "종로구", kind=OwnerKind.PUBLIC, agency="GU")
    u = f.unit(db, f.building(db, "R-Y", f.parcel(db, "1111018200100600000", jimok="대")), "101")
    f.own(db, p, AssetType.UNIT, u)
    f.own(db, g, AssetType.UNIT, u)
    b = f.rebuild_and_recalc(db).result["building_rate"]
    c = b["composition"]
    assert (c["assets_total"], c["owner_units"], b["denominator_all"]) == (1, 2, 2)
    assert c["merged_by_multi_owner"] is None


def test_nothing_at_all(db_session):
    c = f.rebuild_and_recalc(db_session).result["building_rate"]["composition"]
    assert c == {"units_total": 0, "standalone_total": 0, "assets_total": 0, "owned_assets": 0,
                 "not_counted_assets": 0, "owner_units": 0, "merged_by_multi_owner": 0,
                 "unassigned_units": 0, "unassigned_buildings": 0}


def test_admin_dashboard_exposes_it_and_the_public_summary_does_not(sclient, login_as, world):
    login_as()
    snap = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    c = snap["building_rate"]["composition"]
    assert c["assets_total"] == 9 and c["merged_by_multi_owner"] == 2
    assert snap["building_rate"]["denominator_all"] == 6
    assert snap["land_rate"]["composition"] is None  # BUILDING only
    pub = sclient.get("/api/public/summary").text
    for k in ("composition", "merged_by_multi_owner", "standalone_total", "owner_units"):
        assert k not in pub


def test_older_snapshot_without_composition_reads_as_unknown(sclient, login_as, db_session, world):
    snap = db_session.scalars(select(CalculationSnapshot)).all()[-1]
    res = dict(snap.result)
    res["building_rate"] = {k: v for k, v in res["building_rate"].items() if k != "composition"}
    snap.result = res
    db_session.commit()
    login_as()
    b = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]["building_rate"]
    assert b["composition"] is None
    assert b["denominator_all"] == 6
