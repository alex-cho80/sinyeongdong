import pytest

from app.engine.types import Owner, OwnerKind, Ownership, Policy
from app.engine.units import build_voter_units
from fractions import Fraction

pytestmark = pytest.mark.provisional_policy

POLICY = Policy(
    version=0,
    approved=False,
    target_ratio=Fraction(3, 4),
    target_op="GTE",
    joint_rep_threshold=Fraction(1, 2),
    area_requirement_applies=True,
)


def priv(oid, unknown=False):
    return Owner(oid, OwnerKind.PRIVATE, None, unknown)


def pub(oid, agency):
    return Owner(oid, OwnerKind.PUBLIC, agency, False)


@pytest.mark.provisional_policy
def test_sole_owner_of_many_assets_is_one_unit():
    units = build_voter_units(
        [priv("A")],
        [Ownership("A", "p1"), Ownership("A", "p2"), Ownership("A", "b1")],
        POLICY,
    )
    assert len(units) == 1
    assert units[0].asset_ids == ("b1", "p1", "p2")
    assert units[0].owner_ids == ("A",)
    assert "CO_OWNERSHIP_MERGED" not in units[0].reasons


@pytest.mark.provisional_policy
def test_same_name_different_owner_ids_are_separate_units():
    units = build_voter_units(
        [priv("A1"), priv("A2")],
        [Ownership("A1", "p1"), Ownership("A2", "p2")],
        POLICY,
    )
    assert len(units) == 2
    assert units[0].voter_id != units[1].voter_id


@pytest.mark.provisional_policy
def test_co_owners_of_one_asset_merge_into_one_unit():
    units = build_voter_units(
        [priv("B"), priv("A")],
        [Ownership("A", "p1"), Ownership("B", "p1")],
        POLICY,
    )
    assert len(units) == 1
    assert units[0].owner_ids == ("A", "B")
    assert "CO_OWNERSHIP_MERGED" in units[0].reasons


@pytest.mark.provisional_policy
def test_owners_connected_through_shared_assets_merge_transitively():
    units = build_voter_units(
        [priv("A"), priv("B"), priv("C")],
        [
            Ownership("A", "p1"),
            Ownership("B", "p1"),
            Ownership("B", "p2"),
            Ownership("C", "p2"),
        ],
        POLICY,
    )
    assert len(units) == 1
    assert units[0].owner_ids == ("A", "B", "C")


@pytest.mark.provisional_policy
def test_public_owners_group_by_agency():
    same = build_voter_units(
        [pub("G1", "AG1"), pub("G2", "AG1")],
        [Ownership("G1", "p1"), Ownership("G2", "p2")],
        POLICY,
    )
    assert len(same) == 1
    assert same[0].kind is OwnerKind.PUBLIC
    diff = build_voter_units(
        [pub("G1", "AG1"), pub("G2", "AG2")],
        [Ownership("G1", "p1"), Ownership("G2", "p2")],
        POLICY,
    )
    assert len(diff) == 2


@pytest.mark.provisional_policy
def test_whereabouts_unknown_owner_is_excluded_with_reason():
    units = build_voter_units(
        [priv("A", unknown=True)], [Ownership("A", "p1")], POLICY
    )
    assert len(units) == 1
    assert units[0].excluded is True
    assert "WHEREABOUTS_UNKNOWN" in units[0].reasons


@pytest.mark.provisional_policy
def test_public_owner_without_agency_raises():
    with pytest.raises(ValueError):
        build_voter_units([pub("G1", None)], [], POLICY)


@pytest.mark.provisional_policy
def test_unknown_owner_in_ownership_raises():
    with pytest.raises(ValueError):
        build_voter_units([priv("A")], [Ownership("X", "p1")], POLICY)


@pytest.mark.provisional_policy
def test_public_and_private_co_owners_stay_separate_units():
    units = build_voter_units(
        [priv("A"), pub("G1", "AG1")],
        [Ownership("A", "p1"), Ownership("G1", "p1")],
        POLICY,
    )
    assert len(units) == 2
    by_kind = {u.kind: u for u in units}
    assert by_kind[OwnerKind.PRIVATE].owner_ids == ("A",)
    assert by_kind[OwnerKind.PUBLIC].owner_ids == ("G1",)
    for u in units:
        assert "PUBLIC_PRIVATE_SHARED_ASSET" in u.reasons
        assert "CO_OWNERSHIP_MERGED" not in u.reasons


@pytest.mark.provisional_policy
def test_public_private_sharing_does_not_bridge_private_owners():
    units = build_voter_units(
        [priv("A"), priv("B"), pub("G1", "AG1")],
        [Ownership("A", "p1"), Ownership("G1", "p1"), Ownership("G1", "p2"), Ownership("B", "p2")],
        POLICY,
    )
    assert len(units) == 3


def test_owner_without_ownerships_creates_no_unit():
    assert build_voter_units([priv("A")], [], POLICY) == []
    units = build_voter_units([priv("A"), priv("B")], [Ownership("A", "p1")], POLICY)
    assert [u.owner_ids for u in units] == [("A",)]


def test_first_ownership_creates_the_unit_and_removing_the_last_one_drops_it():
    owners = [priv("A")]
    assert build_voter_units(owners, [], POLICY) == []
    one = build_voter_units(owners, [Ownership("A", "p1")], POLICY)
    assert len(one) == 1 and one[0].asset_ids == ("p1",)
    assert build_voter_units(owners, [], POLICY) == []


def test_public_owner_without_ownerships_creates_no_unit():
    assert build_voter_units([pub("G1", "AG")], [], POLICY) == []
    units = build_voter_units([pub("G1", "AG"), pub("G2", "AG")], [Ownership("G1", "p1")], POLICY)
    assert len(units) == 1 and units[0].owner_ids == ("G1",)


def test_ownerless_owner_does_not_change_other_units_or_ordering():
    own = [Ownership("A", "p1"), Ownership("C", "p2")]
    base = build_voter_units([priv("A"), priv("C")], own, POLICY)
    assert build_voter_units([priv("A"), priv("B"), priv("C")], own, POLICY) == base
