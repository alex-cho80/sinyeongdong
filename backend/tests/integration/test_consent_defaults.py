import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.engine.types import Intent
from app.models import ConsentRecord, VoterUnitRow


def _voter(db_session):
    db_session.add(
        VoterUnitRow(voter_id="v-1", owner_ids=[], asset_ids=[], policy_version=0)
    )
    db_session.flush()


def test_consent_intent_defaults_to_unknown(db_session):
    _voter(db_session)
    rec = ConsentRecord(voter_id="v-1")
    db_session.add(rec)
    db_session.flush()
    assert rec.intent == Intent.UNKNOWN
    assert db_session.execute(
        text("SELECT intent FROM consent_records WHERE voter_id='v-1'")
    ).scalar() == "UNKNOWN"


def test_consent_intent_server_default_is_unknown(db_session):
    _voter(db_session)
    db_session.execute(text("INSERT INTO consent_records (id, voter_id) "
                            "VALUES (gen_random_uuid(), 'v-1')"))
    assert db_session.execute(
        text("SELECT intent FROM consent_records")
    ).scalar() == "UNKNOWN"


def test_consent_intent_check_rejects_other_values(db_session):
    _voter(db_session)
    with pytest.raises(IntegrityError):
        db_session.execute(text("INSERT INTO consent_records (id, voter_id, intent) "
                                "VALUES (gen_random_uuid(), 'v-1', 'MAYBE')"))


def test_owner_consent_defaults_and_checks(db_session):
    """(0012) the per-owner record: UNKNOWN by default, version 1, intent CHECK, one per owner."""
    db_session.execute(text("INSERT INTO owners (id, display_name) VALUES "
                            "('00000000-0000-0000-0000-0000000000a1', '갑')"))
    db_session.execute(text("INSERT INTO owner_consents (id, owner_id) VALUES "
                            "(gen_random_uuid(), '00000000-0000-0000-0000-0000000000a1')"))
    assert tuple(db_session.execute(text(
        "SELECT intent, version, document_verified FROM owner_consents")).one()) == ("UNKNOWN", 1, False)
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(text("INSERT INTO owner_consents (id, owner_id) VALUES "
                                "(gen_random_uuid(), '00000000-0000-0000-0000-0000000000a1')"))
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(text("UPDATE owner_consents SET intent = 'MAYBE'"))


def test_geometry_columns_are_multipolygon(db_session):
    rows = db_session.execute(text(
        "SELECT f_table_name, type FROM geometry_columns "
        "WHERE f_table_name IN ('parcels','district_boundaries') ORDER BY 1"
    )).all()
    assert [tuple(r) for r in rows] == [
        ("district_boundaries", "MULTIPOLYGON"), ("parcels", "MULTIPOLYGON")]
