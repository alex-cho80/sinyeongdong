import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

MIG_DB = "consent_migration_test"
BACKEND_DIR = Path(__file__).resolve().parents[2]

EXPECTED_TABLES = {
    "districts", "district_boundaries", "parcels", "district_parcels",
    "buildings", "building_parcels", "building_units",
    "owners", "ownerships", "ownership_history",
    "consent_policies", "voter_unit_rows", "consent_records",
    "consent_histories", "calculation_snapshots",
    "api_connections", "api_sync_logs",
    "users", "sessions", "audit_logs", "import_batches",
}


def _url(db: str) -> str:
    return make_url(os.environ["DATABASE_URL"]).set(database=db).render_as_string(
        hide_password=False
    )


@pytest.fixture
def mig_db():
    admin = create_engine(_url("postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{MIG_DB}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{MIG_DB}"'))
    try:
        yield _url(MIG_DB)
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{MIG_DB}" WITH (FORCE)'))
        admin.dispose()


def _cfg(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _tables(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def test_migration_creates_all_tables_and_postgis(mig_db):
    command.upgrade(_cfg(mig_db), "head")
    assert EXPECTED_TABLES <= _tables(mig_db)
    eng = create_engine(mig_db)
    try:
        with eng.connect() as c:
            assert c.execute(text("SELECT postgis_version()")).scalar()
    finally:
        eng.dispose()


def test_downgrade_is_clean(mig_db):
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    leftover = _tables(mig_db) - {"alembic_version", "spatial_ref_sys"}
    assert leftover == set()
