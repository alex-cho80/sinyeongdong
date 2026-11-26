"""Consent rate computation (pure: Fractions only, no floats, no DB/web imports)."""
from __future__ import annotations

import math
from dataclasses import dataclass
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
    withdrawn: bool
    joint_agree_ratio: Fraction | None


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


def _joint_ok(unit: VoterUnit, consent: ConsentInput, policy: Policy) -> bool:
    if len(unit.owner_ids) <= 1:
        return True
    ratio = consent.joint_agree_ratio
    return ratio is not None and ratio >= policy.joint_rep_threshold


def explain_unit(
    unit: VoterUnit, consent: ConsentInput | None, policy: Policy
) -> list[str]:
    if unit.excluded:
        return ["EXCLUDED_WHEREABOUTS_UNKNOWN"]
    if consent is None or consent.intent is not Intent.AGREE:
        return []
    if not _joint_ok(unit, consent, policy):
        return ["JOINT_BELOW_THRESHOLD"]
    if consent.withdrawn:
        return ["WITHDRAWN"]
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
    for u in units:
        if u.excluded:
            continue
        den += 1
        c = by_voter.get(u.voter_id)
        if c is None or c.intent is not Intent.AGREE or c.withdrawn:
            continue
        if not _joint_ok(u, c, policy):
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
    )
