"""building name source

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-27 21:00:00.000000

Most 다세대/단독 registers have a blank 건물명 (bldNm). The district sync may now fill a
BLANK name from the 주소 API, so where each name came from is recorded:
- REGISTER     건축물대장 bldNm (+ 동명칭) via an API/MOCK sync
- API_ADDRESS  주소 API bdNm, accepted only on an exact building management number match
- MANUAL       typed by an admin (never overwritten by any sync)
- IMPORT       spreadsheet import
NULL = no name. Existing named rows are backfilled from the row's source.
"""
import sqlalchemy as sa
from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('buildings', sa.Column('name_source', sa.String(length=20), nullable=True))
    op.create_check_constraint(
        op.f('ck_buildings_name_source'), 'buildings',
        "name_source IS NULL OR name_source IN ('REGISTER', 'API_ADDRESS', 'MANUAL', 'IMPORT')")
    op.execute(
        "UPDATE buildings SET name_source = CASE source "
        "WHEN 'MANUAL' THEN 'MANUAL' WHEN 'IMPORT' THEN 'IMPORT' ELSE 'REGISTER' END "
        "WHERE name IS NOT NULL AND btrim(name) <> ''")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_buildings_name_source'), 'buildings', type_='check')
    op.drop_column('buildings', 'name_source')
