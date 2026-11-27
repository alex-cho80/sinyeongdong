"""R1 (pre-merge fix 4): a consent import takes the consent advisory lock BEFORE any consent
row lock, the same order as the interactive PUT (set_consent: advisory -> row). Before the fix
``_apply_consents`` / ``_restore_consents`` locked the record row first and then waited for the
advisory lock inside ``set_consent`` / the rebuild, while a concurrent PUT held the advisory
lock and waited for that row: a lock-order inversion (deadlock).

Real separate connections with commits. Session B plays the PUT: it holds the advisory lock,
lets the import start, then asks for the record row with a short lock_timeout. With the
correct order the import is still waiting on the advisory lock (no row lock taken), so B gets
the row at once."""
import threading
import time

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.models import ImportBatch, OwnerConsent, User
from app.services import consent_service as svc
from app.services import import_service
from tests import factories as f

TABLES = ("consent_histories, owner_consents, consent_records, calculation_snapshots, voter_unit_rows, "
          "ownerships, ownership_history, owners, parcels, audit_logs, import_batches, users")


@pytest.fixture
def world(engine):
    s = Session(engine)
    try:
        u = User(email="lock@example.com", password_hash="x", role="ADMIN")
        s.add(u)
        s.flush()
        o = f.owner(s, "잠금")
        f.parcel(s, "7" * 19, o)
        svc.rebuild_voter_units(s)
        svc.recalculate(s)
        oid = o.id  # (0012) the consent import names owners
        data = f"owner_id,intent\n{oid},AGREE\n".encode()
        batch = import_service.create_preview(s, u, "consents", "c.csv", data, None, True)
        s.commit()
        yield u, oid, batch.id
    finally:
        s.close()
        with engine.begin() as c:
            c.execute(text(f"TRUNCATE {TABLES} CASCADE"))


def _race(engine, action) -> dict:
    """B holds the advisory lock; `action(a)` runs in a thread; B then wants the record row."""
    a, b = Session(engine), Session(engine)
    out: dict = {}

    def run():
        try:
            action(a)
            out["ok"] = True
        except Exception as e:  # noqa: BLE001 - asserted below
            out["err"] = e

    try:
        svc.acquire_lock(b)
        t = threading.Thread(target=run)
        t.start()
        time.sleep(0.7)  # the import is now waiting on whatever lock it needs next
        assert t.is_alive(), "the import must wait for the advisory lock held by B"
        b.execute(text("SET LOCAL lock_timeout = '2s'"))
        try:
            b.scalars(select(OwnerConsent).with_for_update()).all()  # the one record
            out["b_row_lock"] = True
        except OperationalError:
            out["b_row_lock"] = False
        b.rollback()  # releases the advisory lock: the import proceeds
        t.join(timeout=20)
        assert not t.is_alive()
    finally:
        a.close()
        b.close()
    return out


def test_approve_takes_advisory_lock_before_consent_row_lock(engine, world):
    user, vid, batch_id = world
    out = _race(engine, lambda a: import_service.approve_batch(a, batch_id, user, False))
    assert out["b_row_lock"] is True, "import held the record row while waiting for the advisory lock"
    assert out.get("ok"), out
    with Session(engine) as s:
        assert s.scalars(select(OwnerConsent.intent).where(OwnerConsent.owner_id == vid)).one().value == "AGREE"


def test_rollback_takes_advisory_lock_before_consent_row_lock(engine, world):
    user, vid, batch_id = world
    with Session(engine) as s:
        import_service.approve_batch(s, batch_id, user, False)
    out = _race(engine, lambda a: import_service.rollback_batch(a, batch_id, user, False))
    assert out["b_row_lock"] is True, "rollback held the record row while waiting for the advisory lock"
    assert out.get("ok"), out
    with Session(engine) as s:
        assert s.scalars(select(OwnerConsent.intent).where(OwnerConsent.owner_id == vid)).one().value == "UNKNOWN"
        assert s.get(ImportBatch, batch_id).status.value == "ROLLED_BACK"
