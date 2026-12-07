"""Public summary: the 통합 (건물 + 순수 토지, 사람 단위) block. Same fixture shape as
test_unified_rate.py (X: 호 101 + 순수 토지; Y: 호 102; 호 103 and a pure lot unassigned)."""
import json

import pytest

from app.api.public import build_summary
from app.engine.types import Intent
from app.models import AssetType
from tests import factories as f


@pytest.fixture
def world(db_session):
    db = db_session
    x, y = f.owner(db, "갑"), f.owner(db, "을")
    free_a = f.parcel(db, "1111018200100010000", x, jimok="대")
    free_b = f.parcel(db, "1111018200100020000", jimok="대")
    vlot = f.parcel(db, "1111018200100050000", jimok="대")
    villa = f.building(db, "R-VILLA", vlot)
    u101, u102 = f.unit(db, villa, "101"), f.unit(db, villa, "102")
    f.unit(db, villa, "103")
    f.own(db, x, AssetType.UNIT, u101)
    f.own(db, y, AssetType.UNIT, u102)
    f.official_list(db, free_a, free_b, vlot)
    f.approve_policy_land(db)
    f.set_intent(db, x, Intent.AGREE, verified=True)
    f.set_intent(db, y, Intent.AGREE, verified=True)
    f.rebuild_and_recalc(db)
    db.flush()


def test_unified_block_when_nothing_is_hidden(db_session, world):
    u = build_summary(db_session, min_cell=1)["unified"]
    assert u["status"] == "PROVISIONAL"
    assert (u["voter_units"], u["unassigned_assets"], u["denominator_all"]) == (2, 2, 4)
    assert u["counts"]["agree"] == 2 and u["rate_all"] == 0.5
    # no threshold / 필요 동의 수 on the public side (user decision): admin dashboard only
    assert "targets" not in u


def test_unified_block_is_withheld_under_the_small_cell_rule(db_session, world):
    u = build_summary(db_session, min_cell=5)["unified"]
    assert u["suppressed"] is True
    assert u["denominator_all"] is None and u["rate_all"] is None
    assert u["voter_units"] is None and u["intent_rate"] is None


def test_unified_block_carries_no_personal_data(db_session, world):
    body = json.dumps(build_summary(db_session, min_cell=1), ensure_ascii=False)
    assert "갑" not in body and "을" not in body


def test_pre_unified_snapshot_has_no_block(db_session, world):
    from sqlalchemy import select

    from app.models import CalculationSnapshot

    snap = db_session.scalars(select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())).first()
    res = dict(snap.result)
    res.pop("unified_rate")
    snap.result = res
    db_session.flush()
    assert build_summary(db_session, min_cell=1)["unified"] is None
