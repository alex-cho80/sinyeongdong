"""policy option: exclude 국·공유지 소유자 (kind PUBLIC) from the consent rates

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-28 12:00:00.000000

User decision AGAINST the default reading of 시행령 제33조 제1항 제5호 (재산관리청 each counted as one
토지등소유자): an explicit policy option ``exclude_public_owners``. True = owners of kind PUBLIC create
no unit in either population (neither denominator nor numerator). Needs 구청 확인; turning the flag
off reverts to the statute reading.

Schema only: consent_policies.exclude_public_owners — added nullable, every existing version set to
false (the statute; the option did not exist when they were approved), then NOT NULL with server
default false. Never preseeded true. No data row changes; nothing to recalculate (an existing
snapshot already reflects false).

Downgrade: drops the column.
"""
import sqlalchemy as sa
from alembic import op

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('consent_policies', sa.Column('exclude_public_owners', sa.Boolean(), nullable=True))
    op.execute("UPDATE consent_policies SET exclude_public_owners = false")
    op.alter_column('consent_policies', 'exclude_public_owners', nullable=False,
                    server_default=sa.false())


def downgrade() -> None:
    op.drop_column('consent_policies', 'exclude_public_owners')
