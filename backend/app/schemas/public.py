"""Public aggregate response. Aggregates only: no owner, contact, document or
per-unit field may ever be added here (see tests/security/test_public_schema.py)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class SuppressedCount(BaseModel):
    suppressed: Literal[True] = True
    lt: int


Count = int | SuppressedCount


class Counts(BaseModel):
    agree: Count
    disagree: Count
    pending: Count
    unknown: Count


class TrendPoint(BaseModel):
    date: date
    intent_rate: float | None


class HousingBucket(BaseModel):
    type: str
    count: Count


class PublicSummary(BaseModel):
    as_of: date | None
    updated_at: datetime | None
    parcels: int
    buildings: int
    households: int
    dwellings: int
    voter_units: int | None
    counts: Counts
    intent_rate: float | None
    official_rate: float | None
    official_status: Literal["PROVISIONAL", "OFFICIAL", "UNAVAILABLE"]
    target_ratio: float | None
    additional_needed: int | None
    trend: list[TrendPoint]
    by_housing_type: list[HousingBucket]
    data_source: Literal["MOCK", "REAL", "MIXED", "NONE"]
    basis_note: str
