"""account lifecycle: forced password change and TOTP replay protection

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27 10:00:00.000000

- users.must_change_password: set when a SUPER_ADMIN creates a user or resets a password
  (the initial password is known to someone else); the session may then only change the
  password, read /me or log out. Existing users: false.
- users.last_totp_step: the TOTP time step of the last accepted code; a code whose step is
  not newer is refused (no replay inside the validity window).
"""
import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column(
        'must_change_password', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('users', sa.Column('last_totp_step', sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'last_totp_step')
    op.drop_column('users', 'must_change_password')
