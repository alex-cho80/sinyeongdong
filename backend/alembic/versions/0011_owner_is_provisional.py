"""provisional owners (임시 소유자) for 세대 동의 입력

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-28 03:00:00.000000

Ruling (user, item G): on 세대 및 전유부 관리 the 동의 select must work without an assigned owner.
Counting stays owner-based, so the user explicitly creates a stand-in owner for that 호
("<건물/지번> <동·호> 소유자(미확인)", PRIVATE, no contact, UNIT ownership verified=False).
`is_provisional` marks it until a person confirms the name (이름 확정) or replaces it by a real owner.
"""
import sqlalchemy as sa
from alembic import op

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('owners', sa.Column('is_provisional', sa.Boolean(), server_default=sa.false(),
                                      nullable=False))
    # the validation warning / owner filter look up the (few) provisional owners
    op.create_index('ix_owners_provisional', 'owners', ['is_provisional'],
                    postgresql_where=sa.text('is_provisional'))


def downgrade() -> None:
    op.drop_index('ix_owners_provisional', table_name='owners')
    op.drop_column('owners', 'is_provisional')
