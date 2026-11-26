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


@dataclass(frozen=True)
class Policy:
    version: int
    approved: bool
    target_ratio: Fraction | None
    target_op: Literal["GTE", "GT"]
    joint_rep_threshold: Fraction
    area_requirement_applies: bool


@dataclass(frozen=True)
class VoterUnit:
    voter_id: str
    owner_ids: tuple[str, ...]
    asset_ids: tuple[str, ...]
    kind: OwnerKind
    excluded: bool
    reasons: tuple[str, ...]
