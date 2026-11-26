from datetime import date, timedelta

from app.engine.rates import ConsentInput
from app.engine.timerules import (
    deemed_consent_candidates,
    is_withdrawal_open,
    withdrawable_until,
)
from app.engine.types import Intent, OwnerKind, VoterUnit

AS_OF = date(2026, 11, 26)


def pub_unit(vid):
    return VoterUnit(vid, ("o" + vid,), ("a" + vid,), OwnerKind.PUBLIC, False, ())


def test_withdrawable_until_is_30_days():
    assert withdrawable_until(date(2026, 11, 1)) == date(2026, 12, 1)


def test_is_withdrawal_open_boundaries():
    d = date(2026, 11, 1)
    assert is_withdrawal_open(d, d + timedelta(days=30)) is True
    assert is_withdrawal_open(d, d + timedelta(days=31)) is False


def test_deemed_consent_is_candidate_only():
    units = [pub_unit("p1"), pub_unit("p2"), pub_unit("p3"), pub_unit("p4")]
    consents = [
        ConsentInput("p1", Intent.UNKNOWN, False, None, False, None),
        ConsentInput("p2", Intent.UNKNOWN, False, None, False, None),
        ConsentInput("p3", Intent.AGREE, True, None, False, None),
    ]
    snapshot = list(consents)
    requested = {
        "p1": AS_OF - timedelta(days=31),
        "p2": AS_OF - timedelta(days=29),
        "p3": AS_OF - timedelta(days=40),
        "p4": AS_OF - timedelta(days=30),
    }
    assert deemed_consent_candidates(units, consents, requested, AS_OF) == ["p1", "p4"]
    assert consents == snapshot
    assert consents[0].intent is Intent.UNKNOWN
