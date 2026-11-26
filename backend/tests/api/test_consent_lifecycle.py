"""T7 follow-ups: agreed_on cleared when the intent leaves AGREE; set_consent takes the
calculation advisory lock BEFORE the row lock (same order as rebuild); superseded /
reactivated history rows are marked as system changes; units that come back with a
prior consent are listed for re-review. Plus: the withdrawn column is gone (0005)."""
import pytest
from sqlalchemy import inspect, select

from app.models import AssetType, ConsentHistory, ConsentRecord, Ownership, VoterUnitRow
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
    _o, _p, vid = _one_unit(db_session)
    r = sclient.put(f"/api/admin/consents/{vid}", headers={H: csrf}, json={"intent": "AGREE", "version": 1})
    assert r.json()["row"]["agreed_on"] is not None
    r = sclient.put(f"/api/admin/consents/{vid}", headers={H: csrf}, json={"intent": "DISAGREE", "version": 2})
    assert r.status_code == 200 and r.json()["row"]["agreed_on"] is None


def test_set_consent_takes_the_advisory_lock_before_the_row_lock(db_session, monkeypatch):
    _o, _p, vid = _one_unit(db_session)
    order = []
    real_acquire, real_lock = svc.acquire_lock, svc._lock_record
    monkeypatch.setattr(svc, "acquire_lock", lambda db: order.append("advisory") or real_acquire(db))
    monkeypatch.setattr(svc, "_lock_record", lambda db, v: order.append("row") or real_lock(db, v))
    from app.schemas.consent import ConsentPatch

    svc.set_consent(db_session, vid, ConsentPatch(note="x", version=1), 1, None)
    assert order[:2] == ["advisory", "row"]


def test_superseded_and_reactivated_units_are_system_changes_and_listed(sclient, csrf, db_session):
    db = db_session
    o, p, vid = _one_unit(db)
    r = sclient.put(f"/api/admin/consents/{vid}", headers={H: csrf}, json={
        "intent": "AGREE", "document_submitted": True, "document_verified": True, "version": 1})
    assert r.status_code == 200
    own = db.scalar(select(Ownership).where(Ownership.owner_id == o.id))
    assert sclient.delete(f"/api/admin/people/ownerships/{own.id}", headers={H: csrf}).status_code == 204
    sup = db.scalars(select(ConsentHistory).where(ConsentHistory.voter_id == vid)
                     .order_by(ConsentHistory.created_at.desc())).first()
    assert sup.after["superseded"] is True and sup.after["system"] is True and sup.changed_by is None
    # the same owner gets the lot back: the unit (with its old verified AGREE) is reactivated
    r = sclient.post("/api/admin/people/ownerships", headers={H: csrf}, json={
        "owner_id": str(o.id), "asset_type": "LAND", "asset_id": str(p.id), "verified": True})
    assert r.status_code == 201
    react = db.scalars(select(ConsentHistory).where(ConsentHistory.voter_id == vid)
                       .order_by(ConsentHistory.created_at.desc())).first()
    assert react.after["reactivated"] is True and react.after["system"] is True
    body = sclient.get("/api/admin/consents/superseded").json()
    assert [i["voter_id"] for i in body["reactivated"]] == [vid]
    assert body["reactivated"][0]["intent"] == "AGREE"


def test_withdrawn_column_is_gone(engine):
    cols = {c["name"] for c in inspect(engine).get_columns("consent_records")}
    assert "withdrawn" not in cols
    assert not hasattr(ConsentRecord, "withdrawn")
