from datetime import UTC, datetime

import pytest
from sqlalchemy import delete

from app.engine.types import OwnerKind
from app.models import (
    Building,
    BuildingUnit,
    CalculationSnapshot,
    HousingType,
    Owner,
    Parcel,
    Source,
)
from app.security import crypto

URL = "/api/public/summary"
OWNER_NAME = "홍길동비밀"
OWNER_CONTACT = "010-5555-4444"


@pytest.fixture(autouse=True)
def _reset(db_session):
    from app.api.public import reset_public_cache
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    yield
    reset_public_cache()
    public_limiter.clear()


@pytest.fixture
def pc(client):
    return client


def _rate(agree, disagree, pending, unknown, provisional, intent_rate, official_rate,
          additional_needed, denominator, intent_agree, official_agree, target):
    total = agree + disagree + pending + unknown
    return {
        "denominator": total if denominator is None else denominator,
        "counts_by_result": {"AGREE": agree, "DISAGREE": disagree,
                             "PENDING": pending, "UNKNOWN": unknown},
        "intent_agree": agree if intent_agree is None else intent_agree,
        "official_agree": official_agree,
        "intent_rate_float": intent_rate,
        "official_rate_float": official_rate,
        "provisional": provisional,
        "reasons": [],
        "target": target,
        "target_reached": None,
        "additional_needed": None if provisional else additional_needed,
    }


def snap(db, agree=0, disagree=0, pending=0, unknown=0, provisional=True,
         intent_rate=0.1, official_rate=None, target_ratio=None,
         additional_needed=None, denominator=None,
         intent_agree=None, official_agree=0, when=None, policy=None, land=None):
    """A current (0012) snapshot. The given cells are the 건물 (building) rate; ``land`` (a dict of
    the same keyword arguments) gives the 토지 rate, which is otherwise an EMPTY population."""
    if policy is None:
        policy = {"approved": not provisional,
                  "target_ratio": None if provisional else {"num": 66, "den": 100},
                  "target_op": "GTE"}
    t = policy.get("target_ratio")
    target = {**t, "op": policy.get("target_op") or "GTE"} if t else None
    b = _rate(agree, disagree, pending, unknown, provisional, intent_rate, official_rate,
              additional_needed, denominator, intent_agree, official_agree, target)
    lk = {"agree": 0, "disagree": 0, "pending": 0, "unknown": 0, "provisional": provisional,
          "intent_rate": None, "official_rate": None, "additional_needed": None,
          "denominator": None, "intent_agree": None, "official_agree": 0, "target": None,
          **(land or {})}
    s = CalculationSnapshot(
        as_of=datetime.now(UTC),
        created_at=when,
        policy_version=0,
        input_hash="h" * 64,
        result={
            "schema": 2,
            "as_of": "2026-11-26",
            "provisional": provisional,
            "reasons": [],
            "blockers": [],
            "policy": policy,
            "building_rate": b,
            "land_rate": _rate(**lk),
        },
    )
    db.add(s)
    db.flush()
    return s


def bld(db, n, htype, source=Source.IMPORT):
    for i in range(n):
        db.add(Building(register_id=f"{htype.value}-{i}", housing_type=htype, source=source))
    db.flush()


def get(client):
    r = client.get(URL)
    assert r.status_code == 200, r.text
    return r.json()


def test_small_cell_suppressed(pc, db_session):
    snap(db_session, agree=4, disagree=10, pending=10, unknown=16)
    c = get(pc)["building"]["counts"]
    assert c["agree"] == {"suppressed": True, "lt": 5}
    assert c["unknown"] == 16  # largest cell stays visible


def test_suppression_not_recoverable_by_subtraction(pc, db_session):
    snap(db_session, agree=4, disagree=10, pending=12, unknown=14, intent_rate=0.1)
    d = get(pc)
    hidden = [v for v in d["building"]["counts"].values() if isinstance(v, dict)]
    assert d["building"]["voter_units"] is None
    assert len(hidden) >= 2
    assert d["building"]["intent_rate"] is None and d["building"]["official_rate"] is None
    assert d["building"]["trend"] == []
    assert "개인 식별 방지" in d["basis_note"]


def test_no_suppression_shows_everything(pc, db_session):
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10, intent_rate=0.25)
    d = get(pc)
    assert d["building"]["counts"] == {"agree": 10, "disagree": 10,
                           "pending": 10, "unknown": 10}
    assert d["building"]["voter_units"] == 40
    assert d["building"]["intent_rate"] == 0.25
    # a snapshot without unassigned_assets (written before item S): the owner-known figure, marked as such
    assert len(d["building"]["trend"]) == 1 and d["building"]["trend"][0]["rate"] == 0.25
    assert set(d["building"]["trend"][0]) == {"date", "rate", "basis"}
    assert d["building"]["trend"][0]["basis"] == "OWNER_KNOWN"
    assert "의사 확인 기준" in d["basis_note"] and "공식" in d["basis_note"]
    assert "30일" not in d["basis_note"]


def test_zero_cells_shown_as_zero(pc, db_session):
    snap(db_session, agree=20, disagree=0, pending=0, unknown=20)
    d = get(pc)
    assert d["building"]["counts"]["disagree"] == 0 and d["building"]["counts"]["pending"] == 0
    assert d["building"]["voter_units"] == 40


def test_zero_cell_with_suppression_still_hides_second(pc, db_session):
    snap(db_session, agree=3, disagree=0, pending=0, unknown=30)
    d = get(pc)
    assert d["building"]["counts"]["agree"]["suppressed"] is True
    assert d["building"]["counts"]["unknown"]["suppressed"] is True
    assert d["building"]["counts"]["disagree"] == 0
    assert d["building"]["voter_units"] is None


def test_only_positive_cell_is_small_everything_derivable_is_withheld(pc, db_session):
    """The ONLY positive cell is below the threshold (no second cell can be hidden): the
    total, every rate, the trend and the additional-needed figure are withheld, so the
    small count cannot be read back from them; zero cells stay real zeros."""
    snap(db_session, agree=3, disagree=0, pending=0, unknown=0, intent_rate=1.0,
         official_rate=1.0, official_agree=3, provisional=False, additional_needed=0)
    d = get(pc)
    assert d["building"]["counts"]["agree"] == {"suppressed": True, "lt": 5}
    assert (d["building"]["counts"]["disagree"], d["building"]["counts"]["pending"], d["building"]["counts"]["unknown"]) == (0, 0, 0)
    assert d["building"]["voter_units"] is None
    assert d["building"]["intent_rate"] is None and d["building"]["official_rate"] is None
    assert d["building"]["additional_needed"] is None and d["building"]["trend"] == []


def test_zero_denominator_shows_unavailable_not_zero(pc, db_session):
    snap(db_session, denominator=0, intent_rate=None)
    d = get(pc)
    assert d["building"]["status"] == "UNAVAILABLE"
    assert d["building"]["intent_rate"] is None and d["building"]["official_rate"] is None


def test_no_snapshot_unavailable(pc):
    d = get(pc)
    assert d["building"]["status"] == "UNAVAILABLE"
    assert d["building"]["voter_units"] is None and d["as_of"] is None and d["updated_at"] is None
    assert d["building"]["intent_rate"] is None and d["building"]["trend"] == []
    assert d["building"]["target_ratio"] is None and d["building"]["additional_needed"] is None


def test_target_ratio_null_when_provisional(pc, db_session):
    snap(db_session, 10, 10, 10, 10, provisional=True, target_ratio=0.66,
         additional_needed=5, official_rate=0.2, official_agree=8)
    d = get(pc)
    assert d["building"]["status"] == "PROVISIONAL"
    assert d["building"]["target_ratio"] is None and d["building"]["additional_needed"] is None
    # (0012) a provisional block never shows an official rate (defensive, even if stored)
    assert d["building"]["official_rate"] is None


def test_official_exposes_target(pc, db_session):
    snap(db_session, 10, 10, 10, 10, provisional=False, target_ratio=0.66,
         additional_needed=5, official_rate=0.2, official_agree=8)
    d = get(pc)
    assert d["building"]["status"] == "OFFICIAL"
    assert d["building"]["target_ratio"] == 0.66 and d["building"]["additional_needed"] == 5


def test_housing_type_below_threshold_merged_into_other(pc, db_session):
    bld(db_session, 10, HousingType.MULTI_UNIT)
    bld(db_session, 2, HousingType.APARTMENT)
    bld(db_session, 3, HousingType.ROW_HOUSE)
    bld(db_session, 1, HousingType.OTHER)
    by = {b["type"]: b["count"] for b in get(pc)["by_housing_type"]}
    assert by["기타"] == 6
    assert "아파트" not in by and "연립" not in by
    assert by["다세대"] == 10


def test_still_small_other_is_suppressed(pc, db_session):
    bld(db_session, 10, HousingType.MULTI_UNIT)
    bld(db_session, 2, HousingType.APARTMENT)
    bld(db_session, 1, HousingType.ROW_HOUSE)
    by = {b["type"]: b["count"] for b in get(pc)["by_housing_type"]}
    assert by["기타"] == {"suppressed": True, "lt": 5}
    assert by["다세대"] == 10


def test_unconfirmed_buildings_counted_as_unclassified(pc, db_session):
    for i in range(6):
        db_session.add(Building(register_id=f"U{i}", housing_type=HousingType.UNCLASSIFIED,
                                housing_type_suggested="APARTMENT", source=Source.IMPORT))
    db_session.flush()
    by = {b["type"]: b["count"] for b in get(pc)["by_housing_type"]}
    assert by == {"미분류": 6}


def test_summary_marks_mock_data(pc, db_session):
    db_session.add(Parcel(pnu="1" * 19, source=Source.MOCK))
    db_session.flush()
    assert get(pc)["data_source"] == "MOCK"


def test_data_source_variants(pc, db_session):
    from app.api.public import reset_public_cache

    assert get(pc)["data_source"] == "NONE"
    reset_public_cache()
    db_session.add(Parcel(pnu="2" * 19, source=Source.IMPORT))
    db_session.flush()
    assert get(pc)["data_source"] == "REAL"
    reset_public_cache()
    db_session.add(Parcel(pnu="3" * 19, source=Source.MOCK))
    db_session.flush()
    assert get(pc)["data_source"] == "MIXED"


def test_owner_source_counts_for_data_source(pc, db_session):
    db_session.add(Owner(display_name="x", source=Source.MOCK))
    db_session.flush()
    assert get(pc)["data_source"] == "MOCK"


def test_counts_of_assets(pc, db_session):
    db_session.add_all([Parcel(pnu="4" * 19, source=Source.MOCK),
                        Parcel(pnu="5" * 19, source=Source.MOCK)])
    db_session.add(Building(register_id="A", household_count=3, dwelling_count=2,
                            source=Source.MOCK))
    db_session.add(Building(register_id="B", household_count=4, dwelling_count=None,
                            source=Source.MOCK))
    db_session.flush()
    d = get(pc)
    # I1: a partial sum is never shown as a total: B has no 가구수 -> dwellings unknown
    assert (d["parcels"], d["buildings"], d["households"], d["dwellings"]) == (2, 2, 7, None)
    assert d["households_unknown_buildings"] == 0 and d["dwellings_unknown_buildings"] == 1


def test_households_unknown_when_any_building_lacks_the_value(pc, db_session):
    db_session.add(Building(register_id="A", household_count=3, dwelling_count=0))
    db_session.add(Building(register_id="B", household_count=None, dwelling_count=0))
    db_session.add(Building(register_id="C", household_count=None, dwelling_count=0))
    db_session.flush()
    d = get(pc)
    assert d["households"] is None and d["households_unknown_buildings"] == 2
    assert d["dwellings"] == 0 and d["dwellings_unknown_buildings"] == 0  # a real 0


def test_households_unknown_without_buildings(pc):
    d = get(pc)
    assert d["buildings"] == 0
    assert d["households"] is None and d["dwellings"] is None  # never a fake 0
    assert d["households_unknown_buildings"] == 0


def test_owner_and_contact_never_in_body(pc, db_session):
    db_session.add(Owner(kind=OwnerKind.PRIVATE, display_name=OWNER_NAME,
                         contact_encrypted=crypto.encrypt(OWNER_CONTACT),
                         source=Source.MOCK))
    db_session.flush()
    snap(db_session, 10, 10, 10, 10)
    r = pc.get(URL)
    assert OWNER_NAME not in r.text and OWNER_CONTACT not in r.text
    assert "voter_id" not in r.text and "owner" not in r.text


def test_cache_header(pc):
    # C3.3: default public cache 60 s (was 15 s)
    r = pc.get(URL)
    assert r.headers["cache-control"] == "public, max-age=60"


def test_response_cached_in_process(pc, db_session):
    snap(db_session, 10, 10, 10, 10)
    a = get(pc)
    db_session.execute(delete(CalculationSnapshot))
    assert get(pc) == a


def test_public_endpoint_rate_limited(pc, monkeypatch):
    # C3.2: only cache misses count (cache off here), default 60 per minute per client
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "public_cache_seconds", 0)
    for _ in range(60):
        assert pc.get(URL).status_code == 200
    r = pc.get(URL)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_public_non_get_is_405(pc, method):
    assert getattr(pc, method)(URL).status_code == 405
    assert getattr(pc, method)("/api/public/anything").status_code == 405


def test_public_post_is_405(pc):
    assert pc.post(URL, json={}).status_code == 405


def test_public_works_without_cookie(pc, db_session):
    snap(db_session, 10, 10, 10, 10)
    pc.cookies.clear()
    assert pc.get(URL).status_code == 200
    pc.cookies.set("session", "garbage")
    assert pc.get(URL).status_code == 200


# ---- review fixes: rates / trend must not reveal small counts ----------------
def test_official_agree_small_hides_official_rate_and_additional(pc, db_session):
    snap(db_session, 10, 10, 10, 10, provisional=False, target_ratio=0.66,
         additional_needed=21, official_rate=0.025, official_agree=1)
    d = get(pc)
    assert d["building"]["counts"] == {"agree": 10, "disagree": 10,
                           "pending": 10, "unknown": 10}
    assert d["building"]["official_rate"] is None and d["building"]["additional_needed"] is None
    assert d["building"]["status"] == "OFFICIAL"
    assert d["building"]["intent_rate"] is not None


def test_small_cells_are_hidden_per_population_independently(pc, db_session):
    """(0012) the same small-cell rule applies to each population's own cells: a small 토지 cell
    hides the 토지 block (and its complement), never the 건물 block, and vice versa."""
    snap(db_session, 10, 10, 10, 10, intent_rate=0.25,
         land={"agree": 3, "disagree": 10, "pending": 10, "unknown": 12, "intent_rate": 3 / 35})
    d = get(pc)
    b, land = d["building"], d["land"]
    assert b["counts"] == {"agree": 10, "disagree": 10, "pending": 10, "unknown": 10}
    assert b["intent_rate"] == 0.25 and b["voter_units"] == 40 and b["suppressed"] is False
    assert land["counts"]["agree"] == {"suppressed": True, "lt": 5}
    assert sum(isinstance(v, dict) for v in land["counts"].values()) >= 2  # complement hidden
    assert land["intent_rate"] is None and land["voter_units"] is None and land["trend"] == []
    assert land["suppressed"] is True and "개인 식별 방지" in d["basis_note"]


def test_land_and_building_blocks_carry_their_own_target(pc, db_session):
    pol = {"approved": True, "target_ratio": {"num": 3, "den": 4}, "target_op": "GTE"}
    snap(db_session, 10, 10, 10, 10, provisional=False, official_rate=0.25, official_agree=10,
         additional_needed=20, policy=pol,
         land={"agree": 10, "disagree": 10, "pending": 10, "unknown": 10, "provisional": False,
               "intent_rate": 0.25, "official_rate": 0.25, "official_agree": 10,
               "additional_needed": 2, "target": {"num": 3, "den": 10, "op": "GTE"}})
    d = get(pc)
    assert d["building"]["target"] == {"num": 3, "den": 4, "op": "GTE"}
    assert d["land"]["target"] == {"num": 3, "den": 10, "op": "GTE"}
    assert d["land"]["target_ratio"] == 0.3 and d["land"]["additional_needed"] == 2
    assert d["building"]["population"] == "BUILDING" and d["land"]["population"] == "LAND"
    assert "intent_rate" not in d and "counts" not in d and "official_status" not in d


def test_land_without_target_is_provisional_with_a_reason(pc, db_session):
    snap(db_session, 10, 10, 10, 10, provisional=False, official_rate=0.25, official_agree=10,
         policy={"approved": True, "target_ratio": {"num": 3, "den": 4}, "target_op": "GTE"},
         land={"agree": 10, "disagree": 10, "pending": 10, "unknown": 10, "provisional": True,
               "intent_rate": 0.25})
    s = db_session.query(CalculationSnapshot).one()
    s.result = {**s.result, "land_rate": {**s.result["land_rate"],
                                          "reasons": ["LAND_TARGET_NOT_SET"]}}
    db_session.flush()
    d = get(pc)
    assert d["building"]["status"] == "OFFICIAL"
    assert d["land"]["status"] == "PROVISIONAL" and d["land"]["target"] is None
    assert d["land"]["provisional_reasons"] == ["토지 목표 동의율 미설정 (잠정)"]
    assert d["land"]["official_rate"] is None and d["land"]["intent_rate"] == 0.25


def test_numerator_equal_to_min_is_shown(pc, db_session):
    snap(db_session, 5, 10, 10, 15, intent_rate=0.125, official_agree=5,
         official_rate=0.125, provisional=False)
    d = get(pc)
    assert d["building"]["intent_rate"] == 0.125 and d["building"]["official_rate"] == 0.125


def test_complement_small_hides_rate(pc, db_session):
    snap(db_session, 10, 10, 10, 10, official_agree=38, official_rate=0.95)
    assert get(pc)["building"]["official_rate"] is None


def test_older_small_trend_days_dropped(pc, db_session):
    from datetime import timedelta

    now = datetime.now(UTC)
    snap(db_session, agree=2, disagree=10, pending=10, unknown=18, intent_rate=0.05,
         when=now - timedelta(days=5))
    snap(db_session, agree=2, disagree=0, pending=0, unknown=1, intent_rate=0.66,
         denominator=3, when=now - timedelta(days=4))
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10, intent_rate=0.25,
         when=now - timedelta(days=3))
    snap(db_session, agree=12, disagree=10, pending=10, unknown=8, intent_rate=0.3)
    d = get(pc)
    rates = [t["rate"] for t in d["building"]["trend"]]
    assert rates == [0.25, 0.3]


# ---- (I) honest household metrics --------------------------------------------------------------
def test_register_households_report_zero_valued_buildings_and_imported_units(pc, db_session):
    """세대수/가구수 are the register's (표제부) figures — many 단독주택 carry 0 there — and the imported
    전유 호 count is reported separately with the number of buildings it covers; neither is the
    actual number of households."""
    a = Building(register_id="A", household_count=0, dwelling_count=0)       # 단독: blank -> 0 in the register
    b = Building(register_id="B", household_count=6, dwelling_count=6)
    c = Building(register_id="C", household_count=0, dwelling_count=1)
    db_session.add_all([a, b, c])
    db_session.flush()
    for ho in ("101", "102", "103", "B01"):  # B01: a non-residential 전유 호 is still a 호
        db_session.add(BuildingUnit(building_id=b.id, ho=ho))
    db_session.flush()
    d = get(pc)
    assert (d["households"], d["dwellings"]) == (6, 7)
    assert d["households_zero_buildings"] == 2
    assert (d["exclusive_units"], d["exclusive_units_buildings"]) == (4, 1)


def test_no_imported_units_is_unknown_not_zero(pc, db_session):
    db_session.add(Building(register_id="A", household_count=2, dwelling_count=2))
    db_session.flush()
    d = get(pc)
    assert d["exclusive_units"] is None and d["exclusive_units_buildings"] == 0
    assert d["households_zero_buildings"] == 0


# ---- (M) the policy target and the banded lower bound ---------------------------------------
APPROVED_3_4 = {"version": 3, "approved": True, "target_ratio": {"num": 3, "den": 4}, "target_op": "GTE"}


def test_approved_target_is_exposed_whatever_the_status(pc, db_session):
    """목표 동의율 comes from the approved policy (never a default); a provisional result keeps
    target_ratio / additional_needed null (no 달성/미달 verdict) but shows the target itself."""
    snap(db_session, 10, 10, 10, 10, provisional=True, policy=APPROVED_3_4)
    d = get(pc)
    assert d["building"]["status"] == "PROVISIONAL"
    assert d["building"]["target"] == {"num": 3, "den": 4, "op": "GTE"}
    assert d["building"]["target_ratio"] is None and d["building"]["additional_needed"] is None


def test_no_target_without_an_approved_policy(pc, db_session):
    from app.api.public import reset_public_cache

    for policy in ({"approved": False, "target_ratio": {"num": 3, "den": 4}, "target_op": "GTE"},
                   {"approved": True, "target_ratio": None, "target_op": "GTE"},
                   {"target_ratio": None}):
        reset_public_cache()
        db_session.execute(delete(CalculationSnapshot))
        snap(db_session, 10, 10, 10, 10, policy=policy)
        assert get(pc)["building"]["target"] is None
    reset_public_cache()
    db_session.execute(delete(CalculationSnapshot))
    assert get(pc)["building"]["target"] is None  # no snapshot at all


def test_official_target_keeps_the_float_and_the_op(pc, db_session):
    snap(db_session, 10, 10, 10, 10, provisional=False, additional_needed=5, official_rate=0.2,
         official_agree=8, policy={**APPROVED_3_4, "target_op": "GT"})
    d = get(pc)
    assert d["building"]["target"] == {"num": 3, "den": 4, "op": "GT"} and d["building"]["target_ratio"] == 0.75


@pytest.fixture
def band_on(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "public_rate_band_enabled", True)


def test_band_is_off_by_default(pc, db_session):
    snap(db_session, agree=45, disagree=3, pending=7, unknown=0)
    d = get(pc)
    assert d["building"]["intent_rate"] is None and d["building"]["intent_rate_band"] is None


def test_band_for_the_users_case(pc, db_session, band_on):
    # 동의 45, 비동의 3 (small), 보류 7 (the complement, also published as "5 미만"), 미확인 0
    snap(db_session, agree=45, disagree=3, pending=7, unknown=0, intent_rate=45 / 55)
    d = get(pc)
    assert d["building"]["counts"]["agree"] == 45 and d["building"]["intent_rate"] is None
    # hidden upper bound = 4 (small) + 45 (complement <= smallest visible positive): 45/94 -> 47.8 -> 45
    assert d["building"]["intent_rate_band"] == 45
    assert d["building"]["intent_rate_band"] <= 100 * 45 / 55


def test_band_null_when_not_withheld_agree_hidden_or_unavailable(pc, db_session, band_on):
    from app.api.public import reset_public_cache

    snap(db_session, 10, 10, 10, 10, intent_rate=0.25)  # nothing hidden: the real rate, no band
    d = get(pc)
    assert d["building"]["intent_rate"] == 0.25 and d["building"]["intent_rate_band"] is None
    reset_public_cache()
    db_session.execute(delete(CalculationSnapshot))
    snap(db_session, agree=4, disagree=10, pending=10, unknown=16)  # agree hidden
    assert get(pc)["building"]["intent_rate_band"] is None
    reset_public_cache()
    db_session.execute(delete(CalculationSnapshot))
    snap(db_session, agree=3, denominator=0, intent_rate=None)  # UNAVAILABLE
    assert get(pc)["building"]["intent_rate_band"] is None


def _true_pct(cells):
    return 100 * cells["agree"] / sum(cells.values())


def _enumerate(limit_agree=20, limit=8):
    from itertools import product

    for a, dis, pen, unk in product(range(limit_agree + 1), range(limit + 1),
                                    range(limit + 1), range(limit + 1)):
        yield {"agree": a, "disagree": dis, "pending": pen, "unknown": unk}


def _published(cells, m=5):
    from app.api.public import _suppressed, hidden_cells

    hidden = hidden_cells(cells, m)
    return {k: (_suppressed(m) if k in hidden else v) for k, v in cells.items()}


def _key(counts):
    import json

    return json.dumps(counts, sort_keys=True)


def test_band_never_reveals_a_hidden_cell_and_is_never_above_the_true_rate():
    """Exhaustive over small cells: (1) the band is a function of the published counts alone --
    every cell vector with the same published counts gets the same band, so the band narrows
    nothing a reader could not already infer (in particular no hidden cell's exact value); (2) it
    is never above the true rate; (3) it is never stronger than what the "5 미만" labels alone
    would allow (each hidden cell <= 4); (4) it is a multiple of 5 between 5 and 95."""
    from app.api.public import intent_rate_band

    by_view: dict[str, set] = {}
    shown = 0
    for cells in _enumerate():
        counts = _published(cells)
        band = intent_rate_band(counts, 5)
        by_view.setdefault(_key(counts), set()).add(band)
        if band is None:
            continue
        shown += 1
        assert band % 5 == 0 and 5 <= band <= 95
        assert band <= _true_pct(cells), cells
        hidden_n = sum(isinstance(v, dict) for v in counts.values())
        visible = sum(v for v in counts.values() if isinstance(v, int))
        label_bound = (100 * counts["agree"]) // (visible + 4 * hidden_n)
        assert band <= label_bound - label_bound % 5
    assert shown > 0
    assert all(len(bands) == 1 for bands in by_view.values())


def test_band_view_of_the_users_case_leaves_every_hidden_cell_ambiguous():
    """For the published view 동의 45 / 비동의·보류 5 미만 / 미확인 0 (+ its band), every hidden
    cell still has several possible true values."""
    from app.api.public import intent_rate_band

    target = None
    values: dict[str, set] = {"disagree": set(), "pending": set()}
    for d in range(0, 50):
        for p in range(0, 50):
            cells = {"agree": 45, "disagree": d, "pending": p, "unknown": 0}
            counts = _published(cells)
            view = (_key(counts), intent_rate_band(counts, 5))
            if counts["agree"] != 45 or not isinstance(counts["disagree"], dict) \
                    or not isinstance(counts["pending"], dict):
                continue
            target = target or view
            assert view == target  # one public view for all of them
            values["disagree"].add(d)
            values["pending"].add(p)
    assert target is not None and target[1] == 45
    assert len(values["disagree"]) > 1 and len(values["pending"]) > 1


# ---- operator decision (option C): PUBLIC_MIN_CELL=1 shows exactly what the admin sees ----------
def test_min_cell_one_shows_exact_small_counts_and_reports_the_threshold(pc, db_session, monkeypatch):
    from app.config import get_settings

    snap(db_session, agree=45, disagree=2, pending=3, unknown=0, intent_rate=0.9)
    get_settings.cache_clear()
    monkeypatch.setenv("PUBLIC_MIN_CELL", "1")
    try:
        d = get(pc)
    finally:
        get_settings.cache_clear()
    assert d["min_cell"] == 1
    assert (d["building"]["counts"]["agree"], d["building"]["counts"]["disagree"], d["building"]["counts"]["pending"]) == (45, 2, 3)
    assert d["building"]["intent_rate"] == 0.9 and "suppressed" not in str(d["building"]["counts"])


def test_default_threshold_is_reported(pc, db_session):
    assert get(pc)["min_cell"] == 5


# ---- (Item S, full basis) the trend is plotted on the headline's basis ---------------------------
def _with_unassigned(db, s, unassigned):
    """Turn a test snapshot into one written after item S: the building rate carries the owner-unknown
    assets and the lower bound rate_all = agree / (units + unassigned)."""
    b = dict(s.result["building_rate"])
    den_all = int(b["denominator"]) + unassigned
    b["unassigned_assets"] = unassigned
    b["denominator_all"] = den_all
    b["rate_all"] = {"num": int(b["intent_agree"]), "den": den_all} if den_all else None
    b["rate_all_float"] = int(b["intent_agree"]) / den_all if den_all else None
    s.result = {**s.result, "building_rate": b}
    db.flush()
    return s


def test_trend_uses_rate_all_and_marks_old_snapshots(pc, db_session):
    from datetime import timedelta

    now = datetime.now(UTC)
    # day -3: a snapshot from before item S (no unassigned count) -> owner-known, marked OWNER_KNOWN
    snap(db_session, agree=20, disagree=10, pending=10, unknown=10, intent_rate=0.4, when=now - timedelta(days=3))
    # day -2: after item S with 50 unassigned -> rate_all 20/100, never the owner-known 0.4
    _with_unassigned(db_session, snap(db_session, agree=20, disagree=10, pending=10, unknown=10, intent_rate=0.4,
                                      when=now - timedelta(days=2)), 50)
    # today: nothing unassigned -> rate_all == the owner-known rate, still the ALL basis
    _with_unassigned(db_session, snap(db_session, agree=25, disagree=10, pending=10, unknown=5, intent_rate=0.5), 0)
    t = get(pc)["building"]["trend"]
    assert [(p["rate"], p["basis"]) for p in t] == [(0.4, "OWNER_KNOWN"), (0.2, "ALL"), (0.5, "ALL")]


def test_trend_day_with_withheld_rate_all_is_dropped_not_replaced(pc, db_session):
    """A day whose lower bound is withheld (3 unassigned = a small cell) is left out; the owner-known
    figure of that day is NOT plotted in its place (one line, one basis)."""
    from datetime import timedelta

    now = datetime.now(UTC)
    _with_unassigned(db_session, snap(db_session, agree=20, disagree=10, pending=10, unknown=10, intent_rate=0.4,
                                      when=now - timedelta(days=2)), 3)
    _with_unassigned(db_session, snap(db_session, agree=20, disagree=10, pending=10, unknown=10, intent_rate=0.4), 30)
    t = get(pc)["building"]["trend"]
    assert [(p["rate"], p["basis"]) for p in t] == [(0.25, "ALL")]


def test_trend_min_cell_one_hides_nothing(pc, db_session, monkeypatch):
    from datetime import timedelta

    from app.config import get_settings

    now = datetime.now(UTC)
    _with_unassigned(db_session, snap(db_session, agree=2, disagree=1, pending=1, unknown=1, intent_rate=0.4,
                                      when=now - timedelta(days=1)), 3)
    _with_unassigned(db_session, snap(db_session, agree=3, disagree=1, pending=0, unknown=1, intent_rate=0.6), 1)
    get_settings.cache_clear()
    monkeypatch.setenv("PUBLIC_MIN_CELL", "1")
    try:
        t = get(pc)["building"]["trend"]
    finally:
        get_settings.cache_clear()
    assert [(p["rate"], p["basis"]) for p in t] == [(0.25, "ALL"), (0.5, "ALL")]


def test_trend_zero_denominator_day_is_never_zero_percent(pc, db_session):
    """An empty population (no unit, no unassigned asset) has no rate_all: no point at all."""
    _with_unassigned(db_session, snap(db_session, intent_rate=None), 0)
    assert get(pc)["building"]["trend"] == []
