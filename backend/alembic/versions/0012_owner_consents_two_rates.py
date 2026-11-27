"""per-owner consent + two populations (건물 동의율 / 토지 동의율)

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-27 09:00:00.000000

User decisions (binding): consent is entered ONCE per owner and counts in both rates; the
engine builds a BUILDING population (BUILDING/UNIT ownerships) and a LAND population (LAND
ownerships) and derives each unit's result from its members' owner consents.

Schema
- owner_consents (new): one row per owner — intent, document_submitted/verified, confirmed_on,
  method, note, agreed_on, optimistic version, updated_by.
- consent_histories: + owner_id (no FK: history outlives a deleted provisional owner), voter_id
  becomes nullable; CHECK one of them is set.
- voter_unit_rows: + population (BUILDING | LAND; NULL = legacy "V-" unit), + the derived read
  model result / agree_count / verified_agree_count / official.
- consent_records (legacy, read-only from now on): + migrated_to_owners.
- consent_policies: + land_target_num / land_target_den / land_target_op (all NULL = no land
  target; NEVER seeded), + land_count_each_coowner (default false = statute).

Data migration (ACTIVE legacy units with a consent record only; inactive ones were already
superseded and stay as they are)
- single-owner unit, or PUBLIC unit (all records of one 재산관리청 = one agency decision): the
  record's intent / document_submitted / document_verified / confirmed_on / method / note /
  agreed_on / updated_by are copied to an owner_consents row of EVERY owner of the unit
  (version 1), the record is marked migrated_to_owners, and one consent_histories row per owner
  is written (owner_id + the legacy voter_id, before NULL, after = state + migrated_from).
- PRIVATE multi-owner (공유) unit: NOT copied. Which co-owner agreed is unknown (the legacy record
  holds only "n of m"), so nothing is inferred per owner; the owners start UNKNOWN (rows created
  by the next rebuild) and the legacy record — intent and joint counts unchanged — is listed for
  re-entry (데이터 검증 'legacy_joint_consents', 동의 대상자 관리 재검토 목록).
- owners that no longer exist are skipped. Legacy rows, records and histories are never deleted.

After upgrade run ``python -m app.cli recalc``: it deactivates every legacy "V-" unit, builds the
"B-"/"L-" units and writes a snapshot with building_rate / land_rate (older snapshots are read
as outdated/provisional until then).

Downgrade: drops owner_consents and every per-owner history row incl. the migration copies
(consent entered per owner after the upgrade is LOST — back up first), deletes the "B-"/"L-"
unit rows, restores the old columns. Legacy records/histories are as before the upgrade (only
the flag column is dropped). Legacy units deactivated by a rebuild after the upgrade stay
inactive until the old version's ``recalc`` reactivates them.
"""
import sqlalchemy as sa
from alembic import op

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- policy: land target + co-owner switch -------------------------------------------
    op.add_column('consent_policies', sa.Column('land_target_num', sa.Integer(), nullable=True))
    op.add_column('consent_policies', sa.Column('land_target_den', sa.Integer(), nullable=True))
    op.add_column('consent_policies', sa.Column('land_target_op', sa.String(length=3), nullable=True))
    op.add_column('consent_policies', sa.Column('land_count_each_coowner', sa.Boolean(),
                                                server_default=sa.false(), nullable=False))
    op.create_check_constraint(
        op.f('ck_consent_policies_land_target'), 'consent_policies',
        "(land_target_num IS NULL AND land_target_den IS NULL AND land_target_op IS NULL) OR "
        "(land_target_num IS NOT NULL AND land_target_den IS NOT NULL AND land_target_den > 0 AND land_target_num > 0 AND land_target_num <= land_target_den "
        "AND land_target_op IS NOT NULL AND land_target_op IN ('GTE', 'GT'))")

    # ---- voter units: population + derived read model ------------------------------------
    op.add_column('voter_unit_rows', sa.Column('population', sa.String(length=10), nullable=True))
    op.add_column('voter_unit_rows', sa.Column('result', sa.String(length=10), nullable=True))
    op.add_column('voter_unit_rows', sa.Column('agree_count', sa.Integer(), nullable=True))
    op.add_column('voter_unit_rows', sa.Column('verified_agree_count', sa.Integer(), nullable=True))
    op.add_column('voter_unit_rows', sa.Column('official', sa.Boolean(), nullable=True))
    op.create_check_constraint(
        op.f('ck_voter_unit_rows_population'), 'voter_unit_rows',
        "population IS NULL OR population IN ('BUILDING', 'LAND')")
    op.create_check_constraint(
        op.f('ck_voter_unit_rows_result'), 'voter_unit_rows',
        "result IS NULL OR result IN ('AGREE', 'DISAGREE', 'PENDING', 'UNKNOWN')")

    # ---- owner consents ----------------------------------------------------------------
    op.create_table(
        'owner_consents',
        sa.Column('owner_id', sa.UUID(), nullable=False),
        sa.Column('intent', sa.Enum('AGREE', 'DISAGREE', 'PENDING', 'UNKNOWN', name='intent',
                                    native_enum=False, create_constraint=False),
                  server_default='UNKNOWN', nullable=False),
        sa.Column('document_submitted', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('document_verified', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('confirmed_on', sa.Date(), nullable=True),
        sa.Column('method', sa.String(length=30), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('agreed_on', sa.Date(), nullable=True),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('updated_by', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("intent IN ('AGREE', 'DISAGREE', 'PENDING', 'UNKNOWN')",
                           name=op.f('ck_owner_consents_intent')),
        sa.ForeignKeyConstraint(['owner_id'], ['owners.id'], name=op.f('fk_owner_consents_owner_id_owners')),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], name=op.f('fk_owner_consents_updated_by_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_owner_consents')),
        sa.UniqueConstraint('owner_id', name=op.f('uq_owner_consents_owner_id')),
    )

    # ---- history: owner subject --------------------------------------------------------
    op.add_column('consent_histories', sa.Column('owner_id', sa.UUID(), nullable=True))
    op.create_index(op.f('ix_consent_histories_owner_id'), 'consent_histories', ['owner_id'])
    op.alter_column('consent_histories', 'voter_id', existing_type=sa.String(length=64), nullable=True)
    op.create_check_constraint(op.f('ck_consent_histories_subject'), 'consent_histories',
                               "voter_id IS NOT NULL OR owner_id IS NOT NULL")

    # ---- legacy records: migration flag ------------------------------------------------
    op.add_column('consent_records', sa.Column('migrated_to_owners', sa.Boolean(),
                                               server_default=sa.false(), nullable=False))

    _migrate_data()


def _migrate_data() -> None:
    """See the module docstring. Plain SQL over the legacy rows (no ORM / engine import, so the
    migration does not depend on application code that changes later)."""
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT u.voter_id, u.owner_ids, r.intent, r.document_submitted, r.document_verified, "
        "r.confirmed_on, r.method, r.note, r.agreed_on, r.updated_by, r.joint_agree_count, "
        "r.joint_total_count, r.version "
        "FROM voter_unit_rows u JOIN consent_records r ON r.voter_id = u.voter_id "
        "WHERE u.active AND u.population IS NULL ORDER BY u.voter_id")).mappings().all()
    kinds = {str(i): k for i, k in conn.execute(sa.text("SELECT id, kind FROM owners"))}
    for r in rows:
        owner_ids = [str(o) for o in (r["owner_ids"] or [])]
        live = [o for o in owner_ids if o in kinds]
        if not live or len(live) != len(owner_ids):
            continue  # an owner of this unit no longer exists: nothing safe to copy
        public = any(kinds[o] == 'PUBLIC' for o in live)
        if len(live) > 1 and not public:
            continue  # PRIVATE 공유 unit: never inferred per owner (re-entry list)
        state = {
            "intent": r["intent"], "document_submitted": r["document_submitted"],
            "document_verified": r["document_verified"],
            "confirmed_on": r["confirmed_on"].isoformat() if r["confirmed_on"] else None,
            "method": r["method"], "note": r["note"],
            "agreed_on": r["agreed_on"].isoformat() if r["agreed_on"] else None,
            "version": 1,
        }
        for oid in live:
            exists = conn.execute(sa.text("SELECT 1 FROM owner_consents WHERE owner_id = :o"),
                                  {"o": oid}).first()
            if exists:
                continue
            conn.execute(sa.text(
                "INSERT INTO owner_consents (id, owner_id, intent, document_submitted, "
                "document_verified, confirmed_on, method, note, agreed_on, version, updated_by) "
                "VALUES (gen_random_uuid(), :o, :intent, :sub, :ver, :conf, :method, :note, "
                ":agreed, 1, :by)"),
                {"o": oid, "intent": r["intent"], "sub": r["document_submitted"],
                 "ver": r["document_verified"], "conf": r["confirmed_on"], "method": r["method"],
                 "note": r["note"], "agreed": r["agreed_on"], "by": r["updated_by"]})
            after = {**state, "migrated_from_voter_id": r["voter_id"],
                     "migrated_from_version": r["version"], "migration": "0012", "system": True}
            conn.execute(sa.text(
                "INSERT INTO consent_histories (id, voter_id, owner_id, before, after, changed_by, "
                "changed_at) VALUES (gen_random_uuid(), :v, :o, NULL, CAST(:after AS JSONB), NULL, "
                "clock_timestamp())"),
                {"v": r["voter_id"], "o": oid, "after": _json(after)})
        conn.execute(sa.text(
            "UPDATE consent_records SET migrated_to_owners = true WHERE voter_id = :v"),
            {"v": r["voter_id"]})


def _json(obj) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def downgrade() -> None:
    conn = op.get_bind()
    # every per-owner history row goes (owner-only rows cannot exist once voter_id is NOT NULL
    # again; the 0012 migration copies are removed too, so the legacy history is exactly as it
    # was before the upgrade). Per-owner consent entered after the upgrade is LOST: back up.
    conn.execute(sa.text("DELETE FROM consent_histories WHERE owner_id IS NOT NULL"))
    op.drop_constraint(op.f('ck_consent_histories_subject'), 'consent_histories', type_='check')
    op.drop_index(op.f('ix_consent_histories_owner_id'), table_name='consent_histories')
    op.drop_column('consent_histories', 'owner_id')
    op.alter_column('consent_histories', 'voter_id', existing_type=sa.String(length=64), nullable=False)
    op.drop_table('owner_consents')
    op.drop_column('consent_records', 'migrated_to_owners')
    # the population units were made by the new engine; their history rows are owner rows (gone)
    conn.execute(sa.text("DELETE FROM voter_unit_rows WHERE population IS NOT NULL"))
    op.drop_constraint(op.f('ck_voter_unit_rows_result'), 'voter_unit_rows', type_='check')
    op.drop_constraint(op.f('ck_voter_unit_rows_population'), 'voter_unit_rows', type_='check')
    for col in ('official', 'verified_agree_count', 'agree_count', 'result', 'population'):
        op.drop_column('voter_unit_rows', col)
    op.drop_constraint(op.f('ck_consent_policies_land_target'), 'consent_policies', type_='check')
    for col in ('land_count_each_coowner', 'land_target_op', 'land_target_den', 'land_target_num'):
        op.drop_column('consent_policies', col)
