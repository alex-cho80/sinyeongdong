"""/api/admin/parcel-verification (docs/22): ADMIN/SUPER_ADMIN only, CSRF, stored latest result,
CSV download (audited, formula-safe), apply needs the exact hash AND the backup confirmation."""
import pytest
from sqlalchemy import select

from app.cli import recent_backup
from app.models import AuditLog
from tests.integration.apifakes import Clock, public_dns
from tests.integration.test_parcel_verification import (
    PNU_A,
    PNU_B,
    PNU_C,
    World,
    _building,
    _conns,
    _district,
    _ok_world,
    _parcel,
    addr,
    juso_item,
)

H = "X-CSRF-Token"


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-pv@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def world(monkeypatch, db_session):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    _building(db_session, "99999-200000001", [PNU_A])
    w: World = _ok_world([PNU_A, PNU_B, PNU_C])
    from tests.integration.apifakes import title_item

    w.titles[PNU_A] = [title_item(1)]
    w.juso[addr(PNU_A)] = [juso_item(PNU_A)]
    w.land[PNU_C] = None
    w.cad[PNU_C] = None
    ad = w.adapters(Clock())
    import app.services.parcel_verification as pv

    monkeypatch.setattr(pv, "get_adapter", lambda kind, provider: ad[kind.value])
    monkeypatch.setattr(pv, "CadastralAdapter", lambda: ad["CADASTRE"])
    monkeypatch.setattr("app.services.parcel_corrections.time.sleep", lambda s: None, raising=False)
    return d


@pytest.mark.parametrize("role", ["DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"])
def test_only_admins(sclient, login_as, world, role):
    csrf = login_as(role)
    assert sclient.get(f"/api/admin/parcel-verification/districts/{world.id}/latest").status_code == 403
    assert sclient.post(f"/api/admin/parcel-verification/districts/{world.id}/run",
                        headers={H: csrf}).status_code == 403


def test_run_latest_csv_and_apply(sclient, login_as, db_session, world):
    csrf = login_as("ADMIN")
    base = "/api/admin/parcel-verification"
    assert sclient.get(f"{base}/districts/{world.id}/latest").status_code == 404
    assert sclient.post(f"{base}/districts/{world.id}/run").status_code == 403  # CSRF
    r = sclient.post(f"{base}/districts/{world.id}/run", headers={H: csrf})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["verdicts"]["FILE_ONLY"] == 1
    assert [i["pnu"] for i in body["issues"]] == [PNU_C]
    assert body["proposal"]["remove"][0]["pnu"] == PNU_C
    latest = sclient.get(f"{base}/districts/{world.id}/latest").json()
    assert latest["run_id"] == body["run_id"]
    c = sclient.get(f"{base}/runs/{body['run_id']}/csv")
    assert c.status_code == 200 and c.headers["content-type"].startswith("text/csv")
    text = c.content.decode("utf-8-sig")
    assert PNU_C in text and PNU_A not in text
    assert PNU_A in sclient.get(f"{base}/runs/{body['run_id']}/csv?scope=all").content.decode("utf-8-sig")
    assert db_session.scalars(select(AuditLog).where(AuditLog.target == "export:parcel_verification")).first()
    url = f"{base}/runs/{body['run_id']}/apply"
    good = {"proposal_hash": body["proposal_hash"], "add_lots": [], "backup_confirmed": True}
    assert sclient.post(url, json={**good, "backup_confirmed": False}, headers={H: csrf}).status_code == 422
    r = sclient.post(url, json={**good, "proposal_hash": "b" * 64}, headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "proposal_hash_mismatch"
    r = sclient.post(url, json=good, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == [PNU_C]
    assert sclient.post(url, json=good, headers={H: csrf}).json()["already_applied"] is True
    r = sclient.post(f"{base}/batches/{r.json()['batch_id']}/rollback", headers={H: csrf})
    assert r.status_code == 200 and r.json()["restored_links"] == 1
    assert _parcel(db_session, PNU_C) is not None


def test_cli_backup_gate(tmp_path):
    import os
    import time

    assert recent_backup(str(tmp_path / "missing")) is None
    assert recent_backup(str(tmp_path)) is None
    f = tmp_path / "db-20261128.dump"
    f.write_bytes(b"x")
    assert recent_backup(str(tmp_path)) == str(f)
    old = time.time() - 7200
    os.utime(f, (old, old))
    assert recent_backup(str(tmp_path)) is None


def test_applied_lot_pnus_lists_only_the_lots_the_applied_batch_added(db_session):
    """The screen marks these as 추가됨; nothing applied -> empty."""
    import uuid
    from types import SimpleNamespace

    from app.api.admin_verification import applied_lot_pnus
    from app.models import ImportBatch, Parcel

    run = SimpleNamespace(applied_batch_id=None)
    assert applied_lot_pnus(db_session, run) == []
    p = Parcel(pnu="1111018600102240000", address="x", jimok="전", area_m2=1)
    db_session.add(p)
    db_session.flush()
    batch = ImportBatch(kind="parcel_verification", status="APPROVED", summary={},
                        undo={"lots": [{"district_parcel_id": str(uuid.uuid4()), "parcel_id": str(p.id), "parcel_created": True}]})
    db_session.add(batch)
    db_session.flush()
    run.applied_batch_id = batch.id
    assert applied_lot_pnus(db_session, run) == ["1111018600102240000"]
