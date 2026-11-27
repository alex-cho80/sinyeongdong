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
    "consent_policies", "voter_unit_rows", "consent_records", "owner_consents",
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


# ---- frozen revisions (I7.4) ------------------------------------------------------------------
FROZEN = {
    "0001_initial.py": "4d5ecb7615ccfc287acf35498e6fdcbd4a9147265a713ca02b72bb65030b3587",
    "0002_boundary_versions.py": "0c17cd0d2e70d6f64175aff9c495e98fd07b7caf5108e576d01db07ae1a77422",
}


def test_frozen_migrations_are_unchanged():
    """0001/0002 run on deployed databases: edits must go into a NEW revision."""
    import hashlib

    for name, digest in FROZEN.items():
        data = (BACKEND_DIR / "alembic" / "versions" / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, f"{name} was edited: add a new revision"


# ---- 0003 data migration: decimals -> exact fractions (I2) ------------------------------------
def test_0003_converts_decimal_ratios_to_fractions_and_back(mig_db):
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0002")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            c.execute(text(
                "INSERT INTO consent_policies (id, version, approved, target_ratio, target_op, "
                "joint_rep_threshold, area_requirement_applies) VALUES "
                "(gen_random_uuid(), 1, true, 0.666667, 'GTE', 0.75, false), "
                "(gen_random_uuid(), 2, false, NULL, 'GT', 0.666667, false)"))
            c.execute(text(
                "INSERT INTO voter_unit_rows (id, voter_id, owner_ids, asset_ids, policy_version) "
                "VALUES (gen_random_uuid(), 'V-1', '[]', '[]', 1), "
                "(gen_random_uuid(), 'V-2', '[]', '[]', 1)"))
            c.execute(text(
                "INSERT INTO consent_records (id, voter_id, joint_agree_ratio) VALUES "
                "(gen_random_uuid(), 'V-1', 0.666667), (gen_random_uuid(), 'V-2', NULL)"))
        command.upgrade(cfg, "0003")
        with eng.connect() as c:
            pol = c.execute(text("SELECT version, target_num, target_den, joint_num, joint_den "
                                 "FROM consent_policies ORDER BY version")).all()
            assert [tuple(r) for r in pol] == [(1, 2, 3, 3, 4), (2, None, None, 2, 3)]
            rec = c.execute(text("SELECT voter_id, joint_agree_count, joint_total_count "
                                 "FROM consent_records ORDER BY voter_id")).all()
            assert [tuple(r) for r in rec] == [("V-1", 2, 3), ("V-2", None, None)]
        command.downgrade(cfg, "0002")
        with eng.connect() as c:
            pol = c.execute(text("SELECT target_ratio::text, joint_rep_threshold::text "
                                 "FROM consent_policies ORDER BY version")).all()
            assert [tuple(r) for r in pol] == [("0.666667", "0.750000"), (None, "0.666667")]
            assert c.execute(text("SELECT joint_agree_ratio::text FROM consent_records "
                                  "WHERE voter_id = 'V-1'")).scalar() == "0.666667"
    finally:
        eng.dispose()


# ---- 0006: parcel list source + confirmation status ------------------------------------------
def test_0006_existing_lists_become_unconfirmed_and_downgrade_is_clean(mig_db):
    from sqlalchemy.exc import IntegrityError

    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0005")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            c.execute(text("INSERT INTO districts (id, name) VALUES (gen_random_uuid(), '구역')"))
            c.execute(text("INSERT INTO parcels (id, pnu) VALUES (gen_random_uuid(), '1111018200100010000')"))
            c.execute(text("INSERT INTO district_parcels (id, district_id, parcel_id) "
                           "SELECT gen_random_uuid(), d.id, p.id FROM districts d, parcels p"))
        command.upgrade(cfg, "0006")
        with eng.connect() as c:
            row = c.execute(text("SELECT parcel_list_status, parcel_list_source, "
                                 "parcel_list_confirmed_at FROM districts")).one()
            assert tuple(row) == ("UNCONFIRMED", None, None)
        for bad in ("UPDATE districts SET parcel_list_status = 'MAYBE'",
                    "UPDATE districts SET parcel_list_status = 'CONFIRMED'"):  # no note/date
            with pytest.raises(IntegrityError), eng.begin() as c:
                c.execute(text(bad))
        with eng.begin() as c:
            c.execute(text("UPDATE districts SET parcel_list_status = 'CONFIRMED', "
                           "parcel_list_confirmed_at = now(), parcel_list_confirm_note = '공문 1'"))
        command.downgrade(cfg, "0005")
        cols = {c["name"] for c in inspect(eng).get_columns("districts")}
        assert not {c for c in cols if c.startswith("parcel_list_")}
        with eng.connect() as c:
            assert c.execute(text("SELECT count(*) FROM district_parcels")).scalar() == 1
    finally:
        eng.dispose()


# ---- 0007: building name source ----------------------------------------------------------------
def test_0007_backfills_name_source_from_row_source_and_downgrades(mig_db):
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0006")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            for rid, name, src in (("R1", "등기빌라", "API"), ("R2", "직접입력", "MANUAL"),
                                   ("R3", "파일", "IMPORT"), ("R4", None, "API"), ("R5", "  ", "API")):
                c.execute(text("INSERT INTO buildings (id, register_id, name, source) "
                               "VALUES (gen_random_uuid(), :r, :n, :s)"), {"r": rid, "n": name, "s": src})
        command.upgrade(cfg, "0007")
        with eng.connect() as c:
            got = dict(c.execute(text("SELECT register_id, name_source FROM buildings")).all())
        assert got == {"R1": "REGISTER", "R2": "MANUAL", "R3": "IMPORT", "R4": None, "R5": None}
        with eng.begin() as c:
            c.execute(text(
                "INSERT INTO parcels (id, pnu, geom) VALUES (gen_random_uuid(), '1111018600100010000', "
                "ST_GeomFromText('MULTIPOLYGON(((126.96 37.60,126.961 37.60,126.961 37.601,126.96 37.60)))', 4326)), "
                "(gen_random_uuid(), '1111018600100020000', NULL)"))
        command.upgrade(cfg, "0008")
        with eng.connect() as c:
            got = dict(c.execute(text("SELECT pnu, geom_source FROM parcels")).all())
        assert got == {"1111018600100010000": "FILE", "1111018600100020000": None}
        command.downgrade(cfg, "0007")
        assert "geom_source" not in {c["name"] for c in inspect(eng).get_columns("parcels")}
        command.downgrade(cfg, "0006")
        cols = {c["name"] for c in inspect(eng).get_columns("buildings")}
        assert "name_source" not in cols
    finally:
        eng.dispose()


# ---- 0009: API_ADDRESS_LOT name source (owner-approved lot-unique rule) ------------------------
def test_0009_allows_api_address_lot_and_downgrade_clears_those_estimates(mig_db):
    from sqlalchemy.exc import IntegrityError

    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0008")
    eng = create_engine(mig_db)
    ins = text("INSERT INTO buildings (id, register_id, name, source, name_source) "
               "VALUES (gen_random_uuid(), :r, :n, 'API', :s)")
    try:
        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(ins, {"r": "L0", "n": "추정", "s": "API_ADDRESS_LOT"})
        command.upgrade(cfg, "0009")
        with eng.begin() as c:
            c.execute(ins, {"r": "L1", "n": "추정빌라", "s": "API_ADDRESS_LOT"})
            c.execute(ins, {"r": "L2", "n": "정확빌라", "s": "API_ADDRESS"})
        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(ins, {"r": "L3", "n": "x", "s": "GUESS"})
        command.downgrade(cfg, "0008")
        with eng.connect() as c:
            got = {r[0]: (r[1], r[2]) for r in c.execute(
                text("SELECT register_id, name, name_source FROM buildings")).all()}
        assert got == {"L1": (None, None), "L2": ("정확빌라", "API_ADDRESS")}
    finally:
        eng.dispose()


# ---- 0010: parcel co-owner reference (공유지연명, counts only) --------------------------------
def test_0010_adds_co_owner_reference_columns_with_checks_and_downgrades(mig_db):
    from sqlalchemy.exc import IntegrityError

    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0010")
    eng = create_engine(mig_db)
    try:
        cols = {c["name"] for c in inspect(eng).get_columns("parcels")}
        assert {"parcel_co_owner_count", "parcel_ownership_class", "parcel_owner_ref_at",
                "parcel_owner_ref_source"} <= cols
        ins = ("INSERT INTO parcels (id, pnu, parcel_co_owner_count, parcel_ownership_class, "
               "parcel_owner_ref_at, parcel_owner_ref_source) VALUES (gen_random_uuid(), :p, :n, :c, {at}, :s)")
        with eng.begin() as c:
            c.execute(text(ins.format(at="now()")), {"p": "1" * 19, "n": 3, "c": "INDIVIDUAL", "s": "API_VWORLD_CNRDLN"})
            c.execute(text(ins.format(at="now()")), {"p": "2" * 19, "n": None, "c": None, "s": "API_VWORLD_CNRDLN"})
            c.execute(text(ins.format(at="NULL")), {"p": "3" * 19, "n": None, "c": None, "s": None})
        for p, n, cl, at, src in (("4" * 19, -1, "INDIVIDUAL", "now()", "API_VWORLD_CNRDLN"),
                                  ("5" * 19, 2, "GUESS", "now()", "API_VWORLD_CNRDLN"),
                                  ("6" * 19, 2, "INDIVIDUAL", "now()", "SOMEWHERE"),
                                  ("7" * 19, 2, "INDIVIDUAL", "NULL", None),
                                  ("8" * 19, None, None, "now()", None)):
            with pytest.raises(IntegrityError), eng.begin() as c:
                c.execute(text(ins.format(at=at)), {"p": p, "n": n, "c": cl, "s": src})
        command.downgrade(cfg, "0009")
        cols = {c["name"] for c in inspect(eng).get_columns("parcels")}
        assert not {c for c in cols if c.startswith("parcel_")}
        with eng.connect() as c:
            assert c.execute(text("SELECT count(*) FROM parcels")).scalar() == 3
    finally:
        eng.dispose()


# ---- 0011: provisional owners (세대 동의 입력, user ruling (G)) -----------------------------------
def test_0011_adds_is_provisional_default_false_and_downgrades(mig_db):
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0010")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            c.execute(text("INSERT INTO owners (id, display_name) VALUES (gen_random_uuid(), '기존 소유자')"))
        command.upgrade(cfg, "0011")
        with eng.connect() as c:
            assert c.execute(text("SELECT is_provisional FROM owners")).scalar() is False
        with eng.begin() as c:
            c.execute(text("INSERT INTO owners (id, display_name, is_provisional) "
                           "VALUES (gen_random_uuid(), '임시', true)"))
        assert "ix_owners_provisional" in {i["name"] for i in inspect(eng).get_indexes("owners")}
        command.downgrade(cfg, "0010")
        assert "is_provisional" not in {c["name"] for c in inspect(eng).get_columns("owners")}
        with eng.connect() as c:
            assert c.execute(text("SELECT count(*) FROM owners")).scalar() == 2
    finally:
        eng.dispose()
