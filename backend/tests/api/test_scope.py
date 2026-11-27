"""C1: the calculation is scoped to the official 편입 필지 list (DistrictParcel).

- no list -> everything stored is in scope, but the result is forced PROVISIONAL
  with blocker OFFICIAL_LIST_MISSING;
- with a list, ownerships on assets outside it create no voter unit (reason
  OUTSIDE_DISTRICT in the validation list ``ownerships_outside_scope``);
- a building is in scope when ANY of its parcels is listed, a unit via its building;
- public counts, validation and exports use the same scope.
"""
import csv
import io

import pytest

from app.models import AssetType
from app.services import consent_service as svc
from app.services.scope import in_scope_assets
from tests import factories as f

H = "X-CSRF-Token"


@pytest.fixture(autouse=True)
def _reset_public():
    from app.api.public import reset_public_cache
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    yield
    reset_public_cache()
    public_limiter.clear()


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


def _world(db):
    """Five owners, each owning one listed-able parcel (all verified)."""
    owners = [f.owner(db, f"소유자{i}") for i in range(5)]
    parcels = [f.parcel(db, f"{i + 1}" * 19, o) for i, o in enumerate(owners)]
    return owners, parcels


def test_no_official_list_forces_provisional_even_when_everything_is_verified(db_session):
    db = db_session
    _world(db)
    f.approve_policy_land(db)
    f.rebuild_and_recalc(db)
    f.agree_all_verified(db)
    snap = svc.recalculate(db)
    r = snap.result
    assert r["land_rate"]["denominator"] == 5 and r["land_rate"]["official_agree"] == 5
    assert r["provisional"] is True
    assert "OFFICIAL_LIST_MISSING" in r["reasons"]
    assert "OFFICIAL_LIST_MISSING" in r["blockers"]
    assert r["land_rate"]["official_rate"] is None and r["land_rate"]["target_reached"] is None


def test_with_the_list_the_same_world_becomes_official(db_session):
    db = db_session
    _owners, parcels = _world(db)
    f.official_list(db, *parcels)
    f.approve_policy_land(db)
    f.rebuild_and_recalc(db)
    f.agree_all_verified(db)
    r = svc.recalculate(db).result
    assert r["provisional"] is False, r["reasons"]
    assert r["blockers"] == []
    assert r["land_rate"]["official_rate"] == {"num": 1, "den": 1}


def test_off_list_owner_does_not_change_the_denominator(db_session):
    db = db_session
    _owners, parcels = _world(db)
    f.official_list(db, *parcels)
    f.approve_policy_land(db)
    before = f.rebuild_and_recalc(db).result["land_rate"]["denominator"]
    outsider = f.owner(db, "구역밖")
    off = f.parcel(db, "9" * 19, outsider)
    # unverified ownership outside the list must not block either
    f.own(db, outsider, AssetType.LAND, f.parcel(db, "8" * 19), verified=False)
    r = f.rebuild_and_recalc(db).result
    assert r["land_rate"]["denominator"] == before == 5
    assert r["unverified_breakdown"]["unverified_ownerships"] == 0
    assert r["unverified_breakdown"]["parcels_without_ownership"] == 0
    assert r["data_source"]["ownerships_outside_scope"] == 2
    scope = in_scope_assets(db)
    assert off.id not in scope.parcel_ids and parcels[0].id in scope.parcel_ids


def test_owner_with_inside_and_outside_ownership_keeps_one_unit(db_session):
    db = db_session
    owners, parcels = _world(db)
    f.official_list(db, *parcels)
    f.parcel(db, "9" * 19, owners[0])  # owner 0 also owns an off-list lot
    f.rebuild_and_recalc(db)
    from sqlalchemy import select

    from app.models import VoterUnitRow

    row = next(r for r in db.scalars(select(VoterUnitRow).where(VoterUnitRow.active.is_(True)))
               if str(owners[0].id) in r.owner_ids)
    assert row.asset_ids == [f"LAND:{parcels[0].id}"]


def test_building_with_one_listed_parcel_is_in_scope(db_session):
    db = db_session
    owners, parcels = _world(db)
    f.official_list(db, parcels[0])
    off = f.parcel(db, "9" * 19)  # not listed, no owner: outside scope, not a gap
    b = f.building(db, "R-1", parcels[0], off)
    u = f.unit(db, b, "101")
    unit_owner = f.owner(db, "세대주")
    f.own(db, unit_owner, AssetType.UNIT, u)
    r = f.rebuild_and_recalc(db).result
    scope = in_scope_assets(db)
    assert b.id in scope.building_ids and u.id in scope.unit_ids
    # the unit owner -> 건물; owners 1..4 own off-list lots now. (0013) owner 0's listed lot carries
    # the building, so it is no 토지 동의율 input by default -> 0 land units; with the policy switch
    # (owners of building lots included) it is the one 토지 unit
    assert r["land_rate"]["denominator"] == 0 and r["building_rate"]["denominator"] == 1
    f.approve_policy_land(db, building_lots=True)
    assert f.rebuild_and_recalc(db).result["land_rate"]["denominator"] == 1
    assert r["unverified_breakdown"]["parcels_without_ownership"] == 0


def test_building_only_on_unlisted_parcels_is_out_of_scope(db_session):
    db = db_session
    owners, parcels = _world(db)
    f.official_list(db, parcels[0])
    off = f.parcel(db, "9" * 19)
    b = f.building(db, "R-2", off)
    f.unit(db, b, "101")  # unit without ownership, but out of scope: not a gap
    r = f.rebuild_and_recalc(db).result
    assert r["unverified_breakdown"]["units_without_ownership"] == 0
    assert b.id not in in_scope_assets(db).building_ids


def test_public_counts_are_scoped_once_the_list_exists(sclient, db_session):
    db = db_session
    owners, parcels = _world(db)
    f.building(db, "R-1", parcels[0], household_count=3, dwelling_count=0)
    f.building(db, "R-2", parcels[1], household_count=4, dwelling_count=0)
    f.rebuild_and_recalc(db)
    body = sclient.get("/api/public/summary").json()
    assert body["parcels"] == 5 and body["buildings"] == 2  # no list: everything
    from app.api.public import reset_public_cache

    f.official_list(db, parcels[0])
    f.rebuild_and_recalc(db)
    reset_public_cache()
    body = sclient.get("/api/public/summary").json()
    assert body["parcels"] == 1 and body["buildings"] == 1
    assert body["households"] == 3


def test_validation_lists_use_the_same_scope(sclient, login_as, db_session):
    db = db_session
    owners, parcels = _world(db)
    f.official_list(db, *parcels)
    f.parcel(db, "9" * 19)  # off-list, no owner
    outsider = f.owner(db, "구역밖")
    f.parcel(db, "8" * 19, outsider)
    f.rebuild_and_recalc(db)
    login_as()
    items = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}
    assert items["parcels_without_ownership"]["count"] == 0
    assert items["official_list_missing"]["count"] == 0
    assert items["ownerships_outside_scope"]["count"] == 1
    assert items["ownerships_outside_scope"]["severity"] == "warning"
    rows = sclient.get("/api/admin/validation/ownerships_outside_scope").json()["items"]
    assert rows[0]["reason"] == "OUTSIDE_DISTRICT"
    assert rows[0]["owner_id"] == str(outsider.id)


def test_validation_reports_missing_official_list_as_blocker(sclient, login_as, db_session):
    _world(db_session)
    f.rebuild_and_recalc(db_session)
    login_as()
    items = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}
    assert items["official_list_missing"]["severity"] == "blocker"
    assert items["official_list_missing"]["count"] == 1
    # without a list the outside-scope check does not apply yet (never a fake 0)
    assert items["ownerships_outside_scope"]["available"] is False
    assert items["ownerships_outside_scope"]["count"] is None


def _csv(resp) -> list[dict]:
    return list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))


def test_exports_use_the_same_scope(sclient, login_as, db_session):
    db = db_session
    owners, parcels = _world(db)
    f.official_list(db, *parcels)
    f.parcel(db, "9" * 19)  # off-list orphan: not a data gap
    f.rebuild_and_recalc(db)
    login_as()
    gaps = _csv(sclient.get("/api/admin/exports/data_gaps?format=csv"))
    assert not [g for g in gaps if g["key"] == "9" * 19]
    rows = {r["pnu"]: r for r in _csv(sclient.get("/api/admin/exports/parcels?format=csv"))}
    assert rows["9" * 19]["in_scope"] == "false"
    assert rows["1" * 19]["in_scope"] == "true"
