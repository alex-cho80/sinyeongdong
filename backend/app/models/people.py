import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    Boolean,
    Index,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.engine.types import OwnerKind
from app.models.base import Base, IdTimestampMixin, SourceMixin, enum_check, source_check, str_enum


class AssetType(str, Enum):
    LAND = "LAND"
    BUILDING = "BUILDING"
    UNIT = "UNIT"


class Owner(IdTimestampMixin, SourceMixin, Base):
    __tablename__ = "owners"
    __table_args__ = (
        enum_check("kind", OwnerKind), source_check(),
        Index("ix_owners_provisional", "is_provisional", postgresql_where=text("is_provisional")),
    )

    # No resident registration number column, by design.
    kind: Mapped[OwnerKind] = mapped_column(
        str_enum(OwnerKind),
        default=OwnerKind.PRIVATE,
        server_default=OwnerKind.PRIVATE.value,
        nullable=False,
    )
    agency_id: Mapped[str | None] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    rrn_absent_in_register: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    address_mismatch: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    whereabouts_unknown: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    whereabouts_note: Mapped[str | None] = mapped_column(Text)
    contact_encrypted: Mapped[str | None] = mapped_column(Text)
    # Stable key from imports (free text); ownerships files reference owners by it.
    external_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    # (G, migration 0011) a user-created stand-in from 세대 동의 입력 ("… 소유자(미확인)"): its UNIT
    # ownership is unverified, so a result with one is never OFFICIAL. Cleared by 이름 확정.
    is_provisional: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )


class Ownership(IdTimestampMixin, SourceMixin, Base):
    __tablename__ = "ownerships"
    __table_args__ = (
        source_check(),
        enum_check("asset_type", AssetType),
        CheckConstraint("share_den > 0", name="share_den_positive"),
        CheckConstraint("share_num >= 0", name="share_num_nonneg"),
        CheckConstraint("share_num <= share_den", name="share_le_den"),
        # One row per (owner, asset); shares are edited, not duplicated.
        UniqueConstraint("owner_id", "asset_type", "asset_id"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("owners.id"), nullable=False, index=True
    )
    asset_type: Mapped[AssetType] = mapped_column(str_enum(AssetType), nullable=False)
    # Polymorphic reference (parcel / building / unit id depending on asset_type).
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    share_num: Mapped[int] = mapped_column(Integer, nullable=False)
    share_den: Mapped[int] = mapped_column(Integer, nullable=False)
    verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )


class OwnershipHistory(IdTimestampMixin, Base):
    __tablename__ = "ownership_history"

    # Not an FK: history must outlive deleted ownership rows.
    ownership_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    before = mapped_column(JSONB, nullable=True)
    after = mapped_column(JSONB, nullable=True)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
