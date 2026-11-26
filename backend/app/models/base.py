import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, MetaData, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Source(str, Enum):
    MOCK = "MOCK"
    IMPORT = "IMPORT"
    MANUAL = "MANUAL"
    API = "API"


def values_in(column: str, enum_cls: type[Enum]) -> str:
    vals = ", ".join(f"'{m.value}'" for m in enum_cls)
    return f"{column} IN ({vals})"


def enum_check(column: str, enum_cls: type[Enum], name: str | None = None) -> CheckConstraint:
    return CheckConstraint(values_in(column, enum_cls), name=name or column)


def str_enum(enum_cls: type[Enum]) -> SAEnum:
    """Enum stored as VARCHAR (no native PG enum, no implicit CHECK)."""
    return SAEnum(
        enum_cls,
        native_enum=False,
        create_constraint=False,
        length=max(len(m.value) for m in enum_cls),
        values_callable=lambda e: [m.value for m in e],
    )


def source_check() -> CheckConstraint:
    """Add to __table_args__ of every table using SourceMixin."""
    return enum_check("source", Source)


class IdTimestampMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SourceMixin:
    """Provenance of imported/synced rows."""

    source: Mapped[Source] = mapped_column(
        str_enum(Source),
        default=Source.MANUAL,
        server_default=Source.MANUAL.value,
        nullable=False,
    )
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("import_batches.id"), nullable=True
    )


__all__ = [
    "Base", "Source", "IdTimestampMixin", "SourceMixin",
    "enum_check", "source_check", "str_enum", "values_in",
]
