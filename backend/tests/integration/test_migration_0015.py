"""0015: api_connections.service_kind accepts GITHUB_PAGES (docs/21) on a SCRATCH database;
downgrade removes such rows (the old CHECK cannot hold them) and nothing else."""
import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.integration.test_migration import _cfg, mig_db  # noqa: F401 (fixture)

INS = ("INSERT INTO api_connections (id, service_kind, service_name, enabled) "
       "VALUES (gen_random_uuid(), :k, 'x', false)")


def test_0015_service_kind_github_pages(mig_db):  # noqa: F811
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0014")
    eng = create_engine(mig_db)
    try:
        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(text(INS), {"k": "GITHUB_PAGES"})
        with eng.begin() as c:
            c.execute(text(INS), {"k": "MOCK"})
        command.upgrade(cfg, "0015")
        with eng.begin() as c:
            c.execute(text(INS), {"k": "GITHUB_PAGES"})
        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(text(INS), {"k": "NOPE"})
        command.downgrade(cfg, "0014")
        with eng.connect() as c:
            kinds = sorted(r[0] for r in c.execute(text("SELECT service_kind FROM api_connections")))
        assert kinds == ["MOCK"]
        command.upgrade(cfg, "0015")
    finally:
        eng.dispose()
