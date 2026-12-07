import uuid
from datetime import date, datetime
from fractions import Fraction

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,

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
        CheckConstraint(
            "(target_num IS NULL AND target_den IS NULL) OR "
            "(target_den > 0 AND target_num > 0 AND target_num <= target_den)",
            name="target_fraction"),
        CheckConstraint(
            "joint_den > 0 AND joint_num > 0 AND joint_num <= joint_den", name="joint_fraction"),
        # (0012) 토지 동의율 target: absent (all NULL) or a valid fraction with its operator
        CheckConstraint(
            "(land_target_num IS NULL AND land_target_den IS NULL AND land_target_op IS NULL) OR "
            "(land_target_num IS NOT NULL AND land_target_den IS NOT NULL AND land_target_den > 0 AND land_target_num > 0 AND land_target_num <= land_target_den "
            "AND land_target_op IS NOT NULL AND land_target_op IN ('GTE', 'GT'))",
            name="land_target"),
        # (0017) interim (1차) 건물 target: absent, or a positive fraction strictly BELOW the final
        # (2차) target, which must then exist (bigint: num/den may each be up to 1,000,000)
        CheckConstraint(
            "(interim_target_num IS NULL AND interim_target_den IS NULL) OR "
            "(interim_target_num IS NOT NULL AND interim_target_den IS NOT NULL "
            "AND interim_target_den > 0 AND interim_target_num > 0 "
            "AND target_num IS NOT NULL AND target_den IS NOT NULL "
            "AND interim_target_num::bigint * target_den < target_num::bigint * interim_target_den)",
            name="interim_target"),
    )

    @property
    def target_fraction(self) -> Fraction | None:
        if self.target_num is None or self.target_den is None:
            return None
        return Fraction(self.target_num, self.target_den)

    @property
    def interim_target_fraction(self) -> Fraction | None:
        if self.interim_target_num is None or self.interim_target_den is None:
            return None
        return Fraction(self.interim_target_num, self.interim_target_den)

    @property
    def joint_fraction(self) -> Fraction:
        return Fraction(self.joint_num, self.joint_den)

    @property
    def land_target_fraction(self) -> Fraction | None:
        if self.land_target_num is None or self.land_target_den is None:
            return None
        return Fraction(self.land_target_num, self.land_target_den)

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
    # Exact fractions (thirds are not representable as decimals). Target may be absent
    # in a draft (never prefilled); an approved policy always has one.
    target_num: Mapped[int | None] = mapped_column(Integer)
    target_den: Mapped[int | None] = mapped_column(Integer)
    target_op: Mapped[str] = mapped_column(
        String(3), default="GTE", server_default="GTE", nullable=False
    )
    # (0017) optional INTERIM (1차) 건물 동의율 target; target_num/den above is the FINAL (2차) one.
    # Same operator (target_op). Entered by the user, never seeded; NULL = no interim target.
    interim_target_num: Mapped[int | None] = mapped_column(Integer)
    interim_target_den: Mapped[int | None] = mapped_column(Integer)
    joint_num: Mapped[int] = mapped_column(Integer, nullable=False)
    joint_den: Mapped[int] = mapped_column(Integer, nullable=False)
    area_requirement_applies: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    law_refs = mapped_column(JSONB, nullable=True)
    # (0012) 토지 동의율 (owner COUNT based) target, entered by the user; never seeded. A policy
    # without one is allowed: the land rate then stays provisional (LAND_TARGET_NOT_SET).
    land_target_num: Mapped[int | None] = mapped_column(Integer)
    land_target_den: Mapped[int | None] = mapped_column(Integer)
    land_target_op: Mapped[str | None] = mapped_column(String(3))
    # (0012) False = statute (land co-owners are ONE 토지소유자 via the 공유 대표 rule);
    # True = every co-owner of land counts separately (after the 구청 confirms 대지권 구분).
    land_count_each_coowner: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # (0013) False (default) = the 토지 population is the in-scope parcels WITHOUT a building;
    # True = owners of the lots under buildings are counted in the 토지 rate too.
    land_include_building_lots: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # (0014) True = 국·공유지 소유자 (kind PUBLIC, 재산관리청) are excluded from both rates (user
    # decision against the default statute reading); False (default) = counted per agency
    exclude_public_owners: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )


class VoterUnitRow(IdTimestampMixin, Base):
    __tablename__ = "voter_unit_rows"
    __table_args__ = (
        CheckConstraint("population IS NULL OR population IN ('BUILDING', 'LAND')",
                        name="population"),
        CheckConstraint("result IS NULL OR result IN ('AGREE', 'DISAGREE', 'PENDING', 'UNKNOWN')",
                        name="result"),
    )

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
    # (0012) BUILDING | LAND; NULL = a legacy single-population unit ("V-…", before 0012): never
    # produced again, deactivated by the first rebuild, kept with its record and history.
    population: Mapped[str | None] = mapped_column(String(10))
    # (0012) the unit result DERIVED from its members' owner consents at the last recalculation
    # (engine.rates.derive_unit); NULL for legacy units. A read model: the snapshot is the record.
    result: Mapped[str | None] = mapped_column(String(10))
    agree_count: Mapped[int | None] = mapped_column(Integer)
    verified_agree_count: Mapped[int | None] = mapped_column(Integer)
    official: Mapped[bool | None] = mapped_column(Boolean)


class OwnerConsent(IdTimestampMixin, Base):
    """(0012) THE consent primitive: one record per owner (person / agency record), entered once
    and counted in every population (건물 / 토지) the owner belongs to."""

    __tablename__ = "owner_consents"
    __table_args__ = (
        UniqueConstraint("owner_id"),
        enum_check("intent", Intent),
    )

    # RESTRICT (default): an owner with a consent record is never deleted silently; the
    # provisional-owner replace flow deletes the record explicitly after writing history.
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("owners.id"), nullable=False
    )
    intent: Mapped[Intent] = mapped_column(
        str_enum(Intent), default=Intent.UNKNOWN, server_default=Intent.UNKNOWN.value,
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
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )

    __mapper_args__ = {"version_id_col": version}


class ConsentRecord(IdTimestampMixin, Base):
    """LEGACY (before 0012): consent per voter unit. Read-only since 0012 — kept with its history
    for the re-review lists; migration 0012 copied the single-owner / agency records to
    ``owner_consents`` (``migrated_to_owners``)."""

    __tablename__ = "consent_records"
    __table_args__ = (
        UniqueConstraint("voter_id"),
        enum_check("intent", Intent),
        CheckConstraint(
            "(joint_agree_count IS NULL AND joint_total_count IS NULL) OR "
            "(joint_total_count > 0 AND joint_agree_count >= 0 "
            "AND joint_agree_count <= joint_total_count)",
            name="joint_counts"),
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
    # Co-owner consent of a multi-owner unit as exact counts (e.g. 2 of 3 agree);
    # both NULL = not recorded. Compared exactly with the policy's joint fraction.
    joint_agree_count: Mapped[int | None] = mapped_column(Integer)
    joint_total_count: Mapped[int | None] = mapped_column(Integer)

    @property
    def joint_fraction(self) -> Fraction | None:
        if self.joint_agree_count is None or not self.joint_total_count:
            return None
        return Fraction(self.joint_agree_count, self.joint_total_count)
    # Optimistic locking counter.
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )

    # (0012) True when migration 0012 copied this record to the owner consent(s) of its owners
    migrated_to_owners: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )

    __mapper_args__ = {"version_id_col": version}


class ConsentHistory(IdTimestampMixin, Base):
    """Consent change history. Since 0012 a row is about an OWNER consent (``owner_id``, no FK:
    the history outlives a deleted provisional owner) or, for legacy rows, a voter unit
    (``voter_id``). A row with both is the 0012 migration copy (owner consent <- legacy unit)."""

    __tablename__ = "consent_histories"
    __table_args__ = (
        CheckConstraint("voter_id IS NOT NULL OR owner_id IS NOT NULL", name="subject"),
    )

    voter_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("voter_unit_rows.voter_id"), nullable=True, index=True
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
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
