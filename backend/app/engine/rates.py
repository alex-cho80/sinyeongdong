"""Consent rate computation (pure: Fractions only, no floats, no DB/web imports).

Since migration 0012 the consent primitive is the OWNER (``OwnerConsentInput``: one entry per
person, counted in every population the person belongs to). A voter unit's result is DERIVED
from its members' owner-level intents (``derive_unit``), and each population (BUILDING /
LAND) gets its own ``RateResult`` (``compute_rates``).

Derivation (provisional rule v0, 행정기관 확인 필요 — docs/09 §3):
  n = members of the unit (persons), a = members AGREE, r = members UNKNOWN or PENDING,
  t = the unit's threshold: 1 for a single owner; the policy ``joint_rep_threshold`` (today
  3/4) for a PRIVATE multi-owner (공유) unit; 1 for a PUBLIC unit holding several owner
  records of one 재산관리청 (those records are the same agency: all must agree).
  - AGREE    iff a/n >= t                     (exact Fraction comparison)
  - DISAGREE iff (a + r)/n < t                (cannot be reached even if every undecided
                                               member agrees)
  - else PENDING if any member is PENDING, otherwise UNKNOWN.
  The OFFICIAL numerator uses the same rule over the members whose AGREE carries a VERIFIED
  document (v/n >= t): an unverified document never reaches the official rate.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction

from app.engine.types import Intent, OwnerKind, Policy, Population, VoterUnit


@dataclass(frozen=True)
class OwnerConsentInput:
    owner_id: str
    intent: Intent
    document_verified: bool
    agreed_on: date | None = None


@dataclass(frozen=True)
class UnitResult:
    voter_id: str
    result: Intent  # derived unit result (never MIXED: one of the four intents)
    total: int  # members (persons)
    agree: int
    disagree: int
    pending: int
    unknown: int
    verified_agree: int  # AGREE members with a verified document
    threshold: Fraction
    official: bool  # counts in the official numerator (verified_agree / total >= threshold)
    excluded: bool

    @property
    def joint(self) -> bool:
        return self.total > 1

    @property
    def partial(self) -> bool:
        """A multi-owner unit with at least one AGREE member whose result is not AGREE."""
        return self.joint and self.agree > 0 and self.result is not Intent.AGREE


@dataclass(frozen=True)
class RateResult:
    denominator: int  # number of non-excluded voter units (0 allowed)
    intent_agree: int
    intent_rate: Fraction | None
    official_agree: int
    official_rate: Fraction | None
    provisional: bool
    target_reached: bool | None
    additional_needed: int | None
    reasons: tuple[str, ...]
    population: Population | None = None
    # derived results of the non-excluded units: {AGREE, DISAGREE, PENDING, UNKNOWN} -> n;
    # the four cells always sum to the denominator
    counts: dict[str, int] = field(default_factory=dict)
    target_ratio: Fraction | None = None
    target_op: str | None = None
    joint_units: int = 0  # non-excluded multi-owner units
    joint_partial: int = 0  # ... of which some member agreed but the unit result is not AGREE
    excluded_units: int = 0
    unit_results: tuple[UnitResult, ...] = ()
    # (0017) BUILDING only: the policy's interim (1차) target and its verdict, under exactly the
    # rule of the final target (verdict / gap only for an OFFICIAL result); None otherwise
    interim_target_ratio: Fraction | None = None
    interim_target_reached: bool | None = None
    interim_additional_needed: int | None = None


PROVISIONAL_POLICY_UNAPPROVED = "PROVISIONAL_POLICY_UNAPPROVED"
LAND_TARGET_NOT_SET = "LAND_TARGET_NOT_SET"
JOINT_BELOW_THRESHOLD = "JOINT_BELOW_THRESHOLD"


def unit_threshold(unit: VoterUnit, policy: Policy) -> Fraction:
    if len(unit.owner_ids) <= 1:
        return Fraction(1)
    if unit.kind is OwnerKind.PUBLIC:
        return Fraction(1)
    return policy.joint_rep_threshold


def derive_unit(
    unit: VoterUnit, consents: Mapping[str, OwnerConsentInput], policy: Policy
) -> UnitResult:
    """The unit's result from its members' owner-level intents (module docstring)."""
    n = len(unit.owner_ids)
    if n == 0:
        raise ValueError(f"unit {unit.voter_id!r} has no owners")
    tally = {i: 0 for i in Intent}
    verified = 0
    for o in unit.owner_ids:
        c = consents.get(o)
        intent = c.intent if c is not None else Intent.UNKNOWN
        tally[intent] += 1
        if intent is Intent.AGREE and c is not None and c.document_verified:
            verified += 1
    t = unit_threshold(unit, policy)
    a = tally[Intent.AGREE]
    undecided = tally[Intent.UNKNOWN] + tally[Intent.PENDING]
    if Fraction(a, n) >= t:
        result = Intent.AGREE
    elif Fraction(a + undecided, n) < t:
        result = Intent.DISAGREE
    elif tally[Intent.PENDING] > 0:
        result = Intent.PENDING
    else:
        result = Intent.UNKNOWN
    return UnitResult(
        voter_id=unit.voter_id, result=result, total=n, agree=a,
        disagree=tally[Intent.DISAGREE], pending=tally[Intent.PENDING],
        unknown=tally[Intent.UNKNOWN], verified_agree=verified, threshold=t,
        official=Fraction(verified, n) >= t, excluded=unit.excluded,
    )


def explain_unit(unit: VoterUnit, res: UnitResult | None, policy: Policy) -> list[str]:
    if unit.excluded:
        return ["EXCLUDED_WHEREABOUTS_UNKNOWN"]
    if res is None:
        return []
    if res.result is not Intent.AGREE:
        return [JOINT_BELOW_THRESHOLD] if res.partial else []
    if not res.official:
        return ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"]
    return ["INCLUDED"]


def population_target(policy: Policy, population: Population | None) -> tuple[Fraction | None, str]:
    if population is Population.LAND:
        return policy.land_target_ratio, policy.land_target_op
    return policy.target_ratio, policy.target_op


def _additional(target: Fraction, op: str, den: int, official_agree: int) -> int:
    """Units still needed to meet ``target`` (GT = strictly above, GTE = at least)."""
    needed = math.floor(target * den) + 1 if op == "GT" else math.ceil(target * den)
    return max(0, needed - official_agree)


def compute_rates(
    units: Sequence[VoterUnit],
    consents: Sequence[OwnerConsentInput] | Mapping[str, OwnerConsentInput],
    policy: Policy,
    unverified_asset_count: int,
    blockers: Sequence[str] = (),
    population: Population | None = None,
) -> RateResult:
    """One population's rate. ``population`` picks the target (LAND -> the land target,
    otherwise the building target). ``blockers``: data-level reason codes (e.g.
    OFFICIAL_LIST_MISSING, MOCK_DATA_PRESENT) that keep the result provisional."""
    by_owner = consents if isinstance(consents, Mapping) else {c.owner_id: c for c in consents}
    den = 0
    intent_agree = 0
    official_agree = 0
    counts = {i.value: 0 for i in Intent}
    joint_units = joint_partial = excluded = 0
    results: list[UnitResult] = []
    for u in units:
        r = derive_unit(u, by_owner, policy)
        results.append(r)
        if u.excluded:
            excluded += 1
            continue
        den += 1
        counts[r.result.value] += 1
        if r.joint:
            joint_units += 1
            joint_partial += int(r.partial)
        if r.result is Intent.AGREE:
            intent_agree += 1
            if r.official:
                official_agree += 1

    target, op = population_target(policy, population)
    reasons: list[str] = []
    provisional = False
    if not policy.approved or (population is not Population.LAND and target is None):
        provisional = True
        reasons.append(PROVISIONAL_POLICY_UNAPPROVED)
    elif target is None:  # approved policy without a land target
        provisional = True
        reasons.append(LAND_TARGET_NOT_SET)
    if unverified_asset_count > 0:
        provisional = True
        reasons.append("UNVERIFIED_ASSETS")
    for b in blockers:
        provisional = True
        if b not in reasons:
            reasons.append(b)
    if den == 0:
        reasons.append("ZERO_DENOMINATOR")

    intent_rate = Fraction(intent_agree, den) if den else None
    official_rate = Fraction(official_agree, den) if den and not provisional else None

    # A provisional count must never read as "achieved": no verdict unless OFFICIAL.
    target_reached: bool | None = None
    additional: int | None = None
    if target is not None and den and not provisional:
        additional = _additional(target, op, den, official_agree)
        target_reached = additional == 0
    # (0017) the interim (1차) target: BUILDING only (never the land rate), same rule and operator
    building = population is not Population.LAND
    interim = policy.interim_target_ratio if (building and target is not None) else None
    interim_reached: bool | None = None
    interim_additional: int | None = None
    if interim is not None and den and not provisional:
        interim_additional = _additional(interim, op, den, official_agree)
        interim_reached = interim_additional == 0

    return RateResult(
        denominator=den,
        intent_agree=intent_agree,
        intent_rate=intent_rate,
        official_agree=official_agree,
        official_rate=official_rate,
        provisional=provisional,
        target_reached=target_reached,
        additional_needed=additional,
        reasons=tuple(reasons),
        population=population,
        counts=counts,
        target_ratio=target,
        target_op=op if target is not None else None,
        joint_units=joint_units,
        joint_partial=joint_partial,
        excluded_units=excluded,
        unit_results=tuple(results),
        interim_target_ratio=interim,
        interim_target_reached=interim_reached,
        interim_additional_needed=interim_additional,
    )


def compute_population_rates(
    populations: Mapping[Population, Sequence[VoterUnit]],
    consents: Sequence[OwnerConsentInput],
    policy: Policy,
    unverified_asset_count: int,
    blockers: Sequence[str] = (),
) -> dict[Population, RateResult]:
    """Both rates from ONE set of owner consents (a person's consent counts in both)."""
    by_owner = {c.owner_id: c for c in consents}
    return {
        p: compute_rates(populations.get(p, ()), by_owner, policy, unverified_asset_count,
                         blockers, population=p)
        for p in Population
    }
