from fractions import Fraction

import pytest

from app.engine.rates import ConsentInput, compute_rates, explain_unit
from app.engine.types import Intent, OwnerKind, Policy, VoterUnit

pytestmark = pytest.mark.provisional_policy


def policy(approved=True, ratio=Fraction(3, 4), op="GTE"):
    return Policy(
        version=0,
        approved=approved,
        target_ratio=ratio,
        target_op=op,
        joint_rep_threshold=Fraction(3, 4),
        area_requirement_applies=True,
    )


def unit(i, owners=1, excluded=False):
    return VoterUnit(
        voter_id=f"v{i}",
        owner_ids=tuple(f"o{i}_{k}" for k in range(owners)),
        asset_ids=(f"a{i}",),
        kind=OwnerKind.PRIVATE,
        excluded=excluded,
        reasons=(),
    )


def ci(i, intent=Intent.AGREE, verified=True, ratio=None):
    return ConsentInput(f"v{i}", intent, verified, None, ratio)


def units(n):
    return [unit(i) for i in range(n)]


@pytest.mark.provisional_policy
def test_zero_denominator_gives_none_not_zero():
    r = compute_rates([], [], policy(), 0)
    assert r.denominator == 0
    assert r.intent_rate is None
    assert r.official_rate is None
    assert r.additional_needed is None
    assert r.target_reached is None
    assert "ZERO_DENOMINATOR" in r.reasons


@pytest.mark.provisional_policy
def test_unverified_assets_make_official_rate_none_and_provisional():
    r = compute_rates(units(4), [ci(0), ci(1)], policy(), 1)
    assert r.official_rate is None
    assert r.provisional is True
    assert r.intent_rate == Fraction(1, 2)
    assert "UNVERIFIED_ASSETS" in r.reasons


@pytest.mark.provisional_policy
def test_unknown_and_pending_remain_in_denominator():
    cs = [ci(i) for i in range(4)]
    cs += [ci(i, Intent.PENDING) for i in range(4, 7)]
    cs += [ci(i, Intent.UNKNOWN) for i in range(7, 9)]  # v9 has no input
    r = compute_rates(units(10), cs, policy(), 0)
    assert r.denominator == 10
    assert r.intent_rate == Fraction(2, 5)


@pytest.mark.provisional_policy
def test_unapproved_policy_has_no_official_rate():
    r = compute_rates(units(4), [ci(0)], policy(approved=False), 0)
    assert r.official_rate is None
    assert r.provisional is True
    assert r.target_reached is None
    assert r.additional_needed is None
    assert r.intent_rate == Fraction(1, 4)
    assert "PROVISIONAL_POLICY_UNAPPROVED" in r.reasons


@pytest.mark.provisional_policy
def test_missing_target_ratio_is_unapproved():
    r = compute_rates(units(2), [ci(0)], policy(ratio=None), 0)
    assert r.official_rate is None and r.provisional is True


@pytest.mark.provisional_policy
def test_official_counts_only_verified_agree():
    cs = [ci(0), ci(1), ci(2)]
    cs += [ci(3, verified=False), ci(4, verified=False)]
    cs += [ci(5, intent=Intent.DISAGREE)]  # withdrawal = an ordinary intent change
    r = compute_rates(units(10), cs, policy(), 0)
    assert r.intent_agree == 5
    assert r.official_agree == 3
    assert r.official_rate == Fraction(3, 10)
    assert r.provisional is False


@pytest.mark.provisional_policy
def test_majority_means_more_than_half():
    p = policy(ratio=Fraction(1, 2), op="GT")
    r5 = compute_rates(units(10), [ci(i) for i in range(5)], p, 0)
    assert r5.target_reached is False and r5.additional_needed == 1
    r6 = compute_rates(units(10), [ci(i) for i in range(6)], p, 0)
    assert r6.target_reached is True and r6.additional_needed == 0


@pytest.mark.provisional_policy
def test_gte_policy_ceil():
    p = policy(ratio=Fraction(2, 3), op="GTE")
    r = compute_rates(units(10), [ci(i) for i in range(6)], p, 0)
    assert r.additional_needed == 1
    assert r.target_reached is False
    r7 = compute_rates(units(10), [ci(i) for i in range(7)], p, 0)
    assert r7.additional_needed == 0 and r7.target_reached is True


@pytest.mark.provisional_policy
def test_joint_unit_below_three_quarters_not_counted():
    us = [unit(0, owners=2), unit(1)]
    cs = [ci(0, ratio=Fraction(1, 2)), ci(1)]
    r = compute_rates(us, cs, policy(), 0)
    assert r.intent_agree == 1 and r.official_agree == 1
    assert "JOINT_BELOW_THRESHOLD" in explain_unit(us[0], cs[0], policy())


@pytest.mark.provisional_policy
def test_joint_unit_at_threshold_counts_and_none_does_not():
    us = [unit(0, owners=2), unit(1, owners=2)]
    cs = [ci(0, ratio=Fraction(3, 4)), ci(1, ratio=None)]
    r = compute_rates(us, cs, policy(), 0)
    assert r.official_agree == 1
    # no counts recorded: incomplete, not "below threshold" (pre-merge fix 3)
    assert explain_unit(us[1], cs[1], policy()) == ["JOINT_COUNTS_MISSING"]


# ---- pre-merge fix 3 / 6: incomplete joint consent is counted separately -------
def cj(i, agree, total, intent=Intent.AGREE, verified=True):
    return ConsentInput(f"v{i}", intent, verified, None, Fraction(agree, total), total)


@pytest.mark.provisional_policy
def test_agree_without_joint_counts_is_in_neither_rate_but_reported_separately():
    us = [unit(0, owners=3), unit(1), unit(2, owners=2)]
    cs = [ci(0, ratio=None), ci(1), cj(2, 1, 2)]
    r = compute_rates(us, cs, policy(), 0)
    assert r.intent_agree == 1 and r.official_agree == 1
    assert r.agree_incomplete_joint == 2
    assert r.incomplete_joint_by_reason == {
        "JOINT_COUNTS_MISSING": 1, "JOINT_COUNT_STALE": 0, "JOINT_BELOW_THRESHOLD": 1}


@pytest.mark.provisional_policy
def test_joint_total_not_matching_owner_count_is_stale_and_never_counts():
    # "1/1" entered on a 3-owner unit (R6): ratio 1 >= 3/4 but the total is wrong
    us = [unit(0, owners=3)]
    r = compute_rates(us, [cj(0, 1, 1)], policy(), 0)
    assert r.intent_agree == 0 and r.agree_incomplete_joint == 1
    assert r.incomplete_joint_by_reason["JOINT_COUNT_STALE"] == 1
    assert explain_unit(us[0], cj(0, 1, 1), policy()) == ["JOINT_COUNT_STALE"]
    # matching total: counted
    r = compute_rates(us, [cj(0, 3, 3)], policy(), 0)
    assert r.intent_agree == 1 and r.agree_incomplete_joint == 0
    assert explain_unit(us[0], cj(0, 3, 3), policy()) == ["INCLUDED"]


@pytest.mark.provisional_policy
def test_incomplete_joint_ignores_non_agree_and_excluded_units():
    us = [unit(0, owners=2), unit(1, owners=2, excluded=True)]
    cs = [ci(0, intent=Intent.PENDING, ratio=None), ci(1, ratio=None)]
    r = compute_rates(us, cs, policy(), 0)
    assert r.agree_incomplete_joint == 0


@pytest.mark.provisional_policy
def test_excluded_units_leave_denominator():
    us = [unit(0), unit(1, excluded=True), unit(2)]
    r = compute_rates(us, [ci(0), ci(1)], policy(), 0)
    assert r.denominator == 2
    assert r.intent_agree == 1
    assert r.intent_rate == Fraction(1, 2)


@pytest.mark.provisional_policy
def test_explain_unit_codes():
    p = policy()
    assert explain_unit(unit(0, excluded=True), None, p) == [
        "EXCLUDED_WHEREABOUTS_UNKNOWN"
    ]
    assert explain_unit(unit(0), ci(0), p) == ["INCLUDED"]
    # no WITHDRAWN code any more: withdrawal is an ordinary intent change (owner removed the rule)
    assert explain_unit(unit(0), ci(0, Intent.DISAGREE), p) == []
    assert explain_unit(unit(0), ci(0, verified=False), p) == [
        "INTENT_ONLY",
        "DOCUMENT_NOT_VERIFIED",
    ]
    assert explain_unit(unit(0), None, p) == []
    assert explain_unit(unit(0), ci(0, Intent.PENDING), p) == []
