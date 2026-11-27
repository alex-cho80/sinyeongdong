"""Seed / clear SYNTHETIC consent-entry data in the throwaway e2e database (backend image).

seed:  one building (테스트빌라) on one parcel with three units owned by 소유자 A / B / C (one 건물
       unit each, all intent UNKNOWN); the parcel has no land ownership
seed-land: (0012) gives each of A / B / C the 대지권 (LAND share) of the parcel, as the app does when
       a 호 owner is assigned, so the 토지 population has ONE 공유 unit of A, B and C plus three throwaway users sharing the e2e password / TOTP
       secret: DATA_ENTRY, CONSENT_REVIEWER, READ_ONLY, ADMIN (the SUPER_ADMIN comes from seed_e2e.py).
clear: removes everything seeded and every other data row (all tables except users/sessions and the
       e2e SUPER_ADMIN), so the database is empty again for the public empty-state test.

Nothing is seeded at stack start-up. The consent-entry spec calls the `e2e-seeder` service
(e2e/seeder.py, which imports this module) in beforeAll and clears in afterAll; by hand:

    docker compose --profile e2e run --rm e2e-seeder python /seed/seed_consents.py seed|clear

Refuses to run unless DATABASE_URL points at a `*_e2e` database. Idempotent. Synthetic names only.
Rows use the default (MANUAL) source.
"""
import os
import sys

from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

KEEP_TABLES = {"users", "sessions", "alembic_version"}
ROLE_USERS = {
    "e2e-dataentry@example.org": "DATA_ENTRY",
    "e2e-reviewer@example.org": "CONSENT_REVIEWER",
    "e2e-readonly@example.org": "READ_ONLY",
    "e2e-adminrole@example.org": "ADMIN",
}
OWNERS = [("A", "101"), ("B", "102"), ("C", "103")]
TMP_USER_PREFIX = "e2e-tmp-"


def _guard() -> None:
    url = make_url(os.environ["DATABASE_URL"])
    if not (url.database or "").endswith("_e2e"):
        sys.exit(f"refusing to touch non-e2e database {url.database!r}")


def seed() -> None:
    _guard()
    from app.db import get_engine
    from app.models import (
        AssetType,
        Building,
        BuildingParcel,
        BuildingUnit,
        Owner,
        Ownership,
        Parcel,
        User,
    )
    from app.models.assets import HousingType
    from app.security.crypto import encrypt_mfa_secret
    from app.security.passwords import hash_password
    from app.services.consent_service import rebuild_voter_units, recalculate

    password = os.environ["E2E_PASSWORD"]
    totp_secret = os.environ["E2E_TOTP_SECRET"]
    with sessionmaker(bind=get_engine())() as db:
        for email, role in ROLE_USERS.items():
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, role=role, active=True, password_hash="x")
                db.add(user)
            user.role = role
            user.password_hash = hash_password(password)
            user.mfa_secret_encrypted = encrypt_mfa_secret(totp_secret)
            user.mfa_enrolled = True
            user.active = True

        parcel = db.scalar(select(Parcel).where(Parcel.pnu == "9999900000000000001"))
        if parcel is None:
            parcel = Parcel(pnu="9999900000000000001", address="서울 종로구 신영동 테스트 1-1")
            db.add(parcel)
        building = db.scalar(select(Building).where(Building.register_id == "E2E-CONSENT-1"))
        if building is None:
            building = Building(
                register_id="E2E-CONSENT-1", name="테스트빌라", housing_type=HousingType.MULTI_UNIT,
                household_count=3, dwelling_count=3,
            )
            db.add(building)
        db.flush()
        if not db.scalar(select(BuildingParcel).where(
            BuildingParcel.building_id == building.id, BuildingParcel.parcel_id == parcel.id
        )):
            db.add(BuildingParcel(building_id=building.id, parcel_id=parcel.id))

        for letter, ho in OWNERS:
            unit = db.scalar(select(BuildingUnit).where(
                BuildingUnit.building_id == building.id, BuildingUnit.ho == ho))
            if unit is None:
                unit = BuildingUnit(building_id=building.id, dong="가", ho=ho)
                db.add(unit)
            owner = db.scalar(select(Owner).where(Owner.external_key == f"E2E-OWNER-{letter}"))
            if owner is None:
                owner = Owner(display_name=f"소유자 {letter}", external_key=f"E2E-OWNER-{letter}")
                db.add(owner)
            db.flush()
            if not db.scalar(select(Ownership).where(
                Ownership.owner_id == owner.id, Ownership.asset_type == AssetType.UNIT,
                Ownership.asset_id == unit.id,
            )):
                db.add(Ownership(
                    owner_id=owner.id, asset_type=AssetType.UNIT, asset_id=unit.id,
                    share_num=1, share_den=1, verified=True,
                ))

        db.flush()
        rebuild_voter_units(db)
        recalculate(db)
        db.commit()


def seed_land() -> None:
    """(0012) the 대지권 of 소유자 A / B / C on the seeded parcel (run after seed())."""
    _guard()
    from app.db import get_engine
    from app.models import AssetType, Owner, Ownership, Parcel
    from app.services.consent_service import rebuild_voter_units, recalculate

    with sessionmaker(bind=get_engine())() as db:
        parcel = db.scalar(select(Parcel).where(Parcel.pnu == "9999900000000000001"))
        for letter, _ho in OWNERS:
            owner = db.scalar(select(Owner).where(Owner.external_key == f"E2E-OWNER-{letter}"))
            if not db.scalar(select(Ownership).where(
                Ownership.owner_id == owner.id, Ownership.asset_type == AssetType.LAND,
                Ownership.asset_id == parcel.id,
            )):
                db.add(Ownership(owner_id=owner.id, asset_type=AssetType.LAND, asset_id=parcel.id,
                                 share_num=1, share_den=3, verified=True))
        db.flush()
        rebuild_voter_units(db)
        recalculate(db)
        db.commit()


GIS_PNU = "99998000000000{:05d}"
GIS_ADDR = "서울 종로구 신영동 지도시험 {}"
# k -> intents. Two entries = two distinct voter units (land owner + building owner).
GIS_PLAN = {
    0: ["AGREE"], 1: ["DISAGREE"], 2: ["PENDING"], 3: ["UNKNOWN"],
    4: ["AGREE", "AGREE"],  # uniform now; the e2e flips one unit and expects MIXED
    5: ["UNKNOWN"], 6: [], 7: ["AGREE", "DISAGREE"],  # 7 is MIXED from the start
    8: [],
}


def seed_gis() -> None:
    """A 3x3 parcel grid WITHOUT geometry (the spec imports boundary + polygons through the real GIS
    endpoints) plus synthetic owners so the parcels end up with different consent statuses. Also
    creates the district (boundary_status UNAVAILABLE). Run after seed() (users) on an empty db."""
    _guard()
    from app.db import get_engine
    from app.models import (
        AssetType,
        Building,
        BuildingParcel,
        District,
        Owner,
        Ownership,
        Parcel,
    )
    from app.services.consent_service import rebuild_voter_units, recalculate

    with sessionmaker(bind=get_engine())() as db:
        db.add(District(name="E2E 지도 시험 구역", boundary_status="UNAVAILABLE"))
        wanted: list[tuple[Owner, str]] = []
        parcels: dict[int, Parcel] = {}
        for k, intents in GIS_PLAN.items():
            parcel = Parcel(pnu=GIS_PNU.format(k), address=GIS_ADDR.format(k), jimok="대", area_m2=100 + k)
            db.add(parcel)
            db.flush()
            parcels[k] = parcel
            for n, intent in enumerate(intents):
                owner = Owner(kind="PRIVATE", display_name=f"지도소유자 {k}-{n}", external_key=f"E2E-GIS-{k}-{n}")
                db.add(owner)
                db.flush()
                if n == 0:
                    asset_type, asset_id = AssetType.LAND, parcel.id
                else:  # a building on the parcel owned by someone else: a separate voter unit
                    b = Building(register_id=f"E2E-GIS-B{k}", name=f"지도시험빌딩 {k}", household_count=1, dwelling_count=1)
                    db.add(b)
                    db.flush()
                    db.add(BuildingParcel(building_id=b.id, parcel_id=parcel.id))
                    asset_type, asset_id = AssetType.BUILDING, b.id
                db.add(Ownership(owner_id=owner.id, asset_type=asset_type, asset_id=asset_id,
                                 share_num=1, share_den=1, verified=True))
                wanted.append((owner, intent))
        # ONE building standing on parcels 3 and 6 with a single owner (voter unit): editing it from one
        # parcel must recolour the other one too (parcel 3 also has its own land owner)
        shared = Building(register_id="E2E-GIS-SHARED", name="지도시험 공유건물", household_count=1, dwelling_count=1)
        db.add(shared)
        db.flush()
        for k in (3, 6):
            db.add(BuildingParcel(building_id=shared.id, parcel_id=parcels[k].id))
        so = Owner(kind="PRIVATE", display_name="지도소유자 S", external_key="E2E-GIS-SHARED-OWNER")
        db.add(so)
        db.flush()
        db.add(Ownership(owner_id=so.id, asset_type=AssetType.BUILDING, asset_id=shared.id,
                         share_num=1, share_den=1, verified=True))
        wanted.append((so, "UNKNOWN"))
        db.flush()
        rebuild_voter_units(db)
        db.flush()
        # (0012) consent is per OWNER: set each owner's own record (created by the rebuild)
        from app.models import OwnerConsent

        for owner, intent in wanted:
            rec = db.scalars(select(OwnerConsent).where(OwnerConsent.owner_id == owner.id)).one()
            rec.intent = intent
        db.flush()
        recalculate(db)
        db.commit()


def clear() -> None:
    _guard()
    from app.db import get_engine
    from app.models import Session as SessionRow
    from app.models import User
    from app.models.base import Base

    with sessionmaker(bind=get_engine())() as db:
        # role users + throwaway users created through the UI by settings.spec.ts
        ids = list(db.scalars(select(User.id).where(
            User.email.in_(list(ROLE_USERS)) | User.email.like(f"{TMP_USER_PREFIX}%"))))
        tables = [t.name for t in Base.metadata.sorted_tables if t.name not in KEEP_TABLES]
        if tables:
            db.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"))
        if ids:
            db.execute(delete(SessionRow).where(SessionRow.user_id.in_(ids)))
            db.execute(delete(User).where(User.id.in_(ids)))
        db.commit()


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "seed"
    {"seed": seed, "seed-land": seed_land, "seed-gis": seed_gis, "clear": clear}[action]()
    print(f"consent e2e {action} done")
