"""0016: parcel_verification_runs (docs/22) on a SCRATCH database — additive only: no existing row
changes; downgrade drops just the new table."""
from alembic import command
from sqlalchemy import create_engine, inspect, text

from tests.integration.test_migration import _cfg, mig_db  # noqa: F401 (fixture)
from tests.integration.test_migration_0012 import _counts, _seed_0011


def test_0016_adds_only_the_runs_table(mig_db):  # noqa: F811
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0011")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            _seed_0011(c)
        command.upgrade(cfg, "0015")
        with eng.connect() as c:
            before = _counts(c)
        assert "parcel_verification_runs" not in inspect(eng).get_table_names()
        command.upgrade(cfg, "0016")
        cols = {c["name"] for c in inspect(eng).get_columns("parcel_verification_runs")}
        assert {"district_id", "status", "external_calls", "summary", "results", "api_only",
                "proposal", "proposal_hash", "applied_batch_id", "created_at"} <= cols
        with eng.connect() as c:
            assert _counts(c) == before
            assert c.execute(text("SELECT count(*) FROM parcel_verification_runs")).scalar() == 0
        command.downgrade(cfg, "0015")
        assert "parcel_verification_runs" not in inspect(eng).get_table_names()
        with eng.connect() as c:
            assert _counts(c) == before
        command.upgrade(cfg, "0016")
    finally:
        eng.dispose()
