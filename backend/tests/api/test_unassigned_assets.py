"""(Item S) Denominator honesty: per population ``unassigned_assets`` (in-scope assets with no owner)
and ``rate_all`` = agree / (units + unassigned), a conservative LOWER BOUND. The 세대 / 단독·건물 /
토지만 tab counts must agree with these numbers.

Fixture (no official list: every stored asset is in scope):
  빌라 V on lot pv : 호 101 (H1, 동의), 102 (H2), 103 (no owner)
  단독 D1 on pd1   : owner S (동의);  단독 D2 on pd2: no owner
  building-less    : L1 대 (A, 동의), L2 대 (none), L3 대 (none), R1 도로 (none), R2 도로 (PUBLIC agency G)
expected:
  건물: units H1, H2, S = 3; unassigned 103 + D2 = 2; rate 2/3, rate_all 2/5
  토지: units A, G = 2;     unassigned L2, L3 = 2 (roads are not counted per parcel); rate 1/2, rate_all 1/4
"""
from fractions import Fraction

import pytest

from app.engine.types import Intent, OwnerKind
from app.models import AssetType, HousingType
from tests import factories as f

UNITS = "/api/admin/assets/units"
BLD = "/api/admin/assets/standalone-buildings"
LAND = "/api/admin/assets/land-only-parcels"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}-ua@example.com", role=role))

    return _go


@pytest.fixture
def world(db_session):
    db = db_session
    h1, h2, s, a = (f.owner(db, n) for n in ("호주1", "호주2", "단독주", "토지주"))
    g = f.owner(db, "종로구(도로)", kind=OwnerKind.PUBLIC, agency="G")
    pv = f.parcel(db, "1111018200100100000", jimok="대")
    v = f.building(db, "R-V", pv)
    u101, u102, _u103 = f.unit(db, v, "101"), f.unit(db, v, "102"), f.unit(db, v, "103")
    f.own(db, h1, AssetType.UNIT, u101)
    f.own(db, h2, AssetType.UNIT, u102)
    pd1 = f.parcel(db, "1111018200100110000", jimok="대")
    pd2 = f.parcel(db, "1111018200100120000", jimok="대")
    d1 = f.building(db, "R-D1", pd1, housing_type=HousingType.DETACHED)
    f.building(db, "R-D2", pd2, housing_type=HousingType.DETACHED)
    f.own(db, s, AssetType.BUILDING, d1)
    f.parcel(db, "1111018200100130000", a, jimok="대")
    f.parcel(db, "1111018200100140000", jimok="대")
    f.parcel(db, "1111018200100150000", jimok="대")
    f.parcel(db, "1111018200100160000", jimok="도로")
    f.parcel(db, "1111018200100170000", g, jimok="도로")
    f.rebuild_and_recalc(db)
    for o in (h1, s, a):
        f.set_intent(db, o, Intent.AGREE)
    snap = f.rebuild_and_recalc(db)
    db.commit()
    return snap.result


def _frac(d):
    return Fraction(d["num"], d["den"])


def test_snapshot_carries_unassigned_and_the_lower_bound(world):
    b, land = world["building_rate"], world["land_rate"]
    assert (b["denominator"], b["unassigned_assets"], b["denominator_all"]) == (3, 2, 5)
    assert _frac(b["intent_rate"]) == Fraction(2, 3) and _frac(b["rate_all"]) == Fraction(2, 5)
    assert (land["denominator"], land["unassigned_assets"], land["denominator_all"]) == (2, 2, 4)
    assert _frac(land["intent_rate"]) == Fraction(1, 2) and _frac(land["rate_all"]) == Fraction(1, 4)
    # a lower bound: never above the owner-known rate
    for r in (b, land):
        assert _frac(r["rate_all"]) <= _frac(r["intent_rate"])
    # the official logic is unchanged (unverified / unassigned assets keep it provisional)
    assert b["provisional"] and land["provisional"]


def test_tab_counts_agree_with_unassigned_and_rate_all(sclient, login_as, world):
    login_as()
    units = sclient.get(UNITS).json()["summary"]
    blds = sclient.get(BLD).json()["summary"]
    lots = sclient.get(LAND).json()["summary"]  # the tab's default basis: 지목 '대' only
    b, land = world["building_rate"], world["land_rate"]
    assert units == {"units": 3, "owner_missing": 1, "agree": 1}
    assert blds == {"buildings": 2, "owner_missing": 1, "agree": 1}
    assert units["owner_missing"] + blds["owner_missing"] == b["unassigned_assets"]
    assert units["agree"] + blds["agree"] == b["counts_by_result"]["AGREE"]
    assert lots == {"parcels": 3, "owner_missing": 2, "agree": 1}
    assert lots["owner_missing"] == land["unassigned_assets"]
    # '3곳 중 동의 1곳' on the tab's 대 parcels; the agency road is one more (assigned) unit
    assert land["counts_by_result"]["AGREE"] == lots["agree"]
    assert land["denominator_all"] == lots["parcels"] + 1  # + the PUBLIC agency unit (R2)


def test_public_and_admin_show_both_numbers(sclient, login_as, world, monkeypatch):
    from app.api.public import reset_public_cache
    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("PUBLIC_MIN_CELL", "1")  # the operator's setting: exact counts
    reset_public_cache()
    try:
        pub = sclient.get("/api/public/summary").json()
    finally:
        get_settings.cache_clear()
        reset_public_cache()
    assert (pub["building"]["unassigned_assets"], pub["building"]["rate_all"]) == (2, 0.4)
    assert pub["building"]["intent_rate"] == pytest.approx(2 / 3)
    assert (pub["land"]["unassigned_assets"], pub["land"]["rate_all"]) == (2, 0.25)
    get_settings.cache_clear()
    reset_public_cache()
    monkeypatch.delenv("PUBLIC_MIN_CELL", raising=False)
    monkeypatch.setenv("PUBLIC_MIN_CELL", "5")  # back to the suite default before anything else reads it
    login_as()
    snap = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert (snap["building_rate"]["unassigned_assets"], snap["building_rate"]["denominator_all"],
            snap["building_rate"]["rate_all"]) == (2, 5, 0.4)
    assert snap["land_rate"]["rate_all"] == 0.25


def test_public_small_cells_hide_the_unassigned_count_and_the_lower_bound(sclient, world):
    """Default PUBLIC_MIN_CELL (5): 2 unassigned is a small cell -> '5 미만', no lower bound."""
    from app.api.public import reset_public_cache
    from app.config import get_settings

    get_settings.cache_clear()  # never reuse a cached PUBLIC_MIN_CELL=1 from another test
    reset_public_cache()
    pub = sclient.get("/api/public/summary").json()["building"]
    assert pub["unassigned_assets"] == {"suppressed": True, "lt": 5}
    assert pub["rate_all"] is None


def test_nothing_at_all_is_never_zero_percent(db_session):
    snap = f.rebuild_and_recalc(db_session).result
    for r in (snap["building_rate"], snap["land_rate"]):
        assert r["denominator_all"] == 0 and r["rate_all"] is None and r["rate_all_float"] is None


def test_only_unassigned_land_is_a_zero_lower_bound_with_its_count(db_session):
    """No land owner at all but two building-less 대: 0 of 2 — a real lower bound (0/2), shown with
    its count, never a rate over an empty denominator."""
    db = db_session
    f.parcel(db, "1111018200100180000", jimok="대")
    f.parcel(db, "1111018200100190000", jimok="대")
    land = f.rebuild_and_recalc(db).result["land_rate"]
    assert (land["denominator"], land["unassigned_assets"], land["denominator_all"]) == (0, 2, 2)
    assert land["intent_rate"] is None and _frac(land["rate_all"]) == 0
