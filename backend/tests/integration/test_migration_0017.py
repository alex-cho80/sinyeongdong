"""0017: consent_policies.interim_target_num / interim_target_den on a SCRATCH database — additive
only: every existing version gets no interim target (NULL), no other row changes; the check refuses
an interim target not strictly below the final one; downgrade drops just the new columns."""
import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from tests.integration.test_migration import _cfg, mig_db  # noqa: F401 (fixture)
from tests.integration.test_migration_0012 import _counts, _seed_0011

NEW = {"interim_target_num", "interim_target_den"}


def _cols(eng) -> set[str]:
    return {c["name"] for c in inspect(eng).get_columns("consent_policies")}


def _insert(c, version, inum, iden, tnum=3, tden=4):
    c.execute(text("INSERT INTO consent_policies (id, version, approved, target_num, target_den, "
                   "target_op, joint_num, joint_den, area_requirement_applies, interim_target_num, "
                   "interim_target_den) VALUES (gen_random_uuid(), :v, false, :tn, :td, 'GTE', 3, 4, "
                   "false, :n, :d)"), {"v": version, "n": inum, "d": iden, "tn": tnum, "td": tden})


def test_0017_adds_nullable_interim_columns_and_downgrades(mig_db):  # noqa: F811
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0011")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            _seed_0011(c)
        command.upgrade(cfg, "0016")
        with eng.connect() as c:
            before = _counts(c)
            pol_before = c.execute(text("SELECT version, target_num, target_den, target_op "
                                        "FROM consent_policies ORDER BY version")).all()
        assert not (NEW & _cols(eng))

        command.upgrade(cfg, "0017")
        insp = {c["name"]: c for c in inspect(eng).get_columns("consent_policies")}
        assert insp["interim_target_num"]["nullable"] is True
        assert insp["interim_target_den"]["nullable"] is True
        with eng.connect() as c:
            assert _counts(c) == before
            assert c.execute(text("SELECT version, target_num, target_den, target_op "
                                  "FROM consent_policies ORDER BY version")).all() == pol_before
            assert c.execute(text("SELECT count(*) FROM consent_policies WHERE interim_target_num "
                                  "IS NOT NULL OR interim_target_den IS NOT NULL")).scalar() == 0
        with eng.begin() as c:  # a valid interim target below the final one
            _insert(c, 90, 51, 100)
            c.execute(text("DELETE FROM consent_policies WHERE version = 90"))
        with eng.begin() as c:  # big fractions do not overflow int4 in the check (bigint products)
            _insert(c, 91, 999_998, 1_000_000, tnum=999_999, tden=1_000_000)
            c.execute(text("DELETE FROM consent_policies WHERE version = 91"))
        for bad in ((3, 4), (4, 5), (51, None), (0, 100)):
            with pytest.raises(IntegrityError), eng.begin() as c:
                _insert(c, 92, *bad)
        with pytest.raises(IntegrityError), eng.begin() as c:  # interim without a final target
            _insert(c, 93, 1, 2, tnum=None, tden=None)

        command.downgrade(cfg, "0016")
        assert not (NEW & _cols(eng))
        with eng.connect() as c:
            assert _counts(c) == before
        command.upgrade(cfg, "0017")
        assert NEW <= _cols(eng)
    finally:
        eng.dispose()
