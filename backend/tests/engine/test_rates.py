"""Rate computation over per-OWNER consents (migration 0012). The pre-0012 tests keep their
intent; their inputs moved from one record per voter unit to one record per owner."""
import random
from fractions import Fraction

import pytest

from app.engine.rates import (
    OwnerConsentInput,
    compute_population_rates,
    compute_rates,
    derive_unit,
    explain_unit,
)
from app.engine.types import Intent, Owner, OwnerKind, Ownership, Policy, Population, VoterUnit
from app.engine.units import build_population_units

pytestmark = pytest.mark.provisional_policy


def policy(approved=True, ratio=Fraction(3, 4), op="GTE", land=None, land_op="GTE", each=False,
           joint=Fraction(3, 4)):
    return Policy(
        version=0,
        approved=approved,
        target_ratio=ratio,
        target_op=op,
        joint_rep_threshold=joint,
        area_requirement_applies=True,
        land_target_ratio=land,
        land_target_op=land_op,
        land_count_each_coowner=each,
    )


def unit(i, owners=1, excluded=False, kind=OwnerKind.PRIVATE):
    return VoterUnit(
        voter_id=f"v{i}",
        owner_ids=tuple(f"o{i}_{k}" for k in range(owners)),
        asset_ids=(f"a{i}",),
        kind=kind,
        excluded=excluded,
        reasons=(),
    )


def ci(i, intent=Intent.AGREE, verified=True, k=0):
    """Consent of owner k of unit i."""
    return OwnerConsentInput(f"o{i}_{k}", intent, verified, None)


def joint(i, *intents, verified=True):
    return [ci(i, it, verified, k) for k, it in enumerate(intents)]


def units(n):
    return [unit(i) for i in range(n)]


A, D, P, U = Intent.AGREE, Intent.DISAGREE, Intent.PENDING, Intent.UNKNOWN


# ---- pre-0012 behaviour, per-owner inputs ------------------------------------------------
def test_zero_denominator_gives_none_not_zero():
    r = compute_rates([], [], policy(), 0)
    assert r.denominator == 0
    assert r.intent_rate is None
    assert r.official_rate is None
    assert r.additional_needed is None
    assert r.target_reached is None
    assert "ZERO_DENOMINATOR" in r.reasons


def test_unverified_assets_make_official_rate_none_and_provisional():
    r = compute_rates(units(4), [ci(0), ci(1)], policy(), 1)
    assert r.official_rate is None
    assert r.provisional is True
    assert r.intent_rate == Fraction(1, 2)
    assert "UNVERIFIED_ASSETS" in r.reasons
    # never a verdict while provisional
    assert r.target_reached is None and r.additional_needed is None


def test_unknown_and_pending_remain_in_denominator():
    cs = [ci(i) for i in range(4)]
    cs += [ci(i, P) for i in range(4, 7)]
    cs += [ci(i, U) for i in range(7, 9)]  # o9 has no input
    r = compute_rates(units(10), cs, policy(), 0)
    assert r.denominator == 10
    assert r.intent_rate == Fraction(2, 5)
    assert r.counts == {"AGREE": 4, "DISAGREE": 0, "PENDING": 3, "UNKNOWN": 3}


def test_unapproved_policy_has_no_official_rate():
    r = compute_rates(units(4), [ci(0)], policy(approved=False), 0)
    assert r.official_rate is None
    assert r.provisional is True
    assert r.target_reached is None
    assert r.additional_needed is None
    assert r.intent_rate == Fraction(1, 4)
    assert "PROVISIONAL_POLICY_UNAPPROVED" in r.reasons


def test_missing_target_ratio_is_unapproved():
    r = compute_rates(units(2), [ci(0)], policy(ratio=None), 0)
    assert r.official_rate is None and r.provisional is True


def test_official_counts_only_verified_agree():
    cs = [ci(0), ci(1), ci(2)]
    cs += [ci(3, verified=False), ci(4, verified=False)]
    cs += [ci(5, intent=D)]  # withdrawal = an ordinary intent change
    r = compute_rates(units(10), cs, policy(), 0)
    assert r.intent_agree == 5
    assert r.official_agree == 3
    assert r.official_rate == Fraction(3, 10)
    assert r.provisional is False


def test_majority_means_more_than_half():
    p = policy(ratio=Fraction(1, 2), op="GT")
    r5 = compute_rates(units(10), [ci(i) for i in range(5)], p, 0)
    assert r5.target_reached is False and r5.additional_needed == 1
    r6 = compute_rates(units(10), [ci(i) for i in range(6)], p, 0)
    assert r6.target_reached is True and r6.additional_needed == 0


def test_gte_policy_ceil():
    p = policy(ratio=Fraction(2, 3), op="GTE")
    r = compute_rates(units(10), [ci(i) for i in range(6)], p, 0)
    assert r.additional_needed == 1
    assert r.target_reached is False
    r7 = compute_rates(units(10), [ci(i) for i in range(7)], p, 0)
    assert r7.additional_needed == 0 and r7.target_reached is True


def test_excluded_units_leave_denominator():
    us = [unit(0), unit(1, excluded=True), unit(2)]
    r = compute_rates(us, [ci(0), ci(1)], policy(), 0)
    assert r.denominator == 2
    assert r.intent_agree == 1
    assert r.intent_rate == Fraction(1, 2)
    assert r.excluded_units == 1


def test_explain_unit_codes():
    p = policy()

    def ex(u, cs):
        return explain_unit(u, derive_unit(u, {c.owner_id: c for c in cs}, p), p)

    assert explain_unit(unit(0, excluded=True), None, p) == ["EXCLUDED_WHEREABOUTS_UNKNOWN"]
    assert ex(unit(0), [ci(0)]) == ["INCLUDED"]
    # no WITHDRAWN code any more: withdrawal is an ordinary intent change
    assert ex(unit(0), [ci(0, D)]) == []
    assert ex(unit(0), [ci(0, verified=False)]) == ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"]
    assert ex(unit(0), []) == []
    assert ex(unit(0), [ci(0, P)]) == []
    # a joint unit with some agreement below the threshold
    assert ex(unit(1, owners=2), joint(1, A, U)) == ["JOINT_BELOW_THRESHOLD"]


# ---- joint (공유) units: the result is DERIVED from the members' intents -----------------
def test_joint_unit_below_three_quarters_not_counted():
    # 1 of 2 agree = 1/2 < 3/4; the other member is undecided -> not yet AGREE
    us = [unit(0, owners=2), unit(1)]
    r = compute_rates(us, joint(0, A, U) + [ci(1)], policy(), 0)
    assert r.intent_agree == 1 and r.official_agree == 1
    assert r.joint_units == 1 and r.joint_partial == 1


def test_joint_unit_at_threshold_counts_exact_fraction():
    # 3 of 4 = exactly 3/4 >= 3/4 (GTE on an exact Fraction, never a float)
    us = [unit(0, owners=4)]
    r = compute_rates(us, joint(0, A, A, A, U), policy(), 0)
    assert r.intent_agree == 1 and r.official_agree == 1 and r.counts["AGREE"] == 1
    # 2 of 3 = 0.666.. < 0.75
    us = [unit(1, owners=3)]
    r = compute_rates(us, joint(1, A, A, U), policy(), 0)
    assert r.intent_agree == 0 and r.counts["UNKNOWN"] == 1


@pytest.mark.parametrize("intents,expected", [
    ((A, A), A),
    ((A, U), U),            # still reachable (2/2 >= 3/4)
    ((A, P), P),            # reachable, someone is 보류 -> PENDING
    ((A, D), D),            # (1 + 0)/2 < 3/4: unreachable
    ((D, U), D),
    ((U, U), U),
    ((P, U), P),
    ((A, A, A, D), A),      # 3/4
    ((A, A, D, U), U),      # best case (2 + 1)/4 = 3/4 >= 3/4: still reachable
    ((A, D, D, U), D),      # best case 2/4 < 3/4
])
def test_derived_joint_result_table(intents, expected):
    u = unit(0, owners=len(intents))
    res = derive_unit(u, {c.owner_id: c for c in joint(0, *intents)}, policy())
    assert res.result is expected
    assert res.agree == intents.count(A) and res.total == len(intents)


def test_joint_threshold_comes_from_the_policy():
    u = unit(0, owners=3)
    cs = {c.owner_id: c for c in joint(0, A, A, U)}
    assert derive_unit(u, cs, policy(joint=Fraction(2, 3))).result is A
    assert derive_unit(u, cs, policy(joint=Fraction(3, 4))).result is U


def test_joint_official_needs_verified_documents_of_enough_members():
    # 4 owners all AGREE but only 2 verified documents: intent AGREE, official 2/4 < 3/4
    us = [unit(0, owners=4)]
    cs = joint(0, A, A, verified=True) + [ci(0, A, False, 2), ci(0, A, False, 3)]
    r = compute_rates(us, cs, policy(), 0)
    assert r.intent_agree == 1 and r.official_agree == 0
    assert explain_unit(us[0], r.unit_results[0], policy()) == ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"]
    cs[2] = ci(0, A, True, 2)  # 3 of 4 verified
    assert compute_rates(us, cs, policy(), 0).official_agree == 1


def test_public_agency_unit_with_several_records_needs_all_records():
    u = unit(0, owners=2, kind=OwnerKind.PUBLIC)
    assert derive_unit(u, {c.owner_id: c for c in joint(0, A, U)}, policy()).result is U
    assert derive_unit(u, {c.owner_id: c for c in joint(0, A, A)}, policy()).result is A
    assert derive_unit(u, {c.owner_id: c for c in joint(0, A, D)}, policy()).result is D


def test_four_cells_sum_to_denominator_and_mixed_is_never_collapsed():
    us = [unit(0), unit(1), unit(2), unit(3, owners=2), unit(4, excluded=True)]
    cs = [ci(0, A), ci(1, D), ci(2, P)] + joint(3, A, U)
    r = compute_rates(us, cs, policy(), 0)
    assert sum(r.counts.values()) == r.denominator == 4
    assert r.counts == {"AGREE": 1, "DISAGREE": 1, "PENDING": 1, "UNKNOWN": 1}


# ---- two populations ---------------------------------------------------------------------
def _graph():
    """5 호 owners co-owning one 대지 (lot L) + a 단독 owner holding house + lot."""
    owners = [Owner(f"h{i}", OwnerKind.PRIVATE, None, False) for i in range(5)]
    owners.append(Owner("d", OwnerKind.PRIVATE, None, False))
    ows = [Ownership(f"h{i}", f"UNIT:u{i}") for i in range(5)]
    ows += [Ownership(f"h{i}", "LAND:L") for i in range(5)]
    ows += [Ownership("d", "BUILDING:b1"), Ownership("d", "LAND:M")]
    return owners, ows


def test_building_population_is_not_merged_by_the_shared_lot():
    owners, ows = _graph()
    pops = build_population_units(owners, ows, policy())
    assert len(pops[Population.BUILDING]) == 6  # 5 호 + 1 단독
    assert len(pops[Population.LAND]) == 2  # the 대지 co-owners (1 unit) + the 단독 lot owner
    shared = [u for u in pops[Population.LAND] if len(u.owner_ids) == 5]
    assert shared and "CO_OWNERSHIP_MERGED" in shared[0].reasons


def test_one_owner_consent_counts_in_both_rates():
    owners, ows = _graph()
    p = policy(land=Fraction(3, 10))
    pops = build_population_units(owners, ows, p)
    cs = [OwnerConsentInput("d", A, True)]
    rates = compute_population_rates(pops, cs, p, 0)
    b, land = rates[Population.BUILDING], rates[Population.LAND]
    assert (b.intent_agree, b.denominator) == (1, 6)
    assert (land.intent_agree, land.denominator) == (1, 2)
    # 4 of the 5 호 owners agree: building +4, land unit 4/5 >= 3/4 -> AGREE
    cs += [OwnerConsentInput(f"h{i}", A, True) for i in range(4)]
    rates = compute_population_rates(pops, cs, p, 0)
    assert rates[Population.BUILDING].intent_agree == 5
    assert rates[Population.LAND].intent_agree == 2
    assert rates[Population.LAND].target_reached is True  # 2/2 >= 3/10


def test_land_switch_counts_each_coowner():
    owners, ows = _graph()
    p = policy(land=Fraction(3, 10), each=True)
    pops = build_population_units(owners, ows, p)
    assert len(pops[Population.LAND]) == 6
    assert all(len(u.owner_ids) == 1 for u in pops[Population.LAND])
    assert sum("CO_OWNER_COUNTED_SEPARATELY" in u.reasons for u in pops[Population.LAND]) == 5
    # the building side never changes with the switch
    assert len(pops[Population.BUILDING]) == 6


def test_land_target_missing_keeps_land_provisional_but_building_official():
    owners, ows = _graph()
    p = policy(land=None)
    rates = compute_population_rates(build_population_units(owners, ows, p),
                                     [OwnerConsentInput("d", A, True)], p, 0)
    assert rates[Population.BUILDING].provisional is False
    land = rates[Population.LAND]
    assert land.provisional is True and "LAND_TARGET_NOT_SET" in land.reasons
    assert land.official_rate is None and land.target_reached is None
    assert land.intent_rate == Fraction(1, 2)  # 의사 확인 기준 is still shown


def test_land_target_uses_its_own_operator():
    owners, ows = _graph()
    p = policy(land=Fraction(1, 2), land_op="GT")
    pops = build_population_units(owners, ows, p)
    r = compute_population_rates(pops, [OwnerConsentInput("d", A, True)], p, 0)[Population.LAND]
    assert r.target_ratio == Fraction(1, 2) and r.target_op == "GT"
    assert r.target_reached is False and r.additional_needed == 1  # 1/2 is not > 1/2


def test_blockers_apply_to_both_rates():
    owners, ows = _graph()
    p = policy(land=Fraction(3, 10))
    pops = build_population_units(owners, ows, p)
    rates = compute_population_rates(pops, [], p, 0, ["OFFICIAL_LIST_UNCONFIRMED"])
    for r in rates.values():
        assert r.provisional and "OFFICIAL_LIST_UNCONFIRMED" in r.reasons
        assert r.official_rate is None and r.target_reached is None


# ---- properties (seeded random, no extra dependency) -------------------------------------
def test_property_cells_sum_and_official_le_intent():
    rng = random.Random(12)
    for _ in range(300):
        us = [unit(i, owners=rng.randint(1, 5), excluded=rng.random() < 0.1)
              for i in range(rng.randint(0, 12))]
        cs = [ci(i, rng.choice(list(Intent)), rng.random() < 0.6, k)
              for u in us for i in [int(u.voter_id[1:])] for k in range(len(u.owner_ids))
              if rng.random() < 0.85]
        r = compute_rates(us, cs, policy(), 0)
        assert sum(r.counts.values()) == r.denominator
        assert 0 <= r.official_agree <= r.intent_agree == r.counts["AGREE"]
        assert r.joint_partial <= r.joint_units <= r.denominator
        if r.denominator:
            assert r.intent_rate == Fraction(r.intent_agree, r.denominator)
        else:
            assert r.intent_rate is None


def test_property_more_agreement_never_lowers_the_result():
    """Turning one member's intent into AGREE never removes an AGREE unit (monotone)."""
    rng = random.Random(5)
    for _ in range(300):
        n = rng.randint(1, 6)
        u = unit(0, owners=n)
        intents = [rng.choice(list(Intent)) for _ in range(n)]
        before = derive_unit(u, {c.owner_id: c for c in joint(0, *intents)}, policy())
        k = rng.randrange(n)
        intents[k] = A
        after = derive_unit(u, {c.owner_id: c for c in joint(0, *intents)}, policy())
        if before.result is A:
            assert after.result is A
        assert after.agree >= before.agree
