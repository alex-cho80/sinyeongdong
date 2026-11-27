"""대지권 (land share) of a 호 owner — user decision (d), migration 0012.

The owners of the 호 of a building are the 대지권 holders of the building's lot(s): one owner of
a lot -> one land owner; several -> co-owners of that parcel -> ONE land unit by the 공유 대표
rule (or, with the policy switch ``land_count_each_coowner``, each a separate 토지소유자).

So assigning / creating a 호 owner ALSO gives that owner an UNVERIFIED LAND ownership on each
in-scope lot of the 호's building the owner does not hold yet. The share is a 1/1 placeholder:
shares are not a calculation input (counts are persons; persons-vs-shares D4 is open) and the
ownership stays unverified (so the rates stay 잠정) until checked against the 등기부.
Nothing here selects owner contact. No commit.
"""
from __future__ import annotations

import uuid

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models import AssetType, BuildingParcel, Ownership, OwnershipHistory, Parcel, Source
from app.services.scope import scope_sql


def ownership_snapshot(o: Ownership) -> dict:
    return {
        "owner_id": str(o.owner_id),
        "asset_type": AssetType(o.asset_type).value,
        "asset_id": str(o.asset_id),
        "share_num": o.share_num,
        "share_den": o.share_den,
        "verified": o.verified,
    }


def building_lots(db: Session, building_id: uuid.UUID) -> list[uuid.UUID]:
    """The building's IN-SCOPE lots (편입 필지), in PNU order."""
    s = scope_sql(db)
    return list(db.scalars(
        select(Parcel.id).join(BuildingParcel, BuildingParcel.parcel_id == Parcel.id)
        .where(BuildingParcel.building_id == building_id, s.parcel())
        .order_by(Parcel.pnu, Parcel.id)))


def add_land_shares(db: Session, actor_id: uuid.UUID | None, owner_id: uuid.UUID,
                    building_id: uuid.UUID) -> list[Ownership]:
    """Unverified LAND ownerships of ``owner_id`` on the building's lots it does not hold yet
    (with an ownership-history row each). Returns the new rows."""
    made: list[Ownership] = []
    for pid in building_lots(db, building_id):
        held = db.scalar(select(exists().where(
            Ownership.owner_id == owner_id, Ownership.asset_type == AssetType.LAND,
            Ownership.asset_id == pid)))
        if held:
            continue
        o = Ownership(owner_id=owner_id, asset_type=AssetType.LAND, asset_id=pid,
                      share_num=1, share_den=1, verified=False, source=Source.MANUAL)
        db.add(o)
        db.flush()
        db.add(OwnershipHistory(ownership_id=o.id, before=None, after=ownership_snapshot(o),
                                changed_by=actor_id))
        made.append(o)
    db.flush()
    return made
