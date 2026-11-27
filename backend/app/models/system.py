import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdTimestampMixin, enum_check, str_enum


class ServiceKind(str, Enum):
    ADDRESS = "ADDRESS"
    BUILDING_REGISTER = "BUILDING_REGISTER"
    LAND_REGISTER = "LAND_REGISTER"
    CUSTOM = "CUSTOM"
    MOCK = "MOCK"
    # (0015) the GitHub token that publishes the public snapshot to GitHub Pages (docs/21). Not a
    # public-data source: managed only by /api/admin/publish/*, never listed, tested or synced.
    GITHUB_PAGES = "GITHUB_PAGES"


class BatchStatus(str, Enum):
    PREVIEW = "PREVIEW"
    APPROVED = "APPROVED"
    ROLLED_BACK = "ROLLED_BACK"
    DISCARDED = "DISCARDED"
    EXPIRED = "EXPIRED"


class User(IdTimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    mfa_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    mfa_enrolled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    # Set when someone else chose the password (create / reset by SUPER_ADMIN, CLI):
    # the session may only change the password, read /me or log out until it is cleared.
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # TOTP time step of the last accepted code (replay protection).
    last_totp_step: Mapped[int | None] = mapped_column(BigInteger)


class Session(IdTimestampMixin, Base):
    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # NULL = password-only (pending MFA) session; set once the TOTP step passed.
    mfa_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(IdTimestampMixin, Base):
    __tablename__ = "audit_logs"

    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target: Mapped[str | None] = mapped_column(String(200))
    detail = mapped_column(JSONB, nullable=True)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ImportBatch(IdTimestampMixin, Base):
    __tablename__ = "import_batches"
    __table_args__ = (enum_check("status", BatchStatus),)

    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[BatchStatus] = mapped_column(
        str_enum(BatchStatus),
        default=BatchStatus.PREVIEW,
        server_default=BatchStatus.PREVIEW.value,
        nullable=False,
    )
    summary = mapped_column(JSONB, nullable=True)
    # Parsed + validated rows (contact stored encrypted only). Reduced to
    # {row, errors} once the batch is approved/rolled back.
    parsed_rows = mapped_column(JSONB, nullable=True)
    # Rollback info: fingerprints of created rows, before-values of consents.
    undo = mapped_column(JSONB, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )


class ApiConnection(IdTimestampMixin, Base):
    __tablename__ = "api_connections"
    __table_args__ = (enum_check("service_kind", ServiceKind),)

    service_kind: Mapped[ServiceKind] = mapped_column(
        str_enum(ServiceKind), nullable=False
    )
    provider: Mapped[str | None] = mapped_column(String(100))
    service_name: Mapped[str] = mapped_column(String(100), nullable=False)
    dataset_ref: Mapped[str | None] = mapped_column(String(200))
    endpoint: Mapped[str | None] = mapped_column(String(500))
    key_encrypted: Mapped[str | None] = mapped_column(Text)
    # Non-secret, allow-listed provider settings (e.g. {"domain": ...} for V-World).
    extra_params = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        String(30), default="UNTESTED", server_default="UNTESTED", nullable=False
    )
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_test_message: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )


class ApiSyncLog(IdTimestampMixin, Base):
    __tablename__ = "api_sync_logs"

    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("api_connections.id"), nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool | None] = mapped_column(Boolean)
    fetched: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    error: Mapped[str | None] = mapped_column(Text)
    # Change summary (counts + capped samples); never contains secrets.
    diff = mapped_column(JSONB, nullable=True)
