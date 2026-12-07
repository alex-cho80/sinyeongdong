"""Pure domain types for the consent engine (no DB/web imports)."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from typing import Literal


class Intent(str, Enum):
    AGREE = "AGREE"
    DISAGREE = "DISAGREE"
    PENDING = "PENDING"
    UNKNOWN = "UNKNOWN"


class OwnerKind(str, Enum):
    PRIVATE = "PRIVATE"
    PUBLIC = "PUBLIC"


class Population(str, Enum):
    """The two consent populations (user decision, migration 0012):

    - BUILDING: 건물 동의율 — ownerships of a BUILDING (단독·근생 …) or a UNIT (공동주택 호);
    - LAND:     토지 동의율 — ownerships of a LAND parcel (토지소유자, owner COUNT based).

    One person's consent is entered once (per owner) and counts in every population the
    person belongs to."""

    BUILDING = "BUILDING"
    LAND = "LAND"


# asset type -> population (BUILDING and UNIT ownerships are the building side)
POPULATION_OF_ASSET_TYPE: dict[str, Population] = {
    "LAND": Population.LAND,
    "BUILDING": Population.BUILDING,
    "UNIT": Population.BUILDING,
}


@dataclass(frozen=True)
class Owner:
    owner_id: str
    kind: OwnerKind
    agency_id: str | None
    whereabouts_unknown: bool


@dataclass(frozen=True)
class Ownership:
    owner_id: str
    asset_id: str
    # "LAND" | "BUILDING" | "UNIT". None: taken from the asset key prefix ("LAND:<uuid>"),
    # which is how the service builds asset ids.
    asset_type: str | None = None

    @property
    def population(self) -> Population:
        t = self.asset_type or self.asset_id.split(":", 1)[0]
        try:
            return POPULATION_OF_ASSET_TYPE[t]
        except KeyError:
            raise ValueError(f"ownership of unknown asset type {t!r}") from None


@dataclass(frozen=True)
class Policy:
    version: int
    approved: bool
    # 건물 동의율 target (the policy target as before 0012)
    target_ratio: Fraction | None
    target_op: Literal["GTE", "GT"]
    joint_rep_threshold: Fraction
    area_requirement_applies: bool
    # 토지 동의율 target (owner COUNT based). None = the policy has no land target: the land
    # rate stays provisional (LAND_TARGET_NOT_SET) and never shows a target verdict.
    land_target_ratio: Fraction | None = None
    land_target_op: Literal["GTE", "GT"] = "GTE"
    # False (default, statute reading): co-owners of land are ONE 토지소유자 (대표 1인 rule).
    # True: every co-owner of land counts as a separate 토지소유자 (switch after the 구청 confirms).
    land_count_each_coowner: bool = False
    # (0013) Which parcels make up the 토지 population. False (default, the user's rule): only
    # in-scope parcels with NO building on them (the '토지만 있는 필지'); a LAND ownership of a lot
    # under a building (대지권 of a 호 owner, the lot of a 단독/근생 stand-in) creates no land unit.
    # True: owners of the lots under buildings count too (choose only after a legal reading).
    # The selection itself is done by the service (it needs the building-parcel links).
    land_include_building_lots: bool = False
    # (0014) USER DECISION against the default reading of 시행령 제33조 제1항 제5호 (재산관리청 each one
    # 토지등소유자): True = owners of kind PUBLIC create no unit in either population (neither
    # denominator nor numerator). Default False = the statute. Needs 구청 확인; the flag reverts it.
    exclude_public_owners: bool = False
    # (0017) optional INTERIM (1차) 건물 target (target_ratio is the FINAL, 2차 one); same operator
    # (target_op). BUILDING rate only; None = no interim target (behaviour as before 0017).
    interim_target_ratio: Fraction | None = None


@dataclass(frozen=True)
class VoterUnit:
    voter_id: str
    owner_ids: tuple[str, ...]
    asset_ids: tuple[str, ...]
    kind: OwnerKind
    excluded: bool
    reasons: tuple[str, ...]
    # None only for legacy callers/tests that build one mixed population
    population: Population | None = None
