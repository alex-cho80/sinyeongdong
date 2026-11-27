"""I7.1: `python -m app.cli recalc` rebuilds voter units + recalculates, audited, prints counts.
Used once after deploying the engine changes (ownerless owners, scope, voter-id keys)."""
from sqlalchemy import select

from app import cli
from app.models import AuditLog, CalculationSnapshot, VoterUnitRow
from tests import factories as f


def test_recalc_rebuilds_recalculates_audits_and_prints(db_session, capsys):
    db = db_session
    owners = [f.owner(db, f"갑{i}") for i in range(3)]
    parcels = [f.parcel(db, f"{i + 1}" * 19, o) for i, o in enumerate(owners)]
    f.official_list(db, *parcels)
    # a stale unit (as if left by an older engine) must be superseded by the rebuild
    db.add(VoterUnitRow(voter_id="V-stale", owner_ids=[str(owners[0].id)], asset_ids=[],
                        policy_version=0, active=True))
    db.flush()
    snaps = db.scalar(select(CalculationSnapshot.id).limit(1))
    assert snaps is None

    assert cli.recalc(db) == 0
    out = capsys.readouterr().out
    assert "active voter units: 3" in out
    assert "superseded: 1" in out
    assert "building denominator: 0" in out and "land denominator: 3" in out
    assert "provisional: True" in out
    assert db.get(VoterUnitRow, db.scalar(select(VoterUnitRow.id).where(
        VoterUnitRow.voter_id == "V-stale"))).active is False
    snap = db.scalars(select(CalculationSnapshot)).one()
    assert snap.result["land_rate"]["denominator"] == 3
    assert snap.result["building_rate"]["denominator"] == 0
    (a,) = db.scalars(select(AuditLog).where(AuditLog.action == "calc.recalc")).all()
    assert a.actor_id is None and a.detail["active_units"] == 3 and a.detail["via"] == "cli"


def test_recalc_is_a_cli_subcommand(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "_with_session", lambda fn: seen.append(fn) or 0)
    assert cli.main(["recalc"]) == 0
    assert seen == [cli.recalc]
