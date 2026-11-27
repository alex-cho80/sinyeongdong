"""service kind GITHUB_PAGES (publish the public snapshot to GitHub Pages, docs/21)

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-28 18:00:00.000000

The GitHub token used by "공개 화면 갱신" is stored like every other external key: one
api_connections row, Fernet-encrypted (CONNECTION_ENC_KEY), never returned. Schema only: the
service_kind CHECK accepts the new value. Downgrade deletes such rows (the old CHECK cannot hold
them; the token must then be entered again after an upgrade).
"""
from alembic import op

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None

_OLD = "service_kind IN ('ADDRESS', 'BUILDING_REGISTER', 'LAND_REGISTER', 'CUSTOM', 'MOCK')"
_NEW = ("service_kind IN ('ADDRESS', 'BUILDING_REGISTER', 'LAND_REGISTER', 'CUSTOM', 'MOCK', "
        "'GITHUB_PAGES')")


def upgrade() -> None:
    op.drop_constraint(op.f('ck_api_connections_service_kind'), 'api_connections', type_='check')
    op.create_check_constraint(op.f('ck_api_connections_service_kind'), 'api_connections', _NEW)


def downgrade() -> None:
    op.execute("DELETE FROM api_sync_logs WHERE connection_id IN "
               "(SELECT id FROM api_connections WHERE service_kind = 'GITHUB_PAGES')")
    op.execute("DELETE FROM api_connections WHERE service_kind = 'GITHUB_PAGES'")
    op.drop_constraint(op.f('ck_api_connections_service_kind'), 'api_connections', type_='check')
    op.create_check_constraint(op.f('ck_api_connections_service_kind'), 'api_connections', _OLD)
