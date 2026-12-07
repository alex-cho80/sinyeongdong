"""policy: optional INTERIM (1차) 건물 동의율 target

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-07 12:00:00.000000

User request: the 건물 동의율 shows TWO targets, an interim 1차 target and the final 2차 target. The
existing ``target_num/target_den`` stays the FINAL (2차) target; this adds the optional interim
(1차) target of the BUILDING rate only, as an exact fraction. It uses the building ``target_op``
(same operator rule). Entered and approved like every other policy parameter; never seeded.

Schema only (additive): consent_policies.interim_target_num / interim_target_den, both nullable,
plus a check: both NULL, or a positive fraction strictly BELOW the final target (which must then
exist). Products are cast to bigint (num/den may each be up to 1,000,000). No existing row
changes (every existing version has no interim target); nothing to recalculate.

Downgrade: drops the check and the two columns.
"""
import sqlalchemy as sa
from alembic import op

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None

CHECK = (
    "(interim_target_num IS NULL AND interim_target_den IS NULL) OR "
    "(interim_target_num IS NOT NULL AND interim_target_den IS NOT NULL "
    "AND interim_target_den > 0 AND interim_target_num > 0 "
    "AND target_num IS NOT NULL AND target_den IS NOT NULL "
    "AND interim_target_num::bigint * target_den < target_num::bigint * interim_target_den)"
)


def upgrade() -> None:
    op.add_column('consent_policies', sa.Column('interim_target_num', sa.Integer(), nullable=True))
    op.add_column('consent_policies', sa.Column('interim_target_den', sa.Integer(), nullable=True))
    op.create_check_constraint(op.f('ck_consent_policies_interim_target'), 'consent_policies', CHECK)


def downgrade() -> None:
    op.drop_constraint(op.f('ck_consent_policies_interim_target'), 'consent_policies', type_='check')
    op.drop_column('consent_policies', 'interim_target_den')
    op.drop_column('consent_policies', 'interim_target_num')
