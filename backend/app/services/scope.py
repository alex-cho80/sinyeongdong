"""Calculation scope: which parcels / buildings / units (and so which ownerships)
belong to the 정비구역 편입 필지 (official parcel list).

ONE definition used by the voter-unit rebuild, the provisional rule (data_checks),
the 데이터 검증 lists, the exports, the public summary counts and the admin
dashboard, so map / validation / export / public never disagree.

- A parcel is in scope when it has a ``DistrictParcel`` row (single-district
  system: any district's list counts).
- A building is in scope when ANY of its parcels is listed.
- A building unit is in scope through its building.
- An ownership is in scope when its asset is in scope.
- An owner is in scope when at least one of its ownerships is in scope.

When NO ``DistrictParcel`` row exists yet, everything currently stored is in
scope so staff can work before the list arrives, BUT the calculation is forced
provisional with blocker ``OFFICIAL_LIST_MISSING`` (see ``consent_service``).

Nothing here selects owner contact.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import and_, exists, or_, select, true
from sqlalchemy.orm import Session, aliased

from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    DistrictParcel,
    Owner,
    Ownership,
    Parcel,
)

OFFICIAL_LIST_MISSING = "OFFICIAL_LIST_MISSING"
OUTSIDE_DISTRICT = "OUTSIDE_DISTRICT"


def has_official_list(db: Session) -> bool:
    return bool(db.scalar(select(exists().where(DistrictParcel.id.is_not(None)))))


# ---- SQL conditions (correlated to the outer Parcel / Building / ... entity) --------
def _parcel_listed(parcel_id_col):
    return exists().where(DistrictParcel.parcel_id == parcel_id_col)


def _building_listed(building_id_col):
    bp = aliased(BuildingParcel)
    dp = aliased(DistrictParcel)
    return exists(
        select(bp.id).join(dp, dp.parcel_id == bp.parcel_id).where(bp.building_id == building_id_col)
    )


def _unit_listed(unit_id_col):
    bu = aliased(BuildingUnit)
    bp = aliased(BuildingParcel)
    dp = aliased(DistrictParcel)
    return exists(
        select(bu.id)
        .join(bp, bp.building_id == bu.building_id)
        .join(dp, dp.parcel_id == bp.parcel_id)
        .where(bu.id == unit_id_col)
    )


def _ownership_listed(ownership=Ownership):
    return or_(
        and_(ownership.asset_type == AssetType.LAND, _parcel_listed(ownership.asset_id)),
        and_(ownership.asset_type == AssetType.BUILDING, _building_listed(ownership.asset_id)),
        and_(ownership.asset_type == AssetType.UNIT, _unit_listed(ownership.asset_id)),
    )


@dataclass(frozen=True)
class ScopeSql:
    """SQL conditions for "in scope", evaluated once per request.

    With no official list every condition is ``true()`` (everything in scope).
    """

    official_list: bool

    def parcel(self):
        return _parcel_listed(Parcel.id) if self.official_list else true()

    def building(self):
        return _building_listed(Building.id) if self.official_list else true()

    def unit(self):
        return _unit_listed(BuildingUnit.id) if self.official_list else true()

    def ownership(self, ownership=Ownership):
        return _ownership_listed(ownership) if self.official_list else true()

    def owner(self):
        if not self.official_list:
            return true()
        o = aliased(Ownership)
        return exists(select(o.id).where(o.owner_id == Owner.id, _ownership_listed(o)))

    def ownership_outside(self, ownership=Ownership):
        """Ownerships whose asset is NOT in scope (only meaningful with a list)."""
        if not self.official_list:
            return ~true()
        return ~_ownership_listed(ownership)


def scope_sql(db: Session) -> ScopeSql:
    return ScopeSql(official_list=has_official_list(db))


@dataclass(frozen=True)
class Scope:
    official_list: bool
    parcel_ids: frozenset[uuid.UUID]
    building_ids: frozenset[uuid.UUID]
    unit_ids: frozenset[uuid.UUID]

    def contains(self, asset_type: AssetType | str, asset_id: uuid.UUID) -> bool:
        t = AssetType(asset_type)
        ids = {AssetType.LAND: self.parcel_ids, AssetType.BUILDING: self.building_ids,
               AssetType.UNIT: self.unit_ids}[t]
        return asset_id in ids


def in_scope_assets(db: Session) -> Scope:
    """The in-scope parcel / building / unit id sets (see module docstring)."""
    s = scope_sql(db)
    return Scope(
        official_list=s.official_list,
        parcel_ids=frozenset(db.scalars(select(Parcel.id).where(s.parcel()))),
        building_ids=frozenset(db.scalars(select(Building.id).where(s.building()))),
        unit_ids=frozenset(db.scalars(select(BuildingUnit.id).where(s.unit()))),
    )
