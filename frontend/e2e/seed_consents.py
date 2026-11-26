"""Seed SYNTHETIC consent-entry data into the throwaway e2e database. Runs inside the backend image.

* one building (테스트빌라) on one parcel with three units, owned by 소유자 A / B / C,
  one voter unit each (all intent UNKNOWN), so the admin consent screen has rows to edit,
* three extra throwaway users that share the e2e password / TOTP secret:
  DATA_ENTRY, CONSENT_REVIEWER, READ_ONLY (the SUPER_ADMIN comes from seed_e2e.py).

It is chained after seed_e2e.py in the `backend-e2e` service command, and can be re-run by hand:

    docker compose --profile e2e exec -T backend-e2e python /seed/seed_consents.py

Refuses to run unless DATABASE_URL points at a `*_e2e` database. Idempotent. Synthetic names only. Rows use the default (MANUAL) source on purpose: MOCK data would
switch the public page's data_source to MOCK and change what public.spec.ts exercises.
"""
import os
import sys

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

url = make_url(os.environ["DATABASE_URL"])
if not (url.database or "").endswith("_e2e"):
    sys.exit(f"refusing to seed non-e2e database {url.database!r}")

from app.db import get_engine  # noqa: E402
from app.models import (  # noqa: E402
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    Owner,
    Ownership,
    Parcel,
    User,
)
from app.models.assets import HousingType  # noqa: E402
from app.security.crypto import encrypt_mfa_secret  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402
from app.services.consent_service import recalculate, rebuild_voter_units  # noqa: E402

PASSWORD = os.environ["E2E_PASSWORD"]
TOTP_SECRET = os.environ["E2E_TOTP_SECRET"]
ROLE_USERS = {
    "e2e-dataentry@example.org": "DATA_ENTRY",
    "e2e-reviewer@example.org": "CONSENT_REVIEWER",
    "e2e-readonly@example.org": "READ_ONLY",
}
OWNERS = [("A", "101"), ("B", "102"), ("C", "103")]

with sessionmaker(bind=get_engine())() as db:
    for email, role in ROLE_USERS.items():
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, role=role, active=True, password_hash="x")
            db.add(user)
        user.role = role
        user.password_hash = hash_password(PASSWORD)
        user.mfa_secret_encrypted = encrypt_mfa_secret(TOTP_SECRET)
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
        unit = db.scalar(select(BuildingUnit).where(BuildingUnit.building_id == building.id, BuildingUnit.ho == ho))
        if unit is None:
            unit = BuildingUnit(building_id=building.id, dong="가", ho=ho)
            db.add(unit)
        owner = db.scalar(select(Owner).where(Owner.external_key == f"E2E-OWNER-{letter}"))
        if owner is None:
            owner = Owner(display_name=f"소유자 {letter}", external_key=f"E2E-OWNER-{letter}")
            db.add(owner)
        db.flush()
        if not db.scalar(select(Ownership).where(
            Ownership.owner_id == owner.id, Ownership.asset_type == AssetType.UNIT, Ownership.asset_id == unit.id
        )):
            db.add(Ownership(
                owner_id=owner.id, asset_type=AssetType.UNIT, asset_id=unit.id,
                share_num=1, share_den=1, verified=True,
            ))
    db.flush()
    rebuild_voter_units(db)
    recalculate(db)
    db.commit()
print("consent e2e seed ready (building 테스트빌라, 소유자 A/B/C; users: dataentry, reviewer, readonly)")
