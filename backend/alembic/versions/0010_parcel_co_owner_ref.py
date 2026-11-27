"""parcel co-owner reference (공유지연명정보, COUNTS ONLY)

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-28 01:00:00.000000

Owner-approved (D'): the V-World 공유지연명정보 API (cnrdlnList) is used only as a reference.
Per parcel, ONLY the number of 공유인 and a small 소유구분 class are stored; nothing per
co-owner (no 일련번호, no names/addresses/shares — the API has none) and no owner rows are ever
created. Used for warnings/hints only; never a calculation input.
- parcel_co_owner_count    distinct 공유인일련번호 (NULL = not fetched / no data)
- parcel_ownership_class   INDIVIDUAL | CORPORATION | STATE | LOCAL_GOV | FOREIGN | CLAN |
                           RELIGIOUS | OTHER_GROUP | OTHER | MIXED | UNKNOWN
- parcel_owner_ref_at      when the reference was fetched (set also when V-World had no data)
- parcel_owner_ref_source  API_VWORLD_CNRDLN
"""
import sqlalchemy as sa
from alembic import op

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None

CLASSES = ("INDIVIDUAL", "CORPORATION", "STATE", "LOCAL_GOV", "FOREIGN", "CLAN", "RELIGIOUS",
           "OTHER_GROUP", "OTHER", "MIXED", "UNKNOWN")


def upgrade() -> None:
    op.add_column('parcels', sa.Column('parcel_co_owner_count', sa.Integer(), nullable=True))
    op.add_column('parcels', sa.Column('parcel_ownership_class', sa.Text(), nullable=True))
    op.add_column('parcels', sa.Column('parcel_owner_ref_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('parcels', sa.Column('parcel_owner_ref_source', sa.Text(), nullable=True))
    op.create_check_constraint(op.f('ck_parcels_co_owner_count'), 'parcels',
                               "parcel_co_owner_count IS NULL OR parcel_co_owner_count >= 0")
    op.create_check_constraint(
        op.f('ck_parcels_ownership_class'), 'parcels',
        "parcel_ownership_class IS NULL OR parcel_ownership_class IN ("
        + ", ".join(f"'{c}'" for c in CLASSES) + ")")
    op.create_check_constraint(
        op.f('ck_parcels_owner_ref_source'), 'parcels',
        "parcel_owner_ref_source IS NULL OR parcel_owner_ref_source IN ('API_VWORLD_CNRDLN')")
    # values only together with when/where they came from
    op.create_check_constraint(
        op.f('ck_parcels_owner_ref_consistent'), 'parcels',
        "(parcel_owner_ref_at IS NULL) = (parcel_owner_ref_source IS NULL) AND "
        "(parcel_owner_ref_at IS NOT NULL OR "
        "(parcel_co_owner_count IS NULL AND parcel_ownership_class IS NULL))")


def downgrade() -> None:
    for ck in ('ck_parcels_owner_ref_consistent', 'ck_parcels_owner_ref_source',
               'ck_parcels_ownership_class', 'ck_parcels_co_owner_count'):
        op.drop_constraint(op.f(ck), 'parcels', type_='check')
    for col in ('parcel_owner_ref_source', 'parcel_owner_ref_at', 'parcel_ownership_class',
                'parcel_co_owner_count'):
        op.drop_column('parcels', col)
