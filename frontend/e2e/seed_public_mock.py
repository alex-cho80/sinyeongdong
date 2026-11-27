"""Optional: seed MOCK-source data into the throwaway e2e database so the public
page can be checked with real numbers (Playwright `numbers shown come from the API`).

    docker compose --profile e2e exec -T backend-e2e python - < frontend/e2e/seed_public_mock.py
    docker compose --profile e2e exec -T backend-e2e python - clear < frontend/e2e/seed_public_mock.py

Refuses to run unless DATABASE_URL points at a `*_e2e` database. Idempotent:
it removes its own rows (register_id/pnu prefix `E2E-`) before inserting.
"""
import os
import sys
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

url = make_url(os.environ["DATABASE_URL"])
if not (url.database or "").endswith("_e2e"):
    sys.exit(f"refusing to seed non-e2e database {url.database!r}")

from app.db import get_engine  # noqa: E402
from app.models import Building, CalculationSnapshot  # noqa: E402
from app.models.assets import HousingType  # noqa: E402
from app.models.base import Source  # noqa: E402

TYPES = [(HousingType.DETACHED, 12), (HousingType.MULTI_UNIT, 9), (HousingType.APARTMENT, 3)]


def result(day: int) -> dict:
    agree = 20 + day * 2
    return {
        "as_of": date.today().isoformat(),
        "provisional": True,
        "reasons": [],
        "denominator": 80,
        "counts_by_intent": {"AGREE": agree, "DISAGREE": 15, "PENDING": 12, "UNKNOWN": 80 - agree - 27},
        "intent_agree": agree,
        "official_agree": 0,
        "intent_rate_float": agree / 80,
        "official_rate_float": None,
        "target_reached": None,
        "additional_needed": None,
        # (M) a synthetic APPROVED target (3/4 이상) so the provisional page shows 목표 동의율 and its
        # marker, but never a gap / 도달 verdict (the snapshot is provisional)
        "policy": {"version": 9999, "approved": True, "target_ratio": {"num": 3, "den": 4},
                   "target_op": "GTE"},
    }


with sessionmaker(bind=get_engine())() as db:
    db.execute(delete(Building).where(Building.register_id.like("E2E-%")))
    db.execute(delete(CalculationSnapshot).where(CalculationSnapshot.policy_version == 9999))
    if "clear" not in sys.argv[1:]:
        for htype, n in TYPES:
            for i in range(n):
                db.add(Building(register_id=f"E2E-{htype.value}-{i}", housing_type=htype, source=Source.MOCK,
                                household_count=2, dwelling_count=2))
        for day in range(3):
            db.add(CalculationSnapshot(
                as_of=datetime.now(UTC), created_at=datetime.now(UTC) - timedelta(days=2 - day),
                policy_version=9999, input_hash="e" * 64, result=result(day),
            ))
    db.commit()
print("public mock seed", "cleared" if "clear" in sys.argv[1:] else "ready")
