"""통합 동의율: 토지등소유자 = 토지 **또는** 건축물의 소유자 (도시정비법 제2조 제9호 가목), 한 집단.

건축물(딸린 대지는 따로 세지 않음) + 건물 없는 순수 토지를 한 모수로 합산하고, 한 사람이 건물과
토지를 함께 가져도 1인(시행령 제33조 제1항 제1호 다목). 법정 기준(제21조 제1항 제3호 30% / 제4호
과반수)과 위원회 목표는 모수(소유자 미지정 자산을 각 1단위로 센 최대 모수)에 대한 필요 동의 수로 낸다.

Fixture (편입 필지 목록 확정):
  X   호 101 (villa) + 순수 토지 free_a (대, 건물 없음)  -> 통합에서 1인
  Y   호 102
  호 103  소유자 미지정
  free_b  순수 토지 (대), 소유자 미지정
"""
import pytest

from app.engine.types import Intent
from app.models import AssetType
from tests import factories as f


@pytest.fixture
def world(db_session):
    db = db_session
    x = f.owner(db, "갑")
    y = f.owner(db, "을")
    free_a = f.parcel(db, "1111018200100010000", x, jimok="대")
    free_b = f.parcel(db, "1111018200100020000", jimok="대")
    vlot = f.parcel(db, "1111018200100050000", jimok="대")
    villa = f.building(db, "R-VILLA", vlot)
    u101 = f.unit(db, villa, "101")
    u102 = f.unit(db, villa, "102")
    f.unit(db, villa, "103")
    f.own(db, x, AssetType.UNIT, u101)
    f.own(db, y, AssetType.UNIT, u102)
    f.official_list(db, free_a, free_b, vlot)
    f.approve_policy_land(db)  # target 3/4, land 3/10 (TEST values)
    f.set_intent(db, x, Intent.AGREE, verified=True)
    f.set_intent(db, y, Intent.AGREE, verified=True)
    db.flush()
    return {"x": x, "y": y, "free_a": free_a, "free_b": free_b, "villa": villa, "vlot": vlot}


def _unified(db):
    snap = f.rebuild_and_recalc(db)
    return snap.result["unified_rate"], snap.result


def test_a_person_with_a_building_and_a_pure_lot_is_one(db_session, world):
    u, res = _unified(db_session)
    b, land = res["building_rate"], res["land_rate"]
    assert b["denominator"] == 2 and land["denominator"] == 1  # X counted once in each population
    assert u["denominator"] == 2                              # ... but ONE person in the unified one
    assert u["intent_agree"] == 2
    assert u["basis"] == "PERSON_UNIFIED"


def test_denominator_counts_unassigned_assets_as_one_unit_each(db_session, world):
    u, _ = _unified(db_session)
    # 호 103 (건물) + free_b (순수 토지)
    assert (u["unassigned_building"], u["unassigned_land"]) == (1, 1)
    assert u["unassigned_assets"] == 2
    assert u["denominator_all"] == 4
    assert u["rate_all"] == {"num": 1, "den": 2}


def test_lots_under_buildings_stay_out_by_default(db_session, world):
    """Default policy (land_include_building_lots off): the unified population is the building-less
    lots (변경 전 모수)."""
    db = db_session
    z = f.owner(db, "병")
    f.own(db, z, AssetType.LAND, world["vlot"])
    db.flush()
    u, _ = _unified(db)
    assert u["denominator"] == 2 and u["denominator_all"] == 4


def test_lots_under_buildings_enter_when_the_policy_counts_them(db_session, world):
    """land_include_building_lots: a person who owns only the 대지 under a building is a 토지등소유자,
    and land_count_each_coowner keeps co-owners of that lot (구분소유자) apart."""
    db = db_session
    z, w = f.owner(db, "병"), f.owner(db, "정")
    f.own(db, z, AssetType.LAND, world["vlot"])
    f.own(db, w, AssetType.LAND, world["vlot"])
    db.flush()
    f.approve_policy_land(db, version=2, building_lots=True)
    u, _ = _unified(db)
    assert u["denominator"] == 3          # X, Y, and one merged lot unit for 병+정 (co-owners merged by default)
    f.approve_policy_land(db, version=3, building_lots=True, each=True)
    u, _ = _unified(db)
    assert u["denominator"] == 4          # X, Y, 병, 정 each one


def test_targets_are_needed_counts_over_the_maximum_denominator(db_session, world):
    u, _ = _unified(db_session)
    t = {x["key"]: x for x in u["targets"]}
    # 30% of 4 -> 2 needed (제3호), already met by 2 agreements
    assert (t["LEGAL_30"]["needed"], t["LEGAL_30"]["additional_needed"]) == (2, 0)
    # strictly more than half of 4 -> 3 (제4호)
    assert t["LEGAL_MAJORITY"]["op"] == "GT"
    assert (t["LEGAL_MAJORITY"]["needed"], t["LEGAL_MAJORITY"]["additional_needed"]) == (3, 1)
    # policy (committee) final target 3/4 -> 3
    assert (t["COMMITTEE_FINAL"]["needed"], t["COMMITTEE_FINAL"]["additional_needed"]) == (3, 1)
    assert "COMMITTEE_INTERIM" not in t  # the policy has no interim target


def test_interim_target_comes_from_the_policy(db_session, world):
    from app.models import ConsentPolicy

    db = db_session
    row = db.query(ConsentPolicy).filter_by(version=1).one()
    row.interim_target_num, row.interim_target_den = 51, 100
    db.flush()
    u, _ = _unified(db)
    t = {x["key"]: x for x in u["targets"]}
    assert (t["COMMITTEE_INTERIM"]["num"], t["COMMITTEE_INTERIM"]["den"]) == (51, 100)
    assert t["COMMITTEE_INTERIM"]["needed"] == 3  # ceil(0.51 * 4)


def test_provisional_while_assets_are_unassigned(db_session, world):
    u, _ = _unified(db_session)
    assert u["provisional"] is True
    assert "UNVERIFIED_ASSETS" in u["reasons"]
    assert u["official_rate"] is None


def test_unified_changes_nothing_in_the_two_existing_rates(db_session, world):
    _, res = _unified(db_session)
    assert res["building_rate"]["denominator_all"] == 3  # 호 101, 102 + 미지정 103
    assert res["land_rate"]["unassigned_assets"] == 1   # free_b
