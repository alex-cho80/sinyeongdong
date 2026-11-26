# FROZEN (2026-11-27): applied to deployed databases. Never edit this file; schema changes go
# into a NEW revision (0003+). tests/integration/test_migration.py pins its SHA-256.
"""district boundary version labels and uniqueness

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-26 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('district_boundaries', sa.Column('version_label', sa.String(length=100), nullable=True))
    op.execute("UPDATE district_boundaries SET version_label = version::text")
    op.alter_column('district_boundaries', 'version_label', nullable=False)
    op.create_unique_constraint(
        op.f('uq_district_boundaries_district_id_version'),
        'district_boundaries', ['district_id', 'version'])
    op.create_unique_constraint(
        op.f('uq_district_boundaries_district_id_version_label'),
        'district_boundaries', ['district_id', 'version_label'])


def downgrade() -> None:
    op.drop_constraint(
        op.f('uq_district_boundaries_district_id_version_label'), 'district_boundaries',
        type_='unique')
    op.drop_constraint(
        op.f('uq_district_boundaries_district_id_version'), 'district_boundaries', type_='unique')
    op.drop_column('district_boundaries', 'version_label')
