"""B6: provisional rule v0 — buildings and units without ownership keep the rate 잠정.

Rule (needs 행정기관 확인): a building WITH units is judged by its units (each
unit needs a UNIT ownership); a building WITHOUT units needs a BUILDING
ownership. A building is never counted twice.
"""
from decimal import Decimal

import pytest

from app.engine.types import OwnerKind
from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    ConsentPolicy,
    HousingType,
    Owner,
    Ownership,
    Parcel,
)
from app.services import consent_service as svc

H = "X-CSRF-Token"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


@pytest.fixture(autouse=True)
def _reset_public():
    from app.api.public import reset_public_cache
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    yield
    reset_public_cache()
    public_limiter.clear()


def _owner(db, name="갑"):
    o = Owner(kind=OwnerKind.PRIVATE, display_name=name)
    db.add(o)
    db.flush()
    return o


def _own(db, owner, t, asset, verified=True):
    db.add(Ownership(owner_id=owner.id, asset_type=t, asset_id=asset.id,
                     share_num=1, share_den=1, verified=verified))
    db.flush()


def _parcel(db, pnu, owner):
    p = Parcel(pnu=pnu)
    db.add(p)
    db.flush()
    _own(db, owner, AssetType.LAND, p)
    return p


def _building(db, reg, parcel=None):
    b = Building(register_id=reg, housing_type=HousingType.MULTI_UNIT)
    db.add(b)
    db.flush()
    if parcel is not None:
        db.add(BuildingParcel(building_id=b.id, parcel_id=parcel.id))
        db.flush()
    return b


def _unit(db, b, ho):
    u = BuildingUnit(building_id=b.id, ho=ho)
    db.add(u)
    db.flush()
    return u


def _approve(db, target="0.5"):
    from fractions import Fraction

    t = Fraction(Decimal(target))
    db.add(ConsentPolicy(
        version=1, approved=True, target_num=t.numerator, target_den=t.denominator,
        target_op="GTE", joint_num=3, joint_den=4, area_requirement_applies=False,
        law_refs=["test"], land_target_num=t.numerator, land_target_den=t.denominator,
        land_target_op="GTE",
    ))
    db.flush()


# ---- service ----------------------------------------------------------------
def test_building_without_units_and_without_ownership_counts(db_session):
    a = _owner(db_session)
    p = _parcel(db_session, "1" * 19, a)
    _building(db_session, "R-1", p)
    bd = svc.unverified_breakdown(db_session)
    assert bd == {
        "unverified_ownerships": 0, "parcels_without_ownership": 0,
        "buildings_without_ownership": 1, "units_without_ownership": 0,
    }
    assert svc.unverified_asset_count(db_session) == 1


def test_building_without_units_with_building_ownership_is_fine(db_session):
    a = _owner(db_session)
    b = _building(db_session, "R-1")
    _own(db_session, a, AssetType.BUILDING, b)
    assert svc.unverified_asset_count(db_session) == 0


def test_building_with_units_is_judged_by_units_without_double_count(db_session):
    a = _owner(db_session)
    b = _building(db_session, "R-1")  # no BUILDING ownership on purpose
    u1 = _unit(db_session, b, "101")
    _unit(db_session, b, "102")
    _unit(db_session, b, "103")
    _own(db_session, a, AssetType.UNIT, u1)
    bd = svc.unverified_breakdown(db_session)
    assert bd["buildings_without_ownership"] == 0  # judged by its units
    assert bd["units_without_ownership"] == 2
    assert svc.unverified_asset_count(db_session) == 2


def test_unverified_unit_ownership_counts_once(db_session):
    a = _owner(db_session)
    b = _building(db_session, "R-1")
    u = _unit(db_session, b, "101")
    _own(db_session, a, AssetType.UNIT, u, verified=False)
    bd = svc.unverified_breakdown(db_session)
    assert bd["unverified_ownerships"] == 1 and bd["units_without_ownership"] == 0
    assert svc.unverified_asset_count(db_session) == 1


def test_snapshot_records_the_breakdown(db_session):
    a = _owner(db_session)
    p = _parcel(db_session, "1" * 19, a)
    _building(db_session, "R-1", p)
    b2 = _building(db_session, "R-2")
    _unit(db_session, b2, "101")
    svc.rebuild_voter_units(db_session)
    snap = svc.recalculate(db_session)
    r = snap.result
    assert r["data_source"]["unverified_asset_count"] == 2
    assert r["unverified_breakdown"] == {
        "unverified_ownerships": 0, "parcels_without_ownership": 0,
        "buildings_without_ownership": 1, "units_without_ownership": 1,
    }
    assert "UNVERIFIED_ASSETS" in r["reasons"] and r["provisional"] is True
    s = svc.summary_of(snap)
    assert s["unverified_breakdown"]["units_without_ownership"] == 1


# ---- API / public summary ------------------------------------------------------
def _agree_all(sclient, csrf, db):
    from app.models import OwnerConsent
    from sqlalchemy import select

    last = None
    for oid in db.scalars(select(OwnerConsent.owner_id)):  # (0012) per owner
        last = sclient.put(f"/api/admin/consents/owners/{oid}", headers={H: csrf}, json={
            "intent": "AGREE", "document_submitted": True, "document_verified": True,
            "version": 1})
        assert last.status_code == 200, last.text
    return last.json()["summary"]


def test_building_gap_keeps_public_summary_provisional(sclient, login_as, db_session):
    a = _owner(db_session)
    p = _parcel(db_session, "1" * 19, a)
    b = _building(db_session, "R-1", p)
    # (0013) the 토지 동의율 counts building-less parcels only: A also owns the empty lot q
    q = _parcel(db_session, "2" * 19, a)
    from tests.factories import official_list

    official_list(db_session, p, q)  # C1: OFFICIAL needs the official parcel list
    _approve(db_session)
    svc.rebuild_voter_units(db_session)
    svc.recalculate(db_session)
    csrf = login_as("SUPER_ADMIN")
    s = _agree_all(sclient, csrf, db_session)
    assert s["provisional"] is True and "UNVERIFIED_ASSETS" in s["reasons"]
    for k in ("building_rate", "land_rate"):
        assert s[k]["target_reached"] is None and s[k]["additional_needed"] is None
    assert s["unverified_breakdown"]["buildings_without_ownership"] == 1
    pub = sclient.get("/api/public/summary").json()["land"]
    assert pub["status"] == "PROVISIONAL"
    assert pub["target_ratio"] is None and pub["additional_needed"] is None

    # recording the building's ownership resolves the gap -> official
    r = sclient.post("/api/admin/people/ownerships", headers={H: csrf}, json={
        "owner_id": str(a.id), "asset_type": "BUILDING", "asset_id": str(b.id),
        "verified": True})
    assert r.status_code == 201, r.text
    from app.api.public import reset_public_cache

    reset_public_cache()
    snap = svc.latest_snapshot(db_session)
    assert snap.result["unverified_breakdown"]["buildings_without_ownership"] == 0
    assert snap.result["provisional"] is False
    pub = sclient.get("/api/public/summary").json()
    # the same person now counts in BOTH rates, with the one consent entered before
    assert pub["land"]["status"] == "OFFICIAL" and pub["building"]["status"] == "OFFICIAL"


def test_zero_denominator_stays_unavailable_even_with_gaps(sclient, db_session):
    _building(db_session, "R-1")
    _approve(db_session)
    svc.recalculate(db_session)
    pub = sclient.get("/api/public/summary").json()
    for k in ("building", "land"):
        assert pub[k]["status"] == "UNAVAILABLE"
        assert pub[k]["target_ratio"] is None
