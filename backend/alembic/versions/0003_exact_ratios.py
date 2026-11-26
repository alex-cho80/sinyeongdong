"""exact ratios: integer numerator/denominator for policy and co-owner consent

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27 09:00:00.000000

Numeric(8, 6) could not represent thirds (2/3 -> 0.666667), so a "2/3" target
needed one more agreement than the law asks for. Policy target / joint threshold
become target_num/target_den and joint_num/joint_den; consent_records.joint_agree_ratio
becomes joint_agree_count / joint_total_count. Existing decimal values are converted
with Fraction.limit_denominator(1000) (0.666667 -> 2/3, 0.75 -> 3/4) and the
downgrade writes them back as 6-decimal values.
"""
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

MAX_DEN = 1000


def _frac(v) -> Fraction | None:
    if v is None:
        return None
    return Fraction(Decimal(v)).limit_denominator(MAX_DEN)


def _dec(num, den) -> Decimal | None:
    if num is None or den is None:
        return None
    return (Decimal(num) / Decimal(den)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column('consent_policies', sa.Column('target_num', sa.Integer(), nullable=True))
    op.add_column('consent_policies', sa.Column('target_den', sa.Integer(), nullable=True))
    op.add_column('consent_policies', sa.Column('joint_num', sa.Integer(), nullable=True))
    op.add_column('consent_policies', sa.Column('joint_den', sa.Integer(), nullable=True))
    rows = bind.execute(sa.text(
        "SELECT id, target_ratio, joint_rep_threshold FROM consent_policies")).all()
    for pid, target, joint in rows:
        t, j = _frac(target), _frac(joint)
        bind.execute(sa.text(
            "UPDATE consent_policies SET target_num=:tn, target_den=:td, joint_num=:jn, "
            "joint_den=:jd WHERE id=:id"),
            {"tn": t.numerator if t else None, "td": t.denominator if t else None,
             "jn": j.numerator, "jd": j.denominator, "id": pid})
    op.alter_column('consent_policies', 'joint_num', nullable=False)
    op.alter_column('consent_policies', 'joint_den', nullable=False)
    op.drop_column('consent_policies', 'target_ratio')
    op.drop_column('consent_policies', 'joint_rep_threshold')
    op.create_check_constraint(
        op.f('ck_consent_policies_target_fraction'), 'consent_policies',
        "(target_num IS NULL AND target_den IS NULL) OR "
        "(target_den > 0 AND target_num > 0 AND target_num <= target_den)")
    op.create_check_constraint(
        op.f('ck_consent_policies_joint_fraction'), 'consent_policies',
        "joint_den > 0 AND joint_num > 0 AND joint_num <= joint_den")

    op.add_column('consent_records', sa.Column('joint_agree_count', sa.Integer(), nullable=True))
    op.add_column('consent_records', sa.Column('joint_total_count', sa.Integer(), nullable=True))
    rows = bind.execute(sa.text(
        "SELECT id, joint_agree_ratio FROM consent_records WHERE joint_agree_ratio IS NOT NULL")).all()
    for rid, ratio in rows:
        f = _frac(ratio)
        bind.execute(sa.text(
            "UPDATE consent_records SET joint_agree_count=:a, joint_total_count=:t WHERE id=:id"),
            {"a": f.numerator, "t": f.denominator, "id": rid})
    op.drop_column('consent_records', 'joint_agree_ratio')
    op.create_check_constraint(
        op.f('ck_consent_records_joint_counts'), 'consent_records',
        "(joint_agree_count IS NULL AND joint_total_count IS NULL) OR "
        "(joint_total_count > 0 AND joint_agree_count >= 0 "
        "AND joint_agree_count <= joint_total_count)")


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_constraint(op.f('ck_consent_records_joint_counts'), 'consent_records', type_='check')
    op.add_column('consent_records', sa.Column(
        'joint_agree_ratio', sa.Numeric(precision=8, scale=6), nullable=True))
    for rid, a, t in bind.execute(sa.text(
            "SELECT id, joint_agree_count, joint_total_count FROM consent_records "
            "WHERE joint_total_count IS NOT NULL")).all():
        bind.execute(sa.text("UPDATE consent_records SET joint_agree_ratio=:r WHERE id=:id"),
                     {"r": _dec(a, t), "id": rid})
    op.drop_column('consent_records', 'joint_total_count')
    op.drop_column('consent_records', 'joint_agree_count')

    op.drop_constraint(op.f('ck_consent_policies_joint_fraction'), 'consent_policies', type_='check')
    op.drop_constraint(op.f('ck_consent_policies_target_fraction'), 'consent_policies', type_='check')
    op.add_column('consent_policies', sa.Column(
        'target_ratio', sa.Numeric(precision=8, scale=6), nullable=True))
    op.add_column('consent_policies', sa.Column(
        'joint_rep_threshold', sa.Numeric(precision=8, scale=6), nullable=True))
    for pid, tn, td, jn, jd in bind.execute(sa.text(
            "SELECT id, target_num, target_den, joint_num, joint_den FROM consent_policies")).all():
        bind.execute(sa.text(
            "UPDATE consent_policies SET target_ratio=:t, joint_rep_threshold=:j WHERE id=:id"),
            {"t": _dec(tn, td), "j": _dec(jn, jd), "id": pid})
    op.alter_column('consent_policies', 'joint_rep_threshold', nullable=False)
    op.drop_column('consent_policies', 'joint_den')
    op.drop_column('consent_policies', 'joint_num')
    op.drop_column('consent_policies', 'target_den')
    op.drop_column('consent_policies', 'target_num')
