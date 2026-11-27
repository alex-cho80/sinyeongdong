"""Consent rate computation (pure: Fractions only, no floats, no DB/web imports)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
from typing import Sequence

from app.engine.types import Intent, Policy, VoterUnit


@dataclass(frozen=True)
class ConsentInput:
    voter_id: str
    intent: Intent
    document_verified: bool
    agreed_on: date | None
    joint_agree_ratio: Fraction | None
    # The co-owner total the ratio was entered with ("2 of 3" -> 3). When given it must equal
    # the unit's owner count; a mismatch (wrong entry, or the owner set changed since) is
    # STALE and never counts. None = not supplied (ratio-only callers): no such check.
    joint_total_count: int | None = None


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
    # AGREE units (not excluded) whose co-owner consent is not established: counted in NEITHER
    # rate and therefore not in the "agree" count either, reported on their own (pre-merge fix 3).
    agree_incomplete_joint: int = 0
    incomplete_joint_by_reason: dict[str, int] = field(default_factory=dict)


JOINT_OK = "OK"
JOINT_COUNTS_MISSING = "JOINT_COUNTS_MISSING"
JOINT_COUNT_STALE = "JOINT_COUNT_STALE"
JOINT_BELOW_THRESHOLD = "JOINT_BELOW_THRESHOLD"
JOINT_INCOMPLETE = (JOINT_COUNTS_MISSING, JOINT_COUNT_STALE, JOINT_BELOW_THRESHOLD)


def joint_status(unit: VoterUnit, consent: ConsentInput, policy: Policy) -> str:
    """Co-owner rule of a multi-owner unit (provisional policy v0).

    The total is compared with the number of OWNERS (persons) in the unit. Whether the 3/4
    rule counts persons or ownership shares is an open owner decision (D4, docs/03, docs/09):
    this implements persons."""
    if len(unit.owner_ids) <= 1:
        return JOINT_OK
    ratio = consent.joint_agree_ratio
    if ratio is None:
        return JOINT_COUNTS_MISSING
    if consent.joint_total_count is not None and consent.joint_total_count != len(unit.owner_ids):
        return JOINT_COUNT_STALE
    if ratio < policy.joint_rep_threshold:
        return JOINT_BELOW_THRESHOLD
    return JOINT_OK


def _joint_ok(unit: VoterUnit, consent: ConsentInput, policy: Policy) -> bool:
    return joint_status(unit, consent, policy) == JOINT_OK


def explain_unit(
    unit: VoterUnit, consent: ConsentInput | None, policy: Policy
) -> list[str]:
    if unit.excluded:
        return ["EXCLUDED_WHEREABOUTS_UNKNOWN"]
    if consent is None or consent.intent is not Intent.AGREE:
        return []
    status = joint_status(unit, consent, policy)
    if status != JOINT_OK:
        return [status]
    if not consent.document_verified:
        return ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"]
    return ["INCLUDED"]


def compute_rates(
    units: Sequence[VoterUnit],
    consents: Sequence[ConsentInput],
    policy: Policy,
    unverified_asset_count: int,
    blockers: Sequence[str] = (),
) -> RateResult:
    """``blockers``: data-level reason codes (e.g. OFFICIAL_LIST_MISSING,
    MOCK_DATA_PRESENT) that keep the result provisional; added to ``reasons``."""
    by_voter = {c.voter_id: c for c in consents}
    den = 0
    intent_agree = 0
    official_agree = 0
    incomplete = {k: 0 for k in JOINT_INCOMPLETE}
    for u in units:
        if u.excluded:
            continue
        den += 1
        c = by_voter.get(u.voter_id)
        if c is None or c.intent is not Intent.AGREE:
            continue
        status = joint_status(u, c, policy)
        if status != JOINT_OK:
            incomplete[status] += 1
            continue
        intent_agree += 1
        if c.document_verified:
            official_agree += 1

    reasons: list[str] = []
    provisional = False
    approved = policy.approved and policy.target_ratio is not None
    if not approved:
        provisional = True
        reasons.append("PROVISIONAL_POLICY_UNAPPROVED")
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
    official_rate = (
        Fraction(official_agree, den) if den and not provisional else None
    )

    target_reached: bool | None = None
    additional: int | None = None
    if approved and den:
        target = policy.target_ratio
        assert target is not None
        if policy.target_op == "GT":
            needed = math.floor(target * den) + 1
        else:
            needed = math.ceil(target * den)
        additional = max(0, needed - official_agree)
        target_reached = additional == 0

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
        agree_incomplete_joint=sum(incomplete.values()),
        incomplete_joint_by_reason=incomplete,
    )
