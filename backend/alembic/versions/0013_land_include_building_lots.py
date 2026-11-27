"""토지 동의율 population: parcels without a building (policy flag land_include_building_lots)

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-28 09:00:00.000000

User decision: the 토지 동의율 is the consent of the owners of in-scope parcels that have NO
building on them (the '토지만 있는 필지' list). LAND ownerships of lots under buildings — the
대지권 created for 호 owners, the lot of a 단독/근생 provisional owner, any owner typed for such a
lot — stay in the database but create no 토지 unit.

Schema
- consent_policies: + land_include_building_lots BOOLEAN NOT NULL DEFAULT false. Added nullable,
  every existing version set to false (the user's rule, also for approved versions: the flag did
  not exist when they were approved), then NOT NULL with the server default. True = count the
  owners of the lots under buildings too (the pre-0013 behaviour), only after a legal reading.

No data rows change. After upgrade run ``python -m app.cli recalc``: the rebuild deactivates the
토지 units that only held lots under buildings and writes a snapshot whose land_rate carries
land_basis = "BUILDINGLESS" (snapshots before that are read as "ALL_LOTS", which is how they were
computed).

Downgrade: drops the column (the engine then counts all lots again; run recalc).
"""
import sqlalchemy as sa
from alembic import op

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('consent_policies', sa.Column('land_include_building_lots', sa.Boolean(), nullable=True))
    op.execute("UPDATE consent_policies SET land_include_building_lots = false")
    op.alter_column('consent_policies', 'land_include_building_lots', nullable=False,
                    server_default=sa.false())


def downgrade() -> None:
    op.drop_column('consent_policies', 'land_include_building_lots')
