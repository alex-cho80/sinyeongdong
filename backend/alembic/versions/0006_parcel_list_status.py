"""편입 필지 목록 source + confirmation status on districts

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-27 18:00:00.000000

The district's DistrictParcel list may be a draft the operator assembled (cadastral map +
land register API), not a list issued by the 구청. Until a SUPER_ADMIN records the 구청's
confirmation, no result may be official (blocker OFFICIAL_LIST_UNCONFIRMED).

- parcel_list_source (≤500): where the list came from (set by the list import).
- parcel_list_status: UNCONFIRMED | CONFIRMED, default UNCONFIRMED. EVERY existing district
  becomes UNCONFIRMED (also those that already have parcels): nobody has confirmed them.
- parcel_list_confirmed_by / _at / _confirm_note: set together when confirming (CHECK).
Downgrade drops the columns (the confirmation record is lost; audit rows remain).
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('districts', sa.Column('parcel_list_source', sa.String(length=500), nullable=True))
    op.add_column('districts', sa.Column(
        'parcel_list_status', sa.String(length=12), server_default='UNCONFIRMED', nullable=False))
    op.add_column('districts', sa.Column(
        'parcel_list_confirmed_by', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('districts', sa.Column(
        'parcel_list_confirmed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('districts', sa.Column(
        'parcel_list_confirm_note', sa.String(length=500), nullable=True))
    op.create_foreign_key(
        op.f('fk_districts_parcel_list_confirmed_by_users'), 'districts', 'users',
        ['parcel_list_confirmed_by'], ['id'])
    op.create_check_constraint(
        op.f('ck_districts_parcel_list_status'), 'districts',
        "parcel_list_status IN ('UNCONFIRMED', 'CONFIRMED')")
    op.create_check_constraint(
        op.f('ck_districts_parcel_list_confirmation'), 'districts',
        "parcel_list_status = 'UNCONFIRMED' OR (parcel_list_confirmed_at IS NOT NULL "
        "AND parcel_list_confirm_note IS NOT NULL)")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_districts_parcel_list_confirmation'), 'districts', type_='check')
    op.drop_constraint(op.f('ck_districts_parcel_list_status'), 'districts', type_='check')
    op.drop_constraint(
        op.f('fk_districts_parcel_list_confirmed_by_users'), 'districts', type_='foreignkey')
    op.drop_column('districts', 'parcel_list_confirm_note')
    op.drop_column('districts', 'parcel_list_confirmed_at')
    op.drop_column('districts', 'parcel_list_confirmed_by')
    op.drop_column('districts', 'parcel_list_status')
    op.drop_column('districts', 'parcel_list_source')
