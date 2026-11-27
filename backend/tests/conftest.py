import os

os.environ["APP_ENV"] = "test"
# The suite tests the CODE defaults, not the operator's .env (the dev stack may set PUBLIC_MIN_CELL=1 —
# option C, docs/12 §3a). Tests that need another value set it explicitly.
os.environ["PUBLIC_MIN_CELL"] = "5"
os.environ.pop("PUBLIC_RATE_BAND_ENABLED", None)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

TEST_DB = "consent_test"
REPO_SKIP_MARK = "repository not mounted"


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    """SEC2: make skipped repo-wide security scans impossible to miss in a plain run."""
    skipped = [r for r in terminalreporter.stats.get("skipped", [])
               if REPO_SKIP_MARK in str(getattr(r, "longrepr", ""))]
    if skipped:
        terminalreporter.write_sep(
            "!", f"{len(skipped)} repo-wide security scans SKIPPED (repository not mounted)",
            red=True, bold=True)
        terminalreporter.write_line(
            "These are NOT a pass. Run the release gate: scripts/security-checks.sh (or `make security`),")
        terminalreporter.write_line(
            "which mounts the repository and sets REQUIRE_REPO_SCAN=1 so a skip becomes a failure.")


def _test_url() -> str:
    base = make_url(os.environ["DATABASE_URL"])
    return base.set(database=TEST_DB).render_as_string(hide_password=False)


def _ensure_test_db() -> None:
    admin_url = make_url(os.environ["DATABASE_URL"]).set(database="postgres")
    eng = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        if not c.execute(
            text("SELECT 1 FROM pg_database WHERE datname=:n"), {"n": TEST_DB}
        ).scalar():
            c.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
    eng.dispose()
    t = create_engine(_test_url(), isolation_level="AUTOCOMMIT")
    with t.connect() as c:
        # Fresh schema every session so migration edits are always applied.
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    t.dispose()


def _migrate_test_db() -> None:
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", _test_url().replace("%", "%%"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def engine():
    _ensure_test_db()
    _migrate_test_db()
    os.environ["DATABASE_URL"] = _test_url()
    from app.config import get_settings

    get_settings.cache_clear()
    eng = create_engine(_test_url())
    yield eng
    eng.dispose()


@pytest.fixture
def db_session(engine):
    conn = engine.connect()
    trans = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    trans.rollback()
    conn.close()


@pytest.fixture
def client(db_session):
    from app.db import get_session
    from app.main import app

    app.dependency_overrides[get_session] = lambda: db_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
