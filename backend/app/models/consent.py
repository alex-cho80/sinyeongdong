import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.engine.types import Intent
from app.models.base import Base, IdTimestampMixin, enum_check, str_enum


class ConsentPolicy(IdTimestampMixin, Base):
    __tablename__ = "consent_policies"
    __table_args__ = (
        UniqueConstraint("version"),
        CheckConstraint("target_op IN ('GTE', 'GT')", name="target_op"),
    )

    version: Mapped[int] = mapped_column(Integer, nullable=False)
    rule_set: Mapped[str] = mapped_column(
        String(50),
        default="SINYOUNG_33_V0",
        server_default="SINYOUNG_33_V0",
        nullable=False,
    )
    approved: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    target_ratio: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    target_op: Mapped[str] = mapped_column(
        String(3), default="GTE", server_default="GTE", nullable=False
    )
    joint_rep_threshold: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False)
    area_requirement_applies: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    law_refs = mapped_column(JSONB, nullable=True)


class VoterUnitRow(IdTimestampMixin, Base):
    __tablename__ = "voter_unit_rows"

    voter_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    owner_ids = mapped_column(JSONB, nullable=False)
    asset_ids = mapped_column(JSONB, nullable=False)
    excluded: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    reasons = mapped_column(JSONB, nullable=True)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # False once a rebuild no longer produces this voter_id (e.g. owners merged).
    # Rows are never deleted: consent_records / consent_histories reference them.
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )


class ConsentRecord(IdTimestampMixin, Base):
    __tablename__ = "consent_records"
    __table_args__ = (
        UniqueConstraint("voter_id"),
        enum_check("intent", Intent),
    )

    voter_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("voter_unit_rows.voter_id"), nullable=False
    )
    intent: Mapped[Intent] = mapped_column(
        str_enum(Intent),
        default=Intent.UNKNOWN,
        server_default=Intent.UNKNOWN.value,
        nullable=False,
    )
    document_submitted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    document_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    confirmed_on: Mapped[date | None] = mapped_column(Date)
    method: Mapped[str | None] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)
    agreed_on: Mapped[date | None] = mapped_column(Date)
    withdrawn: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    joint_agree_ratio: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    # Optimistic locking counter.
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )

    __mapper_args__ = {"version_id_col": version}


class ConsentHistory(IdTimestampMixin, Base):
    __tablename__ = "consent_histories"

    voter_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("voter_unit_rows.voter_id"), nullable=False, index=True
    )
    before = mapped_column(JSONB, nullable=True)
    after = mapped_column(JSONB, nullable=True)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CalculationSnapshot(IdTimestampMixin, Base):
    __tablename__ = "calculation_snapshots"

    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    result = mapped_column(JSONB, nullable=False)
