"""0012: two populations (건물 / 토지) from one owner graph. The clustering rules of
test_units.py (merging, PUBLIC per agency, whereabouts) are applied per population."""
from fractions import Fraction

import pytest

from app.engine.types import Owner, OwnerKind, Ownership, Policy, Population
from app.engine.units import build_population_units

pytestmark = pytest.mark.provisional_policy

POLICY = Policy(version=0, approved=False, target_ratio=Fraction(3, 4), target_op="GTE",
                joint_rep_threshold=Fraction(3, 4), area_requirement_applies=False)


def priv(oid, unknown=False):
    return Owner(oid, OwnerKind.PRIVATE, None, unknown)


def pub(oid, agency):
    return Owner(oid, OwnerKind.PUBLIC, agency, False)


def test_populations_split_by_asset_type_and_prefix_the_voter_id():
    pops = build_population_units(
        [priv("A"), priv("B")],
        [Ownership("A", "UNIT:u1"), Ownership("A", "LAND:p1"), Ownership("B", "BUILDING:b1")],
        POLICY,
    )
    assert sorted(u.owner_ids for u in pops[Population.BUILDING]) == [("A",), ("B",)]
    assert [u.owner_ids for u in pops[Population.LAND]] == [("A",)]
    assert all(u.voter_id.startswith("B-") for u in pops[Population.BUILDING])
    assert all(u.voter_id.startswith("L-") and u.population is Population.LAND
               for u in pops[Population.LAND])


def test_land_sharing_never_merges_building_units_and_vice_versa():
    owners = [priv("A"), priv("B")]
    # A and B co-own a 호 (building side) but hold different lots
    pops = build_population_units(
        owners, [Ownership("A", "UNIT:u1"), Ownership("B", "UNIT:u1"),
                 Ownership("A", "LAND:p1"), Ownership("B", "LAND:p2")], POLICY)
    assert len(pops[Population.BUILDING]) == 1 and len(pops[Population.LAND]) == 2


def test_public_per_agency_and_whereabouts_apply_per_population():
    owners = [pub("G1", "AG"), pub("G2", "AG"), priv("X", unknown=True), priv("Y")]
    pops = build_population_units(
        owners, [Ownership("G1", "LAND:p1"), Ownership("G2", "LAND:p2"),
                 Ownership("X", "LAND:p3"), Ownership("X", "BUILDING:b1"),
                 Ownership("Y", "BUILDING:b1")], POLICY)
    land = {u.owner_ids: u for u in pops[Population.LAND]}
    assert ("G1", "G2") in land  # one agency = one unit even across lots
    assert land[("X",)].excluded is True
    (bld,) = pops[Population.BUILDING]
    assert bld.owner_ids == ("X", "Y") and bld.excluded is False  # only partly unknown


def test_same_owners_give_the_same_ids_whatever_the_input_order():
    owners = [priv("A"), priv("B")]
    ows = [Ownership("A", "LAND:p1"), Ownership("B", "LAND:p1"), Ownership("A", "UNIT:u1")]
    one = build_population_units(owners, ows, POLICY)
    two = build_population_units(list(reversed(owners)), list(reversed(ows)), POLICY)
    assert one == two


def test_unknown_asset_type_is_rejected():
    with pytest.raises(ValueError):
        build_population_units([priv("A")], [Ownership("A", "p1")], POLICY)
