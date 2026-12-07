"""Public aggregate response. Aggregates only: no owner, contact, document or
per-unit field may ever be added here (see tests/security/test_public_schema.py).

Since migration 0012 there are TWO rates, each its own block: ``building`` (건물 동의율) and
``land`` (토지 동의율). There is no combined rate."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class SuppressedCount(BaseModel):
    suppressed: Literal[True] = True
    lt: int


Count = int | SuppressedCount


class Counts(BaseModel):
    """Derived unit results of one population; the four cells always sum to its denominator.
    A multi-owner unit counts as 동의 only when its members' agreement reaches the joint
    threshold (else 미확인/보류, or 비동의 once it can no longer be reached)."""
    agree: Count
    disagree: Count
    pending: Count
    unknown: Count


class TrendPoint(BaseModel):
    date: date
    # (Item S) the plotted 의사 확인 기준 rate of that day on the basis named by ``basis``:
    # "ALL" = rate_all (units + owner-unknown assets, each one 미확인 owner; the headline's basis),
    # "OWNER_KNOWN" = intent_rate of a snapshot written before item S (no unassigned count then).
    rate: float
    basis: Literal["ALL", "OWNER_KNOWN"]


class HousingBucket(BaseModel):
    type: str
    count: Count


class PolicyTarget(BaseModel):
    """(M) the APPROVED policy's target of ONE population as entered (e.g. 3/4 GTE = 4분의 3
    이상). Policy, not data."""
    num: int
    den: int
    op: Literal["GTE", "GT"]


class PopulationSummary(BaseModel):
    population: Literal["BUILDING", "LAND"]
    # number of non-excluded voter units of this population; None when hidden / unavailable
    voter_units: int | None
    counts: Counts
    intent_rate: float | None
    official_rate: float | None
    status: Literal["PROVISIONAL", "OFFICIAL", "UNAVAILABLE"]
    # this population's target as a float, OFFICIAL results only
    target_ratio: float | None
    # this population's approved target whatever the status (null without one); never a
    # 달성/미달 verdict for a provisional result
    target: PolicyTarget | None = None
    # (0017) BUILDING only: the approved policy's optional INTERIM (1차) target (``target`` is the
    # final, 2차 one); null without one. A marker only, never a verdict.
    interim_target: PolicyTarget | None = None
    additional_needed: int | None
    # PUBLIC_RATE_BAND_ENABLED only (see docs/12 §3a): ">= n%" lower bound when withheld
    intent_rate_band: int | None = None
    trend: list[TrendPoint]
    # Korean reasons a PROVISIONAL result is not official
    provisional_reasons: list[str] = []
    # True when a small cell hid something in this block
    suppressed: bool = False
    # (0013) LAND only: "BUILDINGLESS" = owners of parcels WITHOUT a building (default policy);
    # "ALL_LOTS" = the owners of the lots under buildings are counted too. None for BUILDING.
    land_basis: Literal["BUILDINGLESS", "ALL_LOTS"] | None = None
    # (Item S) in-scope assets of this population with NO owner yet (호 / 호 없는 건물 / 건물 없는 대);
    # None = not known (snapshot before item S). Small values follow PUBLIC_MIN_CELL.
    unassigned_assets: Count | None = None
    # (Item S) conservative LOWER BOUND agree / (units + unassigned_assets): each unassigned asset is
    # counted as one more owner whose intent is 미확인, so the true rate is never below it
    rate_all: float | None = None


class UnifiedSummary(BaseModel):
    """토지등소유자 한 집단 (도시정비법 제2조 제9호 가목: 토지 또는 건축물의 소유자): 건축물 + 건물 없는
    순수 토지를 사람 단위로 합산 (한 사람이 건물과 토지를 함께 가져도 1인, 시행령 제33조 제1항 제1호 다목).
    The two population blocks above stay as they are; this one is the legal reading."""
    status: Literal["PROVISIONAL", "OFFICIAL", "UNAVAILABLE"]
    # owner-known units (non-excluded); None when hidden / unavailable
    voter_units: int | None
    counts: Counts
    intent_rate: float | None
    # owner-unknown assets, each counted as one unit (건물 호 + 순수 토지)
    unassigned_assets: Count | None = None
    # 모수 = voter_units + unassigned_assets (the maximum denominator); None when withheld
    denominator_all: int | None = None
    rate_all: float | None = None
    trend: list[TrendPoint] = []
    provisional_reasons: list[str] = []
    suppressed: bool = False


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
    # (I) register figures are NOT the actual number of households: many 단독주택 carry 0 (blank) in
    # the 표제부. How many in-scope buildings say 0, for the page's note.
    households_zero_buildings: int = 0
    # imported 전유 호 (BuildingUnit) in scope — may include non-residential 호; None = none imported
    exclusive_units: int | None = None
    exclusive_units_buildings: int = 0
    # (0012) 건물 동의율 and 토지 동의율, side by side; never combined
    building: PopulationSummary
    land: PopulationSummary
    # 토지등소유자 한 집단 (건물 + 순수 토지, 사람 단위). None for a snapshot written before it existed.
    unified: UnifiedSummary | None = None
    by_housing_type: list[HousingBucket]
    data_source: Literal["MOCK", "REAL", "MIXED", "NONE"]
    basis_note: str
    # the small-cell threshold in force (PUBLIC_MIN_CELL; 1 = no hiding, an operator decision)
    min_cell: int = 5
    # (0014) True when the latest result left the 국·공유지 소유자 (kind PUBLIC) out by policy
    public_agency_excluded: bool = False
