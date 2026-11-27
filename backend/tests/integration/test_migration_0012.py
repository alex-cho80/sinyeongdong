"""0012: per-owner consent + two populations (data migration) on a SCRATCH database
(``consent_migration_test``) with real-shaped 0011 rows; record counts before/after/downgrade."""
import json
from datetime import date

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from tests.integration.test_migration import _cfg, _tables, mig_db  # noqa: F401 (fixture)

MIGRATED = {"A", "B", "E", "F", "G", "H"}


def _seed_0011(c):
    """Rows as the 0011 application wrote them: owners, assets, ownerships, legacy "V-" voter
    units with consent records and histories, an approved policy, a legacy snapshot."""
    ids = {k: c.execute(text("SELECT gen_random_uuid()")).scalar() for k in
           ("u", "A", "B", "C", "D", "E", "F", "G", "H", "p1", "p2", "b1", "b2", "unit1")}
    c.execute(text("INSERT INTO users (id, email, password_hash, role) "
                   "VALUES (:u, 'de@example.org', 'x', 'DATA_ENTRY')"), ids)
    for k, name, kind, agency, prov in (
            ("A", "김호", "PRIVATE", None, False), ("B", "이단독", "PRIVATE", None, False),
            ("C", "공유갑", "PRIVATE", None, False), ("D", "공유을", "PRIVATE", None, False),
            ("E", "종로구청", "PUBLIC", "AG1", False), ("F", "종로구(도로)", "PUBLIC", "AG1", False),
            ("G", "박단일", "PRIVATE", None, False), ("H", "빌라 101호 소유자(미확인)", "PRIVATE", None, True)):
        c.execute(text("INSERT INTO owners (id, display_name, kind, agency_id, is_provisional) "
                       "VALUES (:i, :n, :k, :a, :p)"),
                  {"i": ids[k], "n": name, "k": kind, "a": agency, "p": prov})
    c.execute(text("INSERT INTO parcels (id, pnu) VALUES (:p1, '1111018200100010000'), "
                   "(:p2, '1111018200100020000')"), ids)
    c.execute(text("INSERT INTO buildings (id, register_id) VALUES (:b1, 'R-1'), (:b2, 'R-2')"), ids)
    c.execute(text("INSERT INTO building_parcels (id, building_id, parcel_id) VALUES "
                   "(gen_random_uuid(), :b1, :p1), (gen_random_uuid(), :b2, :p2)"), ids)
    c.execute(text("INSERT INTO building_units (id, building_id, ho) VALUES (:unit1, :b1, '101')"), ids)
    for o, at, a in (("A", "UNIT", "unit1"), ("B", "BUILDING", "b2"), ("B", "LAND", "p2"),
                     ("C", "LAND", "p1"), ("D", "LAND", "p1"), ("E", "LAND", "p1"),
                     ("F", "LAND", "p2"), ("G", "LAND", "p2"), ("H", "UNIT", "unit1")):
        c.execute(text("INSERT INTO ownerships (id, owner_id, asset_type, asset_id, share_num, "
                       "share_den, verified) VALUES (gen_random_uuid(), :o, :t, :a, 1, 1, true)"),
                  {"o": ids[o], "t": at, "a": ids[a]})
    units = [  # voter_id, owners, active, intent, submitted, verified, joint (a, t), method
        ("V-aaaaaaaaaaaa", ["A"], True, "AGREE", True, True, None, "방문"),
        ("V-bbbbbbbbbbbb", ["B"], True, "DISAGREE", False, False, None, None),
        ("V-cdcdcdcdcdcd", ["C", "D"], True, "AGREE", True, False, (1, 2), "우편"),
        ("V-efefefefefef", ["E", "F"], True, "PENDING", False, False, None, None),
        ("V-gggggggggggg", ["G"], True, "UNKNOWN", False, False, None, None),
        ("V-gold00000000", ["G"], False, "AGREE", False, False, None, None),   # superseded earlier
        ("V-hhhhhhhhhhhh", ["H"], True, "AGREE", False, False, None, None),
        ("V-xxxxxxxxxxxx", ["ghost"], True, "AGREE", False, False, None, None),  # owner deleted
    ]
    for vid, owners, active, intent, sub, ver, joint, method in units:
        oids = [str(ids[o]) if o in ids else "00000000-0000-0000-0000-00000000dead" for o in owners]
        c.execute(text("INSERT INTO voter_unit_rows (id, voter_id, owner_ids, asset_ids, "
                       "policy_version, active) VALUES (gen_random_uuid(), :v, CAST(:o AS JSONB), "
                       "'[]', 1, :a)"), {"v": vid, "o": json.dumps(oids), "a": active})
        agree = intent == "AGREE"
        c.execute(text(
            "INSERT INTO consent_records (id, voter_id, intent, document_submitted, document_verified, "
            "confirmed_on, method, note, agreed_on, joint_agree_count, joint_total_count, version, "
            "updated_by) VALUES (gen_random_uuid(), :v, :i, :s, :ve, :conf, :m, :n, :ag, :ja, :jt, "
            ":ver, :u)"),
            {"v": vid, "i": intent, "s": sub, "ve": ver, "conf": date(2026, 10, 1) if agree else None,
             "m": method, "n": "메모" if method else None, "ag": date(2026, 10, 1) if agree else None,
             "ja": joint[0] if joint else None, "jt": joint[1] if joint else None,
             "ver": 3 if intent != "UNKNOWN" else 1, "u": ids["u"] if intent != "UNKNOWN" else None})
        if intent != "UNKNOWN":
            c.execute(text("INSERT INTO consent_histories (id, voter_id, before, after, changed_by) "
                           "VALUES (gen_random_uuid(), :v, NULL, CAST(:a AS JSONB), :u)"),
                      {"v": vid, "a": json.dumps({"intent": intent}), "u": ids["u"]})
    c.execute(text("INSERT INTO consent_policies (id, version, approved, target_num, target_den, "
                   "target_op, joint_num, joint_den, area_requirement_applies) VALUES "
                   "(gen_random_uuid(), 1, true, 3, 4, 'GTE', 3, 4, false)"))
    c.execute(text("INSERT INTO calculation_snapshots (id, as_of, policy_version, input_hash, result) "
                   "VALUES (gen_random_uuid(), now(), 1, 'x', CAST(:r AS JSONB))"),
              {"r": json.dumps({"denominator": 6, "intent_rate_float": 0.5, "blockers": []})})
    return ids


def _counts(c):
    return {t: c.execute(text(f"SELECT count(*) FROM {t}")).scalar()
            for t in ("consent_records", "consent_histories", "voter_unit_rows", "owners",
                      "ownerships", "calculation_snapshots", "consent_policies")}


def test_0012_migrates_single_owner_and_agency_records_keeps_joint_and_downgrades(mig_db):  # noqa: F811
    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0011")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            ids = _seed_0011(c)
        with eng.connect() as c:
            before = _counts(c)
            hist_before = [tuple(r) for r in c.execute(text(
                "SELECT id, voter_id, after FROM consent_histories ORDER BY id")).all()]
        assert before["consent_records"] == 8 and before["consent_histories"] == 7

        command.upgrade(cfg, "0012")
        with eng.connect() as c:
            after = _counts(c)
            oc = {str(r.owner_id): r for r in c.execute(text("SELECT * FROM owner_consents")).all()}
            migrated = dict(c.execute(text(
                "SELECT voter_id, migrated_to_owners FROM consent_records")).all())
            new_hist = c.execute(text(
                "SELECT voter_id, owner_id, before, after, changed_by FROM consent_histories "
                "WHERE owner_id IS NOT NULL ORDER BY voter_id, owner_id")).all()
            pol = c.execute(text("SELECT land_target_num, land_target_den, land_target_op, "
                                 "land_count_each_coowner FROM consent_policies")).one()
            pops = c.execute(text("SELECT DISTINCT population FROM voter_unit_rows")).scalars().all()
            cd = c.execute(text("SELECT intent, joint_agree_count, joint_total_count, version "
                                "FROM consent_records WHERE voter_id = 'V-cdcdcdcdcdcd'")).one()
        # nothing legacy deleted; exactly one history row per migrated owner
        assert {k: v for k, v in after.items() if k != "consent_histories"} == \
               {k: v for k, v in before.items() if k != "consent_histories"}
        assert after["consent_histories"] == before["consent_histories"] + len(MIGRATED)
        assert set(oc) == {str(ids[k]) for k in MIGRATED}
        a = oc[str(ids["A"])]
        assert (a.intent, a.document_submitted, a.document_verified, a.confirmed_on, a.method,
                a.note, a.agreed_on, a.updated_by, a.version) == \
               ("AGREE", True, True, date(2026, 10, 1), "방문", "메모", date(2026, 10, 1), ids["u"], 1)
        assert oc[str(ids["B"])].intent == "DISAGREE" and oc[str(ids["G"])].intent == "UNKNOWN"
        assert oc[str(ids["H"])].intent == "AGREE"
        # PUBLIC agency unit: the agency's decision copied to every record of the agency
        assert oc[str(ids["E"])].intent == oc[str(ids["F"])].intent == "PENDING"
        # PRIVATE 공유 unit: never inferred per owner; its legacy record is unchanged
        assert str(ids["C"]) not in oc and str(ids["D"]) not in oc
        assert tuple(cd) == ("AGREE", 1, 2, 3)
        assert migrated == {"V-aaaaaaaaaaaa": True, "V-bbbbbbbbbbbb": True,
                            "V-cdcdcdcdcdcd": False, "V-efefefefefef": True,
                            "V-gggggggggggg": True, "V-gold00000000": False,
                            "V-hhhhhhhhhhhh": True, "V-xxxxxxxxxxxx": False}
        assert len(new_hist) == len(MIGRATED)
        for vid, _oid, b, af, by in new_hist:
            assert b is None and by is None and af["migrated_from_voter_id"] == vid
            assert af["system"] is True and af["migration"] == "0012"
        assert tuple(pol) == (None, None, None, False)  # the land target is never seeded
        assert pops == [None]  # population units come from `app.cli recalc`, not the migration

        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(text("INSERT INTO owner_consents (id, owner_id) VALUES (gen_random_uuid(), :o)"),
                      {"o": ids["A"]})
        with pytest.raises(IntegrityError), eng.begin() as c:
            c.execute(text("INSERT INTO consent_histories (id, after) VALUES (gen_random_uuid(), '{}')"))
        with pytest.raises(IntegrityError), eng.begin() as c:  # a land target needs its operator
            c.execute(text("UPDATE consent_policies SET land_target_num = 3, land_target_den = 10"))

        command.downgrade(cfg, "0011")
        assert "owner_consents" not in _tables(mig_db)
        with eng.connect() as c:
            assert _counts(c) == before
            assert [tuple(r) for r in c.execute(text(
                "SELECT id, voter_id, after FROM consent_histories ORDER BY id")).all()] == hist_before
        assert "migrated_to_owners" not in {
            x["name"] for x in inspect(eng).get_columns("consent_records")}
        command.upgrade(cfg, "0012")  # and up again: same result
        with eng.connect() as c:
            assert c.execute(text("SELECT count(*) FROM owner_consents")).scalar() == len(MIGRATED)
            assert _counts(c)["consent_histories"] == before["consent_histories"] + len(MIGRATED)
    finally:
        eng.dispose()


def test_0012_then_rebuild_builds_two_populations_and_supersedes_legacy(mig_db):  # noqa: F811
    """After the migration, the app's rebuild (what `app.cli recalc` runs) deactivates the legacy
    units (records kept), builds B-/L- units, and one owner consent counts in both rates."""
    from sqlalchemy.orm import Session

    from app.services.consent_service import rebuild_voter_units, recalculate

    cfg = _cfg(mig_db)
    command.upgrade(cfg, "0011")
    eng = create_engine(mig_db)
    try:
        with eng.begin() as c:
            ids = _seed_0011(c)
        command.upgrade(cfg, "head")
        with Session(eng) as s:
            rebuild_voter_units(s)
            default = recalculate(s).result
            s.commit()
        # (0013) by default the 토지 population is the parcels WITHOUT a building: p1 and p2 both
        # carry a building, so no land unit exists and the land rate has no denominator
        assert default["land_rate"]["denominator"] == 0
        assert default["land_rate"]["land_basis"] == "BUILDINGLESS"
        assert default["building_rate"]["denominator"] == 2
        # the pre-0013 reading (owners of the lots under buildings counted) via the policy flag
        with eng.begin() as c:
            c.execute(text("UPDATE consent_policies SET land_include_building_lots = true"))
        with Session(eng) as s:
            rebuild_voter_units(s)
            res = recalculate(s).result
            s.commit()
        assert res["land_rate"]["land_basis"] == "ALL_LOTS"
        with eng.connect() as c:
            legacy_active = c.execute(text(
                "SELECT count(*) FROM voter_unit_rows WHERE population IS NULL AND active")).scalar()
            recs = c.execute(text("SELECT count(*) FROM consent_records")).scalar()
            c_intent = c.execute(text("SELECT intent FROM owner_consents WHERE owner_id = :o"),
                                 {"o": ids["C"]}).scalar()
        assert legacy_active == 0 and recs == 8
        assert c_intent == "UNKNOWN"  # created by the rebuild, never inferred
        b, land = res["building_rate"], res["land_rate"]
        # building: unit1 (A + H co-own the 호 -> one unit) + R-2 (B)
        assert b["denominator"] == 2
        assert b["counts_by_result"]["DISAGREE"] == 1  # B
        # land: p1 = C, D (one PRIVATE unit) and E; p2 = B, G (PRIVATE, one unit) and F; E and F
        # are the same agency AG1 -> ONE agency unit across both lots
        assert land["denominator"] == 3
        assert land["counts_by_result"]["PENDING"] == 1  # agency AG1
        assert "denominator" not in res  # no combined rate
    finally:
        eng.dispose()
