"""T7 follow-ups, per-owner since 0012: agreed_on cleared when the intent leaves AGREE;
set_owner_consent takes the calculation advisory lock BEFORE the row lock (same order as
rebuild); a unit that disappears and comes back keeps no stale unit-level record (the consent
lives on the owner, whose history is complete); legacy superseded rows stay system changes.
Plus: the withdrawn column is gone (0005)."""
import pytest
from sqlalchemy import inspect, select

from app.models import ConsentHistory, ConsentRecord, Ownership, VoterUnitRow
from app.services import consent_service as svc
from tests import factories as f

H = "X-CSRF-Token"


@pytest.fixture
def csrf(sclient, make_user, full_login):
    return full_login(make_user("admin@example.com", role="ADMIN"))


def _one_unit(db):
    o = f.owner(db, "갑")
    p = f.parcel(db, "1" * 19, o)
    f.official_list(db, p)
    f.rebuild_and_recalc(db)
    (vid,) = db.scalars(select(VoterUnitRow.voter_id).where(VoterUnitRow.active.is_(True)))
    return o, p, vid


def test_agreed_on_is_cleared_when_the_intent_leaves_agree(sclient, csrf, db_session):
    o, _p, _vid = _one_unit(db_session)
    url = f"/api/admin/consents/owners/{o.id}"
    r = sclient.put(url, headers={H: csrf}, json={"intent": "AGREE", "version": 1})
    assert r.json()["consent"]["agreed_on"] is not None
    r = sclient.put(url, headers={H: csrf}, json={"intent": "DISAGREE", "version": 2})
    assert r.status_code == 200 and r.json()["consent"]["agreed_on"] is None


def test_set_owner_consent_takes_the_advisory_lock_before_the_row_lock(db_session, monkeypatch):
    o, _p, _vid = _one_unit(db_session)
    order = []
    real_acquire, real_lock = svc.acquire_lock, svc._lock_owner_consent
    monkeypatch.setattr(svc, "acquire_lock", lambda db: order.append("advisory") or real_acquire(db))
    monkeypatch.setattr(svc, "_lock_owner_consent",
                        lambda db, v: order.append("row") or real_lock(db, v))
    from app.schemas.consent import ConsentPatch

    svc.set_owner_consent(db_session, o.id, ConsentPatch(note="x", version=1), 1, None)
    assert order[:2] == ["advisory", "row"]


def test_unit_leaving_and_returning_keeps_the_owner_consent(sclient, csrf, db_session):
    db = db_session
    o, p, vid = _one_unit(db)
    url = f"/api/admin/consents/owners/{o.id}"
    r = sclient.put(url, headers={H: csrf}, json={
        "intent": "AGREE", "document_submitted": True, "document_verified": True, "version": 1})
    assert r.status_code == 200
    own = db.scalar(select(Ownership).where(Ownership.owner_id == o.id))
    assert sclient.delete(f"/api/admin/people/ownerships/{own.id}", headers={H: csrf}).status_code == 204
    db.expire_all()
    assert db.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == vid)).one().active is False
    # population units never get unit-level history rows: nothing to supersede or re-review
    assert db.scalars(select(ConsentHistory).where(ConsentHistory.voter_id == vid)).all() == []
    r = sclient.post("/api/admin/people/ownerships", headers={H: csrf}, json={
        "owner_id": str(o.id), "asset_type": "LAND", "asset_id": str(p.id), "verified": True})
    assert r.status_code == 201
    db.expire_all()
    assert db.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == vid)).one().active is True
    # the owner's own (still verified) consent counts again; its history shows every change
    land = svc.latest_snapshot(db).result["land_rate"]
    assert land["intent_agree"] == 1
    hist = db.scalars(select(ConsentHistory).where(ConsentHistory.owner_id == o.id)).all()
    assert len(hist) == 1 and hist[0].changed_by is not None
    assert sclient.get("/api/admin/consents/superseded").json()["items"] == []


def test_legacy_unit_superseded_by_the_rebuild_is_a_system_change(db_session):
    o, _p, _vid = _one_unit(db_session)
    db_session.add(VoterUnitRow(voter_id="V-old000000001", owner_ids=[str(o.id)], asset_ids=[],
                                policy_version=0, active=True))
    db_session.flush()
    db_session.add(ConsentRecord(voter_id="V-old000000001", intent="AGREE"))
    db_session.flush()
    svc.rebuild_voter_units(db_session)
    sup = db_session.scalars(select(ConsentHistory).where(
        ConsentHistory.voter_id == "V-old000000001")).one()
    assert sup.after["superseded"] is True and sup.after["system"] is True and sup.changed_by is None
    assert sup.after["superseded_by"][0].startswith("L-")


def test_withdrawn_column_is_gone(engine):
    cols = {c["name"] for c in inspect(engine).get_columns("consent_records")}
    assert "withdrawn" not in cols
    assert not hasattr(ConsentRecord, "withdrawn")
