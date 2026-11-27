"""Parcel verification runs (migration 0016, docs/22): the result of cross-checking the 편입 필지
list against 토지대장 / 연속지적도 / 주소 API / 건축물대장. Read-only towards every other table —
a run only flags; nothing is ever corrected or deleted from it. Holds PNUs, codes and public
register attributes only (no owner data, no keys)."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdTimestampMixin


class ParcelVerificationRun(IdTimestampMixin, Base):
    __tablename__ = "parcel_verification_runs"

    district_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("districts.id"), nullable=False, index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    via: Mapped[str] = mapped_column(String(10), nullable=False)  # api | cli
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    targets: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # HTTP attempts per source: {"LAND_REGISTER": n, "CADASTRE": n, "ADDRESS": n, "BUILDING_REGISTER": n}
    external_calls = mapped_column(JSONB, nullable=False)
    summary = mapped_column(JSONB, nullable=False)  # counts per check/status + verdicts + run info
    results = mapped_column(JSONB, nullable=False)  # per-parcel checks + verdict (list)
    api_only = mapped_column(JSONB, nullable=False)  # register items our list/DB lacks (list)
    # Correction proposal (remove / hold / add_buildings / add_lots) and its sha256: the explicit
    # apply step needs the exact hash; applied_batch_id = the import_batches row (kind
    # parcel_verification) that records the change for rollback.
    proposal = mapped_column(JSONB, nullable=True)
    proposal_hash: Mapped[str | None] = mapped_column(String(64))
    applied_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("import_batches.id"), nullable=True)
