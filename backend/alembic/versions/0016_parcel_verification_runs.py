"""parcel_verification_runs: stored results of the 편입 필지 cross-check (docs/22)

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-28 21:00:00.000000

Additive only: one new table. A run (CLI ``python -m app.cli verify-parcels`` or the admin
action) compares every 편입 필지 with 토지대장, 연속지적도, 주소 API and 건축물대장 and stores the
counts plus a per-parcel status, so the result can be re-read and downloaded without calling
the external APIs again (one run is several hundred calls). A run also stores a correction
PROPOSAL (+ sha256); the separate, explicit apply step records what it changed in an
import_batches row (kind 'parcel_verification', referenced by applied_batch_id) so it can be
rolled back. No existing table changes (import_batches.kind is a free String(50)).

Downgrade drops the table (the stored results are lost; a new run re-creates them).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'parcel_verification_runs',
        sa.Column('district_id', sa.UUID(), nullable=False),
        sa.Column('actor_id', sa.UUID(), nullable=True),
        sa.Column('via', sa.String(length=10), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('targets', sa.Integer(), nullable=False),
        sa.Column('external_calls', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('results', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('api_only', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('proposal', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('proposal_hash', sa.String(length=64), nullable=True),
        sa.Column('applied_batch_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['district_id'], ['districts.id'],
                                name=op.f('fk_parcel_verification_runs_district_id_districts')),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'],
                                name=op.f('fk_parcel_verification_runs_actor_id_users')),
        sa.ForeignKeyConstraint(['applied_batch_id'], ['import_batches.id'],
                                name=op.f('fk_parcel_verification_runs_applied_batch_id_import_batches')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_parcel_verification_runs')),
    )
    op.create_index(op.f('ix_parcel_verification_runs_district_id'), 'parcel_verification_runs',
                    ['district_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_parcel_verification_runs_district_id'),
                  table_name='parcel_verification_runs')
    op.drop_table('parcel_verification_runs')
