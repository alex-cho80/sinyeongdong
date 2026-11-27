"""Snapshots written before migration 0012 hold ONE combined rate over mixed voter units. That
figure is neither the 건물 nor the 토지 rate, so it is never relabelled as either (no alias):
public, admin dashboard, consent summary and exports read it as OUTDATED — both rates unavailable,
provisional, reason SNAPSHOT_OUTDATED — until the next recalculation (``app.cli recalc``).
This also covers the older R3 case (no ``blockers`` key at all).

Also: legacy multi-owner (공유) consent records that migration 0012 could not split per owner are
listed for re-entry (validation ``legacy_joint_consents`` and ``/consents/superseded``)."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models import CalculationSnapshot, ConsentRecord, VoterUnitRow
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


@pytest.fixture(params=["pre_r3", "pre_0012"])
def legacy(db_session, request):
    res = dict(LEGACY) if request.param == "pre_r3" else {**LEGACY, "blockers": []}
    s = CalculationSnapshot(as_of=datetime.now(UTC), policy_version=3, input_hash="l" * 64,
                            result=res)
    db_session.add(s)
    db_session.flush()
    return s


def test_public_serves_a_legacy_snapshot_as_unavailable_for_both_rates(client, legacy):
    d = client.get("/api/public/summary").json()
    for k in ("building", "land"):
        assert d[k]["status"] == "UNAVAILABLE"
        assert d[k]["official_rate"] is None and d[k]["intent_rate"] is None
        assert d[k]["target_ratio"] is None and d[k]["additional_needed"] is None
        assert d[k]["provisional_reasons"] == ["재계산 전 이전 결과 (잠정)"]
    assert "0.75" not in str(d)  # the combined figure is never shown under another label


def test_admin_dashboard_marks_legacy_snapshot_outdated(sclient, make_user, full_login, legacy):
    full_login(make_user("ro@example.com", role="READ_ONLY"))
    s = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert s["provisional"] is True
    assert s["building_rate"] is None and s["land_rate"] is None
    assert s["blockers"] == ["SNAPSHOT_OUTDATED"]
    assert "SNAPSHOT_OUTDATED" in s["reasons"]
    assert "official_rate" not in s and "denominator" not in s


def test_summary_of_legacy_snapshot_has_no_rates(legacy):
    out = svc.summary_of(legacy)
    assert out["provisional"] is True
    assert out["building_rate"] is None and out["land_rate"] is None
    assert out["blockers"] == ["SNAPSHOT_OUTDATED"]
    assert "official_rate" not in out and "denominator" not in out


def test_current_snapshot_is_read_as_stored(db_session):
    from tests import factories as f

    o = f.owner(db_session, "갑")
    p = f.parcel(db_session, "1" * 19, o)
    f.official_list(db_session, p)
    f.approve_policy_land(db_session, land=(1, 2))
    svc.rebuild_voter_units(db_session)
    f.agree_all_verified(db_session)
    s = svc.recalculate(db_session)
    out = svc.summary_of(s)
    assert out["land_rate"]["provisional"] is False
    assert out["land_rate"]["official_rate_float"] == 1.0 and out["land_rate"]["target_reached"] is True
    assert out["blockers"] == []


def test_legacy_joint_record_is_listed_for_reentry(sclient, make_user, full_login, db_session):
    """A legacy 공유 record (not migrated per owner) stays readable and is listed for re-entry;
    the first rebuild deactivates its unit and nothing is deleted."""
    from tests import factories as f

    a, b = f.owner(db_session, "공유가"), f.owner(db_session, "공유나")
    p = f.parcel(db_session, "2" * 19, a)
    f.own(db_session, b, f.AssetType.LAND, p)
    db_session.add(VoterUnitRow(voter_id="V-legacy00001", owner_ids=[str(a.id), str(b.id)],
                                asset_ids=[f"LAND:{p.id}"], policy_version=1, active=True))
    db_session.flush()
    db_session.add(ConsentRecord(voter_id="V-legacy00001", intent="AGREE", joint_agree_count=1,
                                 joint_total_count=2))
    db_session.flush()
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    full_login(make_user("ad@example.com", role="ADMIN"))
    (item,) = sclient.get("/api/admin/validation/legacy_joint_consents").json()["items"]
    assert (item["voter_id"], item["intent"], item["joint_agree_count"], item["owner_count"]) == \
        ("V-legacy00001", "AGREE", 1, 2)
    sup = sclient.get("/api/admin/consents/superseded").json()["items"]
    assert [i["voter_id"] for i in sup] == ["V-legacy00001"] and sup[0]["legacy"] is True
    assert len(sup[0]["superseded_by"]) == 1 and sup[0]["superseded_by"][0].startswith("L-")
    row = db_session.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == "V-legacy00001")).one()
    assert row.active is False
    # the owners start UNKNOWN: nothing is inferred from "1 of 2"
    assert f.owner_consent(db_session, a).intent.value == "UNKNOWN"
    assert sclient.get("/api/admin/consents/V-legacy00001/explain").json()["reasons"] == ["LEGACY_UNIT"]
