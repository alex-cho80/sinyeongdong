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
    # rate numerator: AGREE with co-owner consent established (single owners always)
    agree: Count
    # AGREE units of multi-owner units whose co-owner consent is not established yet
    # (공유자 동의 확인 중): in neither rate, never added to `agree`
    agree_incomplete_joint: Count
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
    # 세대수 / 가구수 over the in-scope buildings; None = unknown (no buildings, or some
    # building lacks the value: *_unknown_buildings says how many). Never a partial sum.
    households: int | None
    dwellings: int | None
    households_unknown_buildings: int
    dwellings_unknown_buildings: int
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
    # Korean reasons a PROVISIONAL result is not official (e.g. 편입 필지 목록 미확인 (잠정))
    provisional_reasons: list[str] = []
