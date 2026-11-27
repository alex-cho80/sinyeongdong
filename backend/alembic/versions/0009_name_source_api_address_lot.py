"""name source API_ADDRESS_LOT (owner-approved lot-unique building-name rule)

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-27 23:00:00.000000

When no 주소 API result carries the building's exact management number, a BLANK, non-MANUAL
Building.name may be filled if the building is the ONLY building linked to its lot AND the
results for that exact 본번-부번 carry exactly one distinct non-blank 건물명. Such names are
estimates and are tagged API_ADDRESS_LOT so they stay identifiable and revocable:
    UPDATE buildings SET name = NULL, name_source = NULL WHERE name_source = 'API_ADDRESS_LOT';
Downgrade does exactly that (the old CHECK cannot hold the value).
"""
from alembic import op

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None

_OLD = "name_source IS NULL OR name_source IN ('REGISTER', 'API_ADDRESS', 'MANUAL', 'IMPORT')"
_NEW = ("name_source IS NULL OR name_source IN "
        "('REGISTER', 'API_ADDRESS', 'API_ADDRESS_LOT', 'MANUAL', 'IMPORT')")


def upgrade() -> None:
    op.drop_constraint(op.f('ck_buildings_name_source'), 'buildings', type_='check')
    op.create_check_constraint(op.f('ck_buildings_name_source'), 'buildings', _NEW)


def downgrade() -> None:
    op.execute("UPDATE buildings SET name = NULL, name_source = NULL "
               "WHERE name_source = 'API_ADDRESS_LOT'")
    op.drop_constraint(op.f('ck_buildings_name_source'), 'buildings', type_='check')
    op.create_check_constraint(op.f('ck_buildings_name_source'), 'buildings', _OLD)
