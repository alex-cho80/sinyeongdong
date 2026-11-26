import threading
import time
from datetime import date

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.engine.types import Intent
from app.models import (
    AssetType,
    CalculationSnapshot,
    ConsentHistory,
    ConsentRecord,
    Owner,
    Ownership,
    Parcel,
    User,
    VoterUnitRow,
)
from app.schemas.consent import ConsentPatch
from app.services import consent_service
from app.services.consent_service import (
    StaleVersion,
    rebuild_voter_units,
    recalculate,
    set_consent,
    unverified_asset_count,
)


def _user(db, email="svc@example.com"):
    u = User(email=email, password_hash="x", role="ADMIN")
    db.add(u)
    db.flush()
    return u


def _owner_with_land(db, name, pnu, verified=True):
    o = Owner(display_name=name)
    p = Parcel(pnu=pnu)
    db.add_all([o, p])
    db.flush()
    db.add(Ownership(owner_id=o.id, asset_type=AssetType.LAND, asset_id=p.id,
                     share_num=1, share_den=1, verified=verified))
    db.flush()
    return o, p


def _vid(db, owner):
    return next(
        r.voter_id for r in db.scalars(select(VoterUnitRow))
        if str(owner.id) in r.owner_ids and r.active
    )


def _count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def _patch(intent, version):
    return ConsentPatch(intent=intent, version=version)


def test_failure_mid_transaction_leaves_no_history_or_snapshot(db_session, monkeypatch):
    db = db_session
    u = _user(db)
    o, _ = _owner_with_land(db, "갑", "1" * 19)
    rebuild_voter_units(db)
    recalculate(db)
    vid = _vid(db, o)
    hist0, snap0 = _count(db, ConsentHistory), _count(db, CalculationSnapshot)

    def boom(db, as_of=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(consent_service, "recalculate", boom)
    with pytest.raises(RuntimeError):
        set_consent(db, vid, _patch(Intent.AGREE, 1), 1, u.id)
    db.expire_all()
    assert _count(db, ConsentHistory) == hist0
    assert _count(db, CalculationSnapshot) == snap0
    rec = db.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))
    assert rec.intent == Intent.UNKNOWN and rec.version == 1 and rec.agreed_on is None


def test_stale_expected_version_raises(db_session):
    db = db_session
    u = _user(db)
    o, _ = _owner_with_land(db, "갑", "1" * 19)
    rebuild_voter_units(db)
    vid = _vid(db, o)
    set_consent(db, vid, _patch(Intent.AGREE, 1), 1, u.id)
    with pytest.raises(StaleVersion) as ei:
        set_consent(db, vid, _patch(Intent.DISAGREE, 1), 1, u.id)
    assert ei.value.current_version == 2


def test_unverified_asset_count(db_session):
    db = db_session
    _owner_with_land(db, "갑", "1" * 19, verified=False)
    _owner_with_land(db, "을", "2" * 19, verified=True)
    db.add(Parcel(pnu="3" * 19))  # parcel without any LAND ownership
    db.flush()
    assert unverified_asset_count(db) == 2


def test_input_hash_is_deterministic_and_input_sensitive(db_session):
    db = db_session
    u = _user(db)
    o, _ = _owner_with_land(db, "갑", "1" * 19)
    rebuild_voter_units(db)
    d = date(2026, 11, 26)
    s1, s2 = recalculate(db, d), recalculate(db, d)
    assert s1.input_hash == s2.input_hash and len(s1.input_hash) == 64
    assert recalculate(db, date(2026, 11, 27)).input_hash != s1.input_hash
    set_consent(db, _vid(db, o), _patch(Intent.AGREE, 1), 1, u.id)
    assert recalculate(db, d).input_hash != s1.input_hash
    r = s1.result
    assert r["provisional"] is True and r["policy_version"] == 0
    assert r["intent_rate"] == {"num": 0, "den": 1} and r["intent_rate_float"] == 0.0
    assert r["official_rate"] is None and r["target_reached"] is None


def test_rebuild_upserts_and_supersedes_without_deleting(db_session):
    db = db_session
    u = _user(db)
    a, pa = _owner_with_land(db, "갑", "1" * 19)
    b, _ = _owner_with_land(db, "을", "2" * 19)
    rebuild_voter_units(db)
    va, vb = _vid(db, a), _vid(db, b)
    set_consent(db, va, _patch(Intent.AGREE, 1), 1, u.id)
    first_ids = {r.voter_id: r.id for r in db.scalars(select(VoterUnitRow))}
    rebuild_voter_units(db)  # idempotent
    assert {r.voter_id: r.id for r in db.scalars(select(VoterUnitRow))} == first_ids
    db.add(Ownership(owner_id=b.id, asset_type=AssetType.LAND, asset_id=pa.id,
                     share_num=1, share_den=2, verified=True))
    db.flush()
    active = rebuild_voter_units(db)
    assert len(active) == 1 and set(active[0].owner_ids) == {str(a.id), str(b.id)}
    rows = {r.voter_id: r for r in db.scalars(select(VoterUnitRow))}
    assert len(rows) == 3 and not rows[va].active and not rows[vb].active
    rec_a = db.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == va))
    assert rec_a.intent == Intent.AGREE
    sup = db.scalars(select(ConsentHistory).where(ConsentHistory.voter_id == va)
                     .order_by(ConsentHistory.created_at, ConsentHistory.id)).all()
    assert sup[-1].after["superseded"] is True
    assert sup[-1].after["superseded_by"] == [active[0].voter_id]
    snap = recalculate(db)
    assert snap.result["denominator"] == 1 and snap.result["intent_agree"] == 0
    # split again -> old units come back active with their records intact
    db.execute(Ownership.__table__.delete().where(
        (Ownership.owner_id == b.id) & (Ownership.asset_id == pa.id)))
    rebuild_voter_units(db)
    rows = {r.voter_id: r for r in db.scalars(select(VoterUnitRow))}
    assert rows[va].active and rows[vb].active and not rows[active[0].voter_id].active
    assert recalculate(db).result["intent_agree"] == 1


# ---- real concurrency: separate connections with commits ----------------------
TABLES = ("consent_histories, consent_records, calculation_snapshots, voter_unit_rows, "
          "ownerships, ownership_history, owners, parcels, audit_logs, sessions, "
          "consent_policies, users")


@pytest.fixture
def committed(engine):
    s = Session(engine)
    try:
        u = _user(s, "conc@example.com")
        o, _ = _owner_with_land(s, "동시", "9" * 19)
        rebuild_voter_units(s)
        recalculate(s)
        s.commit()
        yield u.id, _vid(s, o)
    finally:
        s.close()
        with engine.begin() as c:
            c.execute(text(f"TRUNCATE {TABLES} CASCADE"))


def test_concurrent_edit_loses_on_version(engine, committed):
    uid, vid = committed
    a, b = Session(engine), Session(engine)
    try:
        # A reads the row (version 1) inside its own open transaction.
        assert a.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid)).version == 1
        set_consent(b, vid, _patch(Intent.AGREE, 1), 1, uid)
        b.commit()
        with pytest.raises(StaleVersion) as ei:
            set_consent(a, vid, _patch(Intent.DISAGREE, 1), 1, uid)
        assert ei.value.current_version == 2
        a.rollback()
    finally:
        a.close()
        b.close()
    with Session(engine) as s:
        rec = s.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))
        assert rec.intent == Intent.AGREE and rec.version == 2
        assert _count(s, ConsentHistory) == 1


def test_concurrent_edit_blocks_then_detects_stale(engine, committed):
    """B holds the row (uncommitted); A blocks, then sees B's commit and gets StaleVersion."""
    uid, vid = committed
    a, b = Session(engine), Session(engine)
    outcome: dict = {}

    def run_a():
        try:
            set_consent(a, vid, _patch(Intent.DISAGREE, 1), 1, uid)
            a.commit()
            outcome["ok"] = True
        except Exception as e:  # noqa: BLE001 - recorded for the assertion below
            outcome["err"] = e
            a.rollback()

    try:
        set_consent(b, vid, _patch(Intent.AGREE, 1), 1, uid)
        t = threading.Thread(target=run_a)
        t.start()
        time.sleep(0.5)
        assert t.is_alive(), "A should be blocked on B's row lock"
        b.commit()
        t.join(timeout=10)
        assert not t.is_alive()
    finally:
        a.close()
        b.close()
    assert isinstance(outcome.get("err"), StaleVersion), outcome
    assert outcome["err"].current_version == 2
    with Session(engine) as s:
        rec = s.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))
        assert rec.intent == Intent.AGREE and rec.version == 2
