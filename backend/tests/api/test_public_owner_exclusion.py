"""(0014) Policy option ``exclude_public_owners`` — a USER DECISION against the default reading of
시행령 제33조 제1항 제5호 (재산관리청 each counted as one 토지등소유자). Default False = statute.

Fixture (no official list: every stored asset is in scope):
  빌라 V (lot pv)   : 호 101 — H (PRIVATE, verified, 동의)
  단독 S (lot ps)   : BUILDING — 서울특별시 (PUBLIC, agency SEOUL, UNVERIFIED)
  L1 대 (no bldg)   : 서울특별시 (PUBLIC SEOUL, UNVERIFIED)
  L2 대 (no bldg)   : A (PRIVATE, verified, 동의)
  L3 대 (no bldg)   : P (PRIVATE, verified) + 종로구 (PUBLIC, agency GU, verified) — a PUBLIC co-owner
"""
import pytest
from sqlalchemy import select

from app.engine.types import Intent, OwnerKind
from app.models import AssetType, AuditLog, HousingType, VoterUnitRow
from tests import factories as f

H = "X-CSRF-Token"
POL = "/api/admin/policies"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="SUPER_ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-po@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def world(db_session):
    db = db_session
    h, a, p = f.owner(db, "호주"), f.owner(db, "토지갑"), f.owner(db, "공유을")
    seoul = f.owner(db, "서울특별시", kind=OwnerKind.PUBLIC, agency="SEOUL")
    gu = f.owner(db, "종로구", kind=OwnerKind.PUBLIC, agency="GU")
    pv = f.parcel(db, "1111018200100200000", jimok="대")
    f.own(db, h, AssetType.UNIT, f.unit(db, f.building(db, "R-V", pv), "101"))
    ps = f.parcel(db, "1111018200100210000", jimok="대")
    s = f.building(db, "R-S", ps, housing_type=HousingType.DETACHED)
    f.own(db, seoul, AssetType.BUILDING, s, verified=False)
    l1 = f.parcel(db, "1111018200100220000", jimok="대")
    f.own(db, seoul, AssetType.LAND, l1, verified=False)
    f.parcel(db, "1111018200100230000", a, jimok="대")
    l3 = f.parcel(db, "1111018200100240000", p, jimok="대")
    f.own(db, gu, AssetType.LAND, l3)
    f.rebuild_and_recalc(db)
    f.set_intent(db, h, Intent.AGREE, verified=True)
    f.set_intent(db, a, Intent.AGREE, verified=True)
    db.flush()
    return {"h": h, "a": a, "p": p, "seoul": seoul, "gu": gu}


def _result(db, exclude: bool | None):
    if exclude is not None:
        f.approve_policy_land(db, version=1 if not exclude else 2)
        if exclude:
            from app.models import ConsentPolicy

            db.scalars(select(ConsentPolicy).where(ConsentPolicy.version == 2)).one().exclude_public_owners = True
            db.flush()
    return f.rebuild_and_recalc(db).result


def _units(db, pop):
    return {u.voter_id: (tuple(u.owner_ids), tuple(u.reasons)) for u in f.units_of(db, pop)}


def test_flag_off_counts_each_agency_as_today(db_session, world):
    r = _result(db_session, exclude=False)
    b, land = r["building_rate"], r["land_rate"]
    assert b["denominator"] == 2  # H + the SEOUL 단독
    assert land["denominator"] == 4  # SEOUL (L1), A (L2), P (L3), GU (L3)
    assert "UNVERIFIED_ASSETS" in b["reasons"]  # SEOUL's unverified rows count
    # byte-identical to before 0014: no new key anywhere in the stored result
    assert "exclude_public_owners" not in r["policy"]
    assert "excluded_public_units" not in b and "excluded_public_units" not in land


def test_flag_on_excludes_public_owners_from_both_rates(db_session, world):
    db = db_session
    _result(db, exclude=False)
    private_land_before = {k: v for k, v in _units(db, "LAND").items()
                           if str(world["seoul"].id) not in v[0] and str(world["gu"].id) not in v[0]}
    r = _result(db, exclude=True)
    b, land = r["building_rate"], r["land_rate"]
    assert (b["denominator"], b["counts_by_result"]["AGREE"], b["excluded_public_units"]) == (1, 1, 1)
    assert (land["denominator"], land["counts_by_result"]["AGREE"], land["excluded_public_units"]) == (2, 1, 2)
    assert r["policy"]["exclude_public_owners"] is True
    owners = {o for v in _units(db, "LAND").values() for o in v[0]} | {
        o for v in _units(db, "BUILDING").values() for o in v[0]}
    assert str(world["seoul"].id) not in owners and str(world["gu"].id) not in owners
    # the PRIVATE co-owner of L3 keeps the same unit, voter id and reasons (incl. the shared-asset flag)
    assert _units(db, "LAND") == private_land_before
    assert any("PUBLIC_PRIVATE_SHARED_ASSET" in v[1] for v in private_land_before.values())
    # the excluded owner's unverified rows no longer keep anything provisional by themselves
    assert r["unverified_breakdown"]["unverified_ownerships"] == 0
    assert "UNVERIFIED_ASSETS" not in b["reasons"] and "UNVERIFIED_ASSETS" not in land["reasons"]
    # their assets have an owner: never counted as unassigned
    assert (b["unassigned_assets"], land["unassigned_assets"]) == (0, 0)


def test_turning_the_flag_off_again_restores_the_statute_result(db_session, world):
    db = db_session
    off = _result(db, exclude=False)
    _result(db, exclude=True)
    f.approve_policy_land(db, version=3)
    again = f.rebuild_and_recalc(db).result
    for k in ("building_rate", "land_rate"):
        assert again[k]["denominator"] == off[k]["denominator"]
        assert again[k]["counts_by_result"] == off[k]["counts_by_result"]
        assert "excluded_public_units" not in again[k]


def test_policy_api_round_trip_rbac_and_public_note(sclient, login_as, db_session, world):
    db_session.commit()
    body = {"target_ratio": "3/4", "target_op": "GTE", "joint_rep_threshold": "3/4",
            "area_requirement_applies": False, "law_refs": ["시행령 제33조"]}
    csrf = login_as("ADMIN")
    r = sclient.put(POL, json={**body, "exclude_public_owners": True}, headers={H: csrf})
    assert r.status_code == 201 and r.json()["exclude_public_owners"] is True and r.json()["approved"] is False
    assert sclient.put(POL, json={**body, "exclude_public_owners": True, "approved": True},
                       headers={H: csrf}).status_code == 403  # only SUPER_ADMIN approves
    assert sclient.post(f"{POL}/1/approve", headers={H: csrf}).status_code == 403
    csrf = login_as("DATA_ENTRY")
    assert sclient.put(POL, json=body, headers={H: csrf}).status_code == 403
    csrf = login_as("SUPER_ADMIN")
    assert sclient.post(f"{POL}/1/approve", headers={H: csrf}).status_code == 200
    active = sclient.get(POL).json()["active"]
    assert active["exclude_public_owners"] is True
    from app.api.public import reset_public_cache

    reset_public_cache()
    assert sclient.get("/api/public/summary").json()["public_agency_excluded"] is True
    snap = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert snap["building_rate"]["excluded_public_units"] == 1 and snap["land_rate"]["excluded_public_units"] == 2
    assert sclient.put(POL, json={**body, "exclude_public_owners": "maybe"}, headers={H: csrf}).status_code == 422


def test_correcting_an_owner_kind_is_audited_and_recalculates(sclient, login_as, db_session, world):
    """The real case: 서울특별시 typed as PRIVATE. ADMIN changes it to PUBLIC with its 재산관리청; with the
    flag on it leaves both rates on the next calculation."""
    db = db_session
    t = f.owner(db, "서울특별시(개인으로 입력됨)")
    lot = f.parcel(db, "1111018200100250000", t, jimok="대")
    assert lot is not None
    _result(db, exclude=True)
    db.commit()
    before = {o for u in f.units_of(db, "LAND") for o in u.owner_ids}
    assert str(t.id) in before  # PRIVATE: counted
    csrf = login_as("ADMIN")
    r = sclient.put(f"/api/admin/people/owners/{t.id}", json={"kind": "PUBLIC"}, headers={H: csrf})
    assert r.status_code == 422  # a 재산관리청 is required for PUBLIC
    r = sclient.put(f"/api/admin/people/owners/{t.id}", json={"kind": "PUBLIC", "agency_id": "SEOUL"},
                    headers={H: csrf})
    assert r.status_code == 200, r.text
    db.expire_all()
    a = db.scalars(select(AuditLog).where(AuditLog.action == "owner.update",
                                          AuditLog.target == f"owner:{t.id}")).one()
    assert "kind" in a.detail["fields"] and "agency_id" in a.detail["fields"]
    after = {o for u in db.scalars(select(VoterUnitRow).where(
        VoterUnitRow.active.is_(True), VoterUnitRow.population == "LAND")) for o in u.owner_ids}
    assert str(t.id) not in after  # recalculated: excluded with the flag on
    csrf = login_as("READ_ONLY")
    assert sclient.put(f"/api/admin/people/owners/{t.id}", json={"kind": "PRIVATE"},
                       headers={H: csrf}).status_code == 403


# ---- 재산관리청 is a NAME the user types (grouping key), not an official code ------------------------
OWNERS = "/api/admin/people/owners"


def test_korean_agency_names_are_accepted_normalised_and_suggested(sclient, login_as, db_session):
    csrf = login_as("ADMIN")
    r = sclient.post(OWNERS, json={"kind": "PUBLIC", "display_name": "서울특별시", "agency_id": "  서울특별시  "},
                     headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["agency_id"] == "서울특별시"  # trimmed
    r = sclient.post(OWNERS, json={"kind": "PUBLIC", "display_name": "서울시 도로", "agency_id": "서울 \t 특별시   도로과"},
                     headers={H: csrf})
    assert r.status_code == 201 and r.json()["agency_id"] == "서울 특별시 도로과"  # inner whitespace collapsed
    # older English/ID values stay valid
    r = sclient.post(OWNERS, json={"kind": "PUBLIC", "display_name": "기관", "agency_id": "SEOUL-01"}, headers={H: csrf})
    assert r.status_code == 201 and r.json()["agency_id"] == "SEOUL-01"
    # control characters and over-long names are refused; blank is "missing" for PUBLIC
    for bad in ("서울\x00특별시", "서울\x1b특별시", "가" * 65, "   "):
        assert sclient.post(OWNERS, json={"kind": "PUBLIC", "display_name": "x", "agency_id": bad},
                            headers={H: csrf}).status_code == 422, bad
    # an edit: PRIVATE -> PUBLIC with a Korean name, normalised the same way
    o = sclient.post(OWNERS, json={"kind": "PRIVATE", "display_name": "종로구청"}, headers={H: csrf}).json()
    r = sclient.put(f"{OWNERS}/{o['id']}", json={"kind": "PUBLIC", "agency_id": " 종로구 "}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["agency_id"] == "종로구"
    # suggestions: the names in use, distinct and sorted, for every admin role
    login_as("READ_ONLY")
    got = sclient.get("/api/admin/people/agencies").json()["items"]
    assert set(got) == {"서울특별시", "서울 특별시 도로과", "SEOUL-01", "종로구"} and len(got) == 4


def test_the_same_agency_name_is_one_unit_different_names_are_separate(db_session):
    from app.schemas.admin import OwnerCreate

    db = db_session
    ms = [OwnerCreate.model_validate({"kind": "PUBLIC", "display_name": n, "agency_id": a})
          for n, a in (("서울시 1", "서울특별시 "), ("서울시 2", " 서울특별시"), ("종로구", "종로구"))]
    for i, m in enumerate(ms):
        o = f.owner(db, m.display_name, kind=OwnerKind.PUBLIC, agency=m.agency_id)
        f.parcel(db, f"11110182001003{i:05d}", o, jimok="대")
    land = f.rebuild_and_recalc(db).result["land_rate"]
    assert land["denominator"] == 2  # 서울특별시 (two records, one name) + 종로구
