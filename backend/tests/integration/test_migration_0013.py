"""0013: consent_policies.land_include_building_lots on a SCRATCH database
(``consent_migration_test``): 0012 -> 0013 -> 0012 -> 0013 with real-shaped rows; every existing
policy version gets false (the user's rule); no other row changes."""
from alembic import command
from sqlalchemy import create_engine, inspect, text

from tests.integration.test_migration import _cfg, mig_db  # noqa: F401 (fixture)
from tests.integration.test_migration_0012 import _counts, _seed_0011


def _cols(eng) -> set[str]:
    return {c["name"] for c in inspect(eng).get_columns("consent_policies")}


def test_0013_adds_the_flag_false_for_every_version_and_downgrades(mig_db):  # noqa: F811
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0011")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            _seed_0011(c)
            # a second (draft) version, so "every version" is more than one row
            c.execute(text("INSERT INTO consent_policies (id, version, approved, target_num, target_den, "
                           "target_op, joint_num, joint_den, area_requirement_applies) VALUES "
                           "(gen_random_uuid(), 2, false, 2, 3, 'GT', 3, 4, false)"))
        command.upgrade(cfg, "0012")
        with eng.connect() as c:
            before = _counts(c)
        assert "land_include_building_lots" not in _cols(eng)

        command.upgrade(cfg, "0013")
        insp = {c["name"]: c for c in inspect(eng).get_columns("consent_policies")}
        assert insp["land_include_building_lots"]["nullable"] is False
        with eng.connect() as c:
            assert _counts(c) == before  # no data row added or removed
            flags = c.execute(text("SELECT version, land_include_building_lots FROM consent_policies "
                                   "ORDER BY version")).all()
        assert [tuple(r) for r in flags] == [(1, False), (2, False)]
        with eng.begin() as c:  # a new row without the column gets the server default (false)
            c.execute(text("INSERT INTO consent_policies (id, version, approved, joint_num, joint_den, "
                           "area_requirement_applies) VALUES (gen_random_uuid(), 3, false, 3, 4, false)"))
            assert c.execute(text("SELECT land_include_building_lots FROM consent_policies "
                                  "WHERE version = 3")).scalar() is False
            c.execute(text("DELETE FROM consent_policies WHERE version = 3"))

        command.downgrade(cfg, "0012")
        assert "land_include_building_lots" not in _cols(eng)
        with eng.connect() as c:
            assert _counts(c) == before
        command.upgrade(cfg, "0013")  # and up again: same result
        with eng.connect() as c:
            assert _counts(c) == before
            assert c.execute(text("SELECT bool_or(land_include_building_lots) FROM consent_policies")
                             ).scalar() is False
    finally:
        eng.dispose()
