"""(0017) The optional INTERIM (1차) 건물 target. ``target_ratio`` stays the FINAL (2차) target; the
interim one follows exactly the final target's rule: a verdict and a gap only for an OFFICIAL
result, never for a provisional one, never for the 토지 rate. Values are arbitrary TEST values."""
from dataclasses import replace
from fractions import Fraction

import pytest

from app.engine.rates import compute_rates
from app.engine.types import Population
from tests.engine.test_rates import ci, policy, units

pytestmark = pytest.mark.provisional_policy


def _p(interim=Fraction(1, 2), ratio=Fraction(4, 5), op="GTE", approved=True, land=None):
    base = policy(approved=approved, ratio=ratio, op=op, land=land)
    return replace(base, interim_target_ratio=interim)


def test_official_result_gets_both_verdicts():
    r = compute_rates(units(10), [ci(i) for i in range(6)], _p(), 0, population=Population.BUILDING)
    assert r.provisional is False
    assert r.interim_target_ratio == Fraction(1, 2)
    assert r.interim_target_reached is True and r.interim_additional_needed == 0
    assert r.target_reached is False and r.additional_needed == 2  # 8 of 10 for 4/5


def test_interim_uses_the_building_operator():
    # GT: 5 of 10 is not strictly above 1/2
    r = compute_rates(units(10), [ci(i) for i in range(5)], _p(op="GT"), 0)
    assert r.interim_target_reached is False and r.interim_additional_needed == 1
    r = compute_rates(units(10), [ci(i) for i in range(5)], _p(op="GTE"), 0)
    assert r.interim_target_reached is True and r.interim_additional_needed == 0


def test_provisional_result_never_gets_an_interim_verdict():
    r = compute_rates(units(10), [ci(i) for i in range(6)], _p(), 1)  # unverified asset
    assert r.provisional is True
    assert r.interim_target_ratio == Fraction(1, 2)  # the marker is still known
    assert r.interim_target_reached is None and r.interim_additional_needed is None
    r = compute_rates(units(10), [ci(i) for i in range(6)], _p(approved=False), 0)
    assert r.interim_target_reached is None and r.interim_additional_needed is None


def test_land_rate_never_carries_the_interim_target():
    r = compute_rates(units(10), [ci(i) for i in range(6)], _p(land=Fraction(1, 2)), 0,
                      population=Population.LAND)
    assert r.interim_target_ratio is None
    assert r.interim_target_reached is None and r.interim_additional_needed is None


def test_without_interim_nothing_changes():
    r = compute_rates(units(10), [ci(i) for i in range(6)], _p(interim=None), 0)
    assert r.interim_target_ratio is None and r.interim_target_reached is None
    assert r.target_reached is False and r.additional_needed == 2


def test_zero_denominator_has_no_interim_verdict():
    r = compute_rates([], [], _p(), 0)
    assert r.interim_target_reached is None and r.interim_additional_needed is None
