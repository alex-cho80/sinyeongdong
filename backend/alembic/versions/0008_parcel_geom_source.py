"""parcel geometry source

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-27 23:00:00.000000

Parcel polygons now come from two places, recorded per parcel:
- FILE             operator-uploaded GeoJSON (existing parcel-geometry import)
- API_VWORLD_CBND  V-World 2D 데이터 API 연속지적도 (explicit admin action; never overwrites FILE)
NULL = no geometry. Existing geometries were all uploaded files -> FILE.
"""
import sqlalchemy as sa
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('parcels', sa.Column('geom_source', sa.String(length=30), nullable=True))
    op.create_check_constraint(
        op.f('ck_parcels_geom_source'), 'parcels',
        "geom_source IS NULL OR geom_source IN ('FILE', 'API_VWORLD_CBND')")
    op.execute("UPDATE parcels SET geom_source = 'FILE' WHERE geom IS NOT NULL")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_parcels_geom_source'), 'parcels', type_='check')
    op.drop_column('parcels', 'geom_source')
