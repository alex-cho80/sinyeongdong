"""R3 (pre-merge fix 5): a snapshot written by an engine older than the scope/blocker checks has
no ``blockers`` key. Its ``provisional: false`` was decided without the official-list / MOCK /
area checks, so it must never be served as OFFICIAL: public, admin dashboard and the consent
summary all treat it as provisional (official rate null) until the next recalculation."""
from datetime import UTC, datetime

import pytest

from app.models import CalculationSnapshot
from app.services import consent_service as svc

LEGACY = {
    # shape of a pre-fix-wave OFFICIAL snapshot: no "blockers" key
    "as_of": "2026-11-20",
    "policy_version": 3,
    "policy": {"target_ratio": {"num": 2, "den": 3}},
    "provisional": False,
    "reasons": [],
    "denominator": 40,
    "counts_by_intent": {"AGREE": 30, "DISAGREE": 5, "PENDING": 5, "UNKNOWN": 0},
    "intent_agree": 30,
    "intent_rate": {"num": 3, "den": 4},
    "intent_rate_float": 0.75,
    "official_agree": 30,
    "official_rate": {"num": 3, "den": 4},
    "official_rate_float": 0.75,
    "target_reached": True,
    "additional_needed": 0,
}


@pytest.fixture(autouse=True)
def _reset():
    from app.api.public import reset_public_cache
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    yield
    reset_public_cache()
    public_limiter.clear()


@pytest.fixture
def legacy(db_session):
    s = CalculationSnapshot(as_of=datetime.now(UTC), policy_version=3, input_hash="l" * 64,
                            result=dict(LEGACY))
    db_session.add(s)
    db_session.flush()
    return s


def test_public_serves_legacy_official_snapshot_as_provisional(client, legacy):
    d = client.get("/api/public/summary").json()
    assert d["official_status"] == "PROVISIONAL"
    assert d["official_rate"] is None
    assert d["target_ratio"] is None and d["additional_needed"] is None
    assert d["intent_rate"] == 0.75  # the intent rate does not depend on the missing checks


def test_admin_dashboard_marks_legacy_snapshot_provisional(sclient, make_user, full_login, legacy):
    full_login(make_user("ro@example.com", role="READ_ONLY"))
    s = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert s["provisional"] is True
    assert s["official_rate"] is None and s["target_reached"] is None
    assert s["blockers"] == ["SNAPSHOT_OUTDATED"]
    assert "SNAPSHOT_OUTDATED" in s["reasons"]


def test_summary_of_legacy_snapshot_is_provisional(legacy):
    out = svc.summary_of(legacy)
    assert out["provisional"] is True
    assert out["official_rate"] is None and out["official_rate_float"] is None
    assert out["target_reached"] is None and out["additional_needed"] is None
    assert out["blockers"] == ["SNAPSHOT_OUTDATED"]


def test_current_snapshot_with_empty_blockers_is_untouched(db_session):
    res = {**LEGACY, "blockers": []}
    s = CalculationSnapshot(as_of=datetime.now(UTC), policy_version=3, input_hash="c" * 64, result=res)
    db_session.add(s)
    db_session.flush()
    out = svc.summary_of(s)
    assert out["provisional"] is False and out["official_rate_float"] == 0.75
    assert out["target_reached"] is True
