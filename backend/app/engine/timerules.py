"""Time rules (pure). Deemed consent is a candidate list only; never alters intent."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Mapping, Sequence

from app.engine.rates import ConsentInput
from app.engine.types import Intent, VoterUnit

WITHDRAWAL_DAYS = 30


def withdrawable_until(agreed_on: date) -> date:
    return agreed_on + timedelta(days=WITHDRAWAL_DAYS)


def is_withdrawal_open(agreed_on: date, as_of: date) -> bool:
    return as_of <= withdrawable_until(agreed_on)


def deemed_consent_candidates(
    public_units: Sequence[VoterUnit],
    consents: Sequence[ConsentInput],
    requested_on: Mapping[str, date],
    as_of: date,
) -> list[str]:
    by_voter = {c.voter_id: c for c in consents}
    out: list[str] = []
    for u in public_units:
        req = requested_on.get(u.voter_id)
        if req is None or (as_of - req).days < WITHDRAWAL_DAYS:
            continue
        c = by_voter.get(u.voter_id)
        if c is None or c.intent is Intent.UNKNOWN:
            out.append(u.voter_id)
    return out
