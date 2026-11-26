"""drop consent_records.withdrawn (the owner removed the 30-day withdrawal rule)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-27 11:00:00.000000

Withdrawal is an ordinary intent change; the column was never written (always false).
Downgrade restores it as false.
"""
import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column('consent_records', 'withdrawn')


def downgrade() -> None:
    op.add_column('consent_records', sa.Column(
        'withdrawn', sa.Boolean(), server_default='false', nullable=False))
