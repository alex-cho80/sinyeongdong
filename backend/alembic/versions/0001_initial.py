# FROZEN (2026-11-27): applied to deployed databases. Never edit this file; schema changes go
# into a NEW revision (0003+). tests/integration/test_migration.py pins its SHA-256.
"""initial

Revision ID: 0001
Revises: 
Create Date: 2026-11-26 06:57:48.909824
"""
from alembic import op
import sqlalchemy as sa
import geoalchemy2
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table('api_connections',
    sa.Column('service_kind', sa.Enum('ADDRESS', 'BUILDING_REGISTER', 'LAND_REGISTER', 'CUSTOM', 'MOCK', name='servicekind', native_enum=False), nullable=False),
    sa.Column('provider', sa.String(length=100), nullable=True),
    sa.Column('service_name', sa.String(length=100), nullable=False),
    sa.Column('dataset_ref', sa.String(length=200), nullable=True),
    sa.Column('endpoint', sa.String(length=500), nullable=True),
    sa.Column('key_encrypted', sa.Text(), nullable=True),
    sa.Column('extra_params', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('status', sa.String(length=30), server_default='UNTESTED', nullable=False),
    sa.Column('last_test_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_test_ok', sa.Boolean(), nullable=True),
    sa.Column('last_test_message', sa.Text(), nullable=True),
    sa.Column('enabled', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("service_kind IN ('ADDRESS', 'BUILDING_REGISTER', 'LAND_REGISTER', 'CUSTOM', 'MOCK')", name=op.f('ck_api_connections_service_kind')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_api_connections'))
    )
    op.create_table('calculation_snapshots',
    sa.Column('as_of', sa.DateTime(timezone=True), nullable=False),
    sa.Column('policy_version', sa.Integer(), nullable=False),
    sa.Column('input_hash', sa.String(length=64), nullable=False),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_calculation_snapshots'))
    )
    op.create_index(op.f('ix_calculation_snapshots_input_hash'), 'calculation_snapshots', ['input_hash'], unique=False)
    op.create_table('districts',
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('designation_notice', sa.Text(), nullable=True),
    sa.Column('change_notice', sa.Text(), nullable=True),
    sa.Column('boundary_status', sa.String(length=30), server_default='UNKNOWN', nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_districts'))
    )
    op.create_table('users',
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('role', sa.String(length=30), nullable=False),
    sa.Column('mfa_secret_encrypted', sa.Text(), nullable=True),
    sa.Column('mfa_enrolled', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('active', sa.Boolean(), server_default='true', nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email'))
    )
    op.create_table('voter_unit_rows',
    sa.Column('voter_id', sa.String(length=64), nullable=False),
    sa.Column('owner_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('asset_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('excluded', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('reasons', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('policy_version', sa.Integer(), nullable=False),
    sa.Column('active', sa.Boolean(), server_default='true', nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_voter_unit_rows')),
    sa.UniqueConstraint('voter_id', name=op.f('uq_voter_unit_rows_voter_id'))
    )
    op.create_table('api_sync_logs',
    sa.Column('connection_id', sa.UUID(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ok', sa.Boolean(), nullable=True),
    sa.Column('fetched', sa.Integer(), server_default='0', nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('diff', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['connection_id'], ['api_connections.id'], name=op.f('fk_api_sync_logs_connection_id_api_connections')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_api_sync_logs'))
    )
    op.create_index(op.f('ix_api_sync_logs_connection_id'), 'api_sync_logs', ['connection_id'], unique=False)
    op.create_table('audit_logs',
    sa.Column('actor_id', sa.UUID(), nullable=True),
    sa.Column('action', sa.String(length=100), nullable=False),
    sa.Column('target', sa.String(length=200), nullable=True),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['users.id'], name=op.f('fk_audit_logs_actor_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_logs'))
    )
    op.create_index(op.f('ix_audit_logs_actor_id'), 'audit_logs', ['actor_id'], unique=False)
    op.create_table('consent_histories',
    sa.Column('voter_id', sa.String(length=64), nullable=False),
    sa.Column('before', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('after', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('changed_by', sa.UUID(), nullable=True),
    sa.Column('changed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['changed_by'], ['users.id'], name=op.f('fk_consent_histories_changed_by_users')),
    sa.ForeignKeyConstraint(['voter_id'], ['voter_unit_rows.voter_id'], name=op.f('fk_consent_histories_voter_id_voter_unit_rows')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_consent_histories'))
    )
    op.create_index(op.f('ix_consent_histories_voter_id'), 'consent_histories', ['voter_id'], unique=False)
    op.create_table('consent_policies',
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('rule_set', sa.String(length=50), server_default='SINYOUNG_33_V0', nullable=False),
    sa.Column('approved', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('approved_by', sa.UUID(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('target_ratio', sa.Numeric(precision=8, scale=6), nullable=True),
    sa.Column('target_op', sa.String(length=3), server_default='GTE', nullable=False),
    sa.Column('joint_rep_threshold', sa.Numeric(precision=8, scale=6), nullable=False),
    sa.Column('area_requirement_applies', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('law_refs', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("target_op IN ('GTE', 'GT')", name=op.f('ck_consent_policies_target_op')),
    sa.ForeignKeyConstraint(['approved_by'], ['users.id'], name=op.f('fk_consent_policies_approved_by_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_consent_policies')),
    sa.UniqueConstraint('version', name=op.f('uq_consent_policies_version'))
    )
    op.create_table('consent_records',
    sa.Column('voter_id', sa.String(length=64), nullable=False),
    sa.Column('intent', sa.Enum('AGREE', 'DISAGREE', 'PENDING', 'UNKNOWN', name='intent', native_enum=False), server_default='UNKNOWN', nullable=False),
    sa.Column('document_submitted', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('document_verified', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('confirmed_on', sa.Date(), nullable=True),
    sa.Column('method', sa.String(length=30), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('agreed_on', sa.Date(), nullable=True),
    sa.Column('withdrawn', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('joint_agree_ratio', sa.Numeric(precision=8, scale=6), nullable=True),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('updated_by', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("intent IN ('AGREE', 'DISAGREE', 'PENDING', 'UNKNOWN')", name=op.f('ck_consent_records_intent')),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], name=op.f('fk_consent_records_updated_by_users')),
    sa.ForeignKeyConstraint(['voter_id'], ['voter_unit_rows.voter_id'], name=op.f('fk_consent_records_voter_id_voter_unit_rows')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_consent_records')),
    sa.UniqueConstraint('voter_id', name=op.f('uq_consent_records_voter_id'))
    )
    op.create_geospatial_table('district_boundaries',
    sa.Column('district_id', sa.UUID(), nullable=False),
    sa.Column('geom', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry', nullable=False), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('source_doc', sa.Text(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['district_id'], ['districts.id'], name=op.f('fk_district_boundaries_district_id_districts')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_district_boundaries'))
    )
    op.create_geospatial_index('idx_district_boundaries_geom', 'district_boundaries', ['geom'], unique=False, postgresql_using='gist', postgresql_ops={})
    op.create_index(op.f('ix_district_boundaries_district_id'), 'district_boundaries', ['district_id'], unique=False)
    op.create_table('import_batches',
    sa.Column('kind', sa.String(length=50), nullable=False),
    sa.Column('filename', sa.String(length=300), nullable=True),
    sa.Column('status', sa.Enum('PREVIEW', 'APPROVED', 'ROLLED_BACK', 'DISCARDED', 'EXPIRED', name='batchstatus', native_enum=False), server_default='PREVIEW', nullable=False),
    sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('parsed_rows', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('undo', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('PREVIEW', 'APPROVED', 'ROLLED_BACK', 'DISCARDED', 'EXPIRED')", name=op.f('ck_import_batches_status')),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_import_batches_created_by_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_import_batches'))
    )
    op.create_table('ownership_history',
    sa.Column('ownership_id', sa.UUID(), nullable=False),
    sa.Column('before', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('after', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('changed_by', sa.UUID(), nullable=True),
    sa.Column('changed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['changed_by'], ['users.id'], name=op.f('fk_ownership_history_changed_by_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ownership_history'))
    )
    op.create_index(op.f('ix_ownership_history_ownership_id'), 'ownership_history', ['ownership_id'], unique=False)
    op.create_table('sessions',
    sa.Column('token_hash', sa.String(length=128), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('mfa_verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_sessions_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sessions')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_sessions_token_hash'))
    )
    op.create_index(op.f('ix_sessions_user_id'), 'sessions', ['user_id'], unique=False)
    op.create_table('buildings',
    sa.Column('register_id', sa.String(length=64), nullable=False),
    sa.Column('mgmt_bld_no', sa.String(length=64), nullable=True),
    sa.Column('name', sa.String(length=200), nullable=True),
    sa.Column('main_use_name', sa.String(length=100), nullable=True),
    sa.Column('etc_use_text', sa.Text(), nullable=True),
    sa.Column('floors', sa.Integer(), nullable=True),
    sa.Column('total_floor_area_m2', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('household_count', sa.Integer(), nullable=True),
    sa.Column('dwelling_count', sa.Integer(), nullable=True),
    sa.Column('name_hint_villa', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('housing_type', sa.Enum('DETACHED', 'MULTI_HOUSEHOLD', 'MULTI_UNIT', 'ROW_HOUSE', 'APARTMENT', 'NON_RESIDENTIAL', 'OTHER', 'UNCLASSIFIED', name='housingtype', native_enum=False), server_default='UNCLASSIFIED', nullable=False),
    sa.Column('housing_type_suggested', sa.String(length=30), nullable=True),
    sa.Column('housing_type_basis', sa.Text(), nullable=True),
    sa.Column('housing_type_warnings', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('housing_type_confirmed_by', sa.UUID(), nullable=True),
    sa.Column('housing_type_confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('source', sa.Enum('MOCK', 'IMPORT', 'MANUAL', 'API', name='source', native_enum=False), server_default='MANUAL', nullable=False),
    sa.Column('import_batch_id', sa.UUID(), nullable=True),
    sa.CheckConstraint("housing_type IN ('DETACHED', 'MULTI_HOUSEHOLD', 'MULTI_UNIT', 'ROW_HOUSE', 'APARTMENT', 'NON_RESIDENTIAL', 'OTHER', 'UNCLASSIFIED')", name=op.f('ck_buildings_housing_type')),
    sa.CheckConstraint("source IN ('MOCK', 'IMPORT', 'MANUAL', 'API')", name=op.f('ck_buildings_source')),
    sa.ForeignKeyConstraint(['housing_type_confirmed_by'], ['users.id'], name=op.f('fk_buildings_housing_type_confirmed_by_users')),
    sa.ForeignKeyConstraint(['import_batch_id'], ['import_batches.id'], name=op.f('fk_buildings_import_batch_id_import_batches')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_buildings')),
    sa.UniqueConstraint('register_id', name=op.f('uq_buildings_register_id'))
    )
    op.create_table('owners',
    sa.Column('kind', sa.Enum('PRIVATE', 'PUBLIC', name='ownerkind', native_enum=False), server_default='PRIVATE', nullable=False),
    sa.Column('agency_id', sa.String(length=64), nullable=True),
    sa.Column('display_name', sa.String(length=200), nullable=False),
    sa.Column('rrn_absent_in_register', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('address_mismatch', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('whereabouts_unknown', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('whereabouts_note', sa.Text(), nullable=True),
    sa.Column('contact_encrypted', sa.Text(), nullable=True),
    sa.Column('external_key', sa.String(length=100), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('source', sa.Enum('MOCK', 'IMPORT', 'MANUAL', 'API', name='source', native_enum=False), server_default='MANUAL', nullable=False),
    sa.Column('import_batch_id', sa.UUID(), nullable=True),
    sa.CheckConstraint("kind IN ('PRIVATE', 'PUBLIC')", name=op.f('ck_owners_kind')),
    sa.CheckConstraint("source IN ('MOCK', 'IMPORT', 'MANUAL', 'API')", name=op.f('ck_owners_source')),
    sa.ForeignKeyConstraint(['import_batch_id'], ['import_batches.id'], name=op.f('fk_owners_import_batch_id_import_batches')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_owners')),
    sa.UniqueConstraint('external_key', name=op.f('uq_owners_external_key'))
    )
    op.create_geospatial_table('parcels',
    sa.Column('pnu', sa.String(length=19), nullable=False),
    sa.Column('address', sa.String(length=300), nullable=True),
    sa.Column('jimok', sa.String(length=50), nullable=True),
    sa.Column('area_m2', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('geom', Geometry(geometry_type='MULTIPOLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('no_building_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('source', sa.Enum('MOCK', 'IMPORT', 'MANUAL', 'API', name='source', native_enum=False), server_default='MANUAL', nullable=False),
    sa.Column('import_batch_id', sa.UUID(), nullable=True),
    sa.CheckConstraint("source IN ('MOCK', 'IMPORT', 'MANUAL', 'API')", name=op.f('ck_parcels_source')),
    sa.ForeignKeyConstraint(['import_batch_id'], ['import_batches.id'], name=op.f('fk_parcels_import_batch_id_import_batches')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_parcels')),
    sa.UniqueConstraint('pnu', name=op.f('uq_parcels_pnu'))
    )
    op.create_geospatial_index('idx_parcels_geom', 'parcels', ['geom'], unique=False, postgresql_using='gist', postgresql_ops={})
    op.create_table('building_parcels',
    sa.Column('building_id', sa.UUID(), nullable=False),
    sa.Column('parcel_id', sa.UUID(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_building_parcels_building_id_buildings')),
    sa.ForeignKeyConstraint(['parcel_id'], ['parcels.id'], name=op.f('fk_building_parcels_parcel_id_parcels')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_building_parcels')),
    sa.UniqueConstraint('building_id', 'parcel_id', name=op.f('uq_building_parcels_building_id'))
    )
    op.create_index(op.f('ix_building_parcels_parcel_id'), 'building_parcels', ['parcel_id'], unique=False)
    op.create_table('building_units',
    sa.Column('building_id', sa.UUID(), nullable=False),
    sa.Column('dong', sa.String(length=50), nullable=True),
    sa.Column('ho', sa.String(length=50), nullable=True),
    sa.Column('register_unit_id', sa.String(length=64), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('source', sa.Enum('MOCK', 'IMPORT', 'MANUAL', 'API', name='source', native_enum=False), server_default='MANUAL', nullable=False),
    sa.Column('import_batch_id', sa.UUID(), nullable=True),
    sa.CheckConstraint("source IN ('MOCK', 'IMPORT', 'MANUAL', 'API')", name=op.f('ck_building_units_source')),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_building_units_building_id_buildings')),
    sa.ForeignKeyConstraint(['import_batch_id'], ['import_batches.id'], name=op.f('fk_building_units_import_batch_id_import_batches')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_building_units'))
    )
    op.create_index(op.f('ix_building_units_building_id'), 'building_units', ['building_id'], unique=False)
    op.create_table('district_parcels',
    sa.Column('district_id', sa.UUID(), nullable=False),
    sa.Column('parcel_id', sa.UUID(), nullable=False),
    sa.Column('included_area_m2', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['district_id'], ['districts.id'], name=op.f('fk_district_parcels_district_id_districts')),
    sa.ForeignKeyConstraint(['parcel_id'], ['parcels.id'], name=op.f('fk_district_parcels_parcel_id_parcels')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_district_parcels')),
    sa.UniqueConstraint('district_id', 'parcel_id', name=op.f('uq_district_parcels_district_id'))
    )
    op.create_index(op.f('ix_district_parcels_parcel_id'), 'district_parcels', ['parcel_id'], unique=False)
    op.create_table('ownerships',
    sa.Column('owner_id', sa.UUID(), nullable=False),
    sa.Column('asset_type', sa.Enum('LAND', 'BUILDING', 'UNIT', name='assettype', native_enum=False), nullable=False),
    sa.Column('asset_id', sa.UUID(), nullable=False),
    sa.Column('share_num', sa.Integer(), nullable=False),
    sa.Column('share_den', sa.Integer(), nullable=False),
    sa.Column('verified', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('source', sa.Enum('MOCK', 'IMPORT', 'MANUAL', 'API', name='source', native_enum=False), server_default='MANUAL', nullable=False),
    sa.Column('import_batch_id', sa.UUID(), nullable=True),
    sa.CheckConstraint("asset_type IN ('LAND', 'BUILDING', 'UNIT')", name=op.f('ck_ownerships_asset_type')),
    sa.CheckConstraint("source IN ('MOCK', 'IMPORT', 'MANUAL', 'API')", name=op.f('ck_ownerships_source')),
    sa.CheckConstraint('share_den > 0', name=op.f('ck_ownerships_share_den_positive')),
    sa.CheckConstraint('share_num <= share_den', name=op.f('ck_ownerships_share_le_den')),
    sa.CheckConstraint('share_num >= 0', name=op.f('ck_ownerships_share_num_nonneg')),
    sa.ForeignKeyConstraint(['import_batch_id'], ['import_batches.id'], name=op.f('fk_ownerships_import_batch_id_import_batches')),
    sa.ForeignKeyConstraint(['owner_id'], ['owners.id'], name=op.f('fk_ownerships_owner_id_owners')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ownerships')),
    sa.UniqueConstraint('owner_id', 'asset_type', 'asset_id', name=op.f('uq_ownerships_owner_id'))
    )
    op.create_index(op.f('ix_ownerships_asset_id'), 'ownerships', ['asset_id'], unique=False)
    op.create_index(op.f('ix_ownerships_owner_id'), 'ownerships', ['owner_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_ownerships_owner_id'), table_name='ownerships')
    op.drop_index(op.f('ix_ownerships_asset_id'), table_name='ownerships')
    op.drop_table('ownerships')
    op.drop_index(op.f('ix_district_parcels_parcel_id'), table_name='district_parcels')
    op.drop_table('district_parcels')
    op.drop_index(op.f('ix_building_units_building_id'), table_name='building_units')
    op.drop_table('building_units')
    op.drop_index(op.f('ix_building_parcels_parcel_id'), table_name='building_parcels')
    op.drop_table('building_parcels')
    op.drop_geospatial_index('idx_parcels_geom', table_name='parcels', postgresql_using='gist', column_name='geom')
    op.drop_geospatial_table('parcels')
    op.drop_table('owners')
    op.drop_table('buildings')
    op.drop_index(op.f('ix_sessions_user_id'), table_name='sessions')
    op.drop_table('sessions')
    op.drop_index(op.f('ix_ownership_history_ownership_id'), table_name='ownership_history')
    op.drop_table('ownership_history')
    op.drop_table('import_batches')
    op.drop_index(op.f('ix_district_boundaries_district_id'), table_name='district_boundaries')
    op.drop_geospatial_index('idx_district_boundaries_geom', table_name='district_boundaries', postgresql_using='gist', column_name='geom')
    op.drop_geospatial_table('district_boundaries')
    op.drop_table('consent_records')
    op.drop_table('consent_policies')
    op.drop_index(op.f('ix_consent_histories_voter_id'), table_name='consent_histories')
    op.drop_table('consent_histories')
    op.drop_index(op.f('ix_audit_logs_actor_id'), table_name='audit_logs')
    op.drop_table('audit_logs')
    op.drop_index(op.f('ix_api_sync_logs_connection_id'), table_name='api_sync_logs')
    op.drop_table('api_sync_logs')
    op.drop_table('voter_unit_rows')
    op.drop_table('users')
    op.drop_table('districts')
    op.drop_index(op.f('ix_calculation_snapshots_input_hash'), table_name='calculation_snapshots')
    op.drop_table('calculation_snapshots')
    op.drop_table('api_connections')
