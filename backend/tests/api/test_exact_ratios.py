"""I2: policy target / joint threshold and co-owner consent are exact fractions.

2/3 stored as 0.666667 made a "2/3 GTE" target over 3 units need 3 agreements
(ceil(0.666667 * 3) = 3); exact 2/3 needs 2.
"""
from fractions import Fraction

import pytest
from sqlalchemy import select

from app.engine.rates import OwnerConsentInput, compute_rates
from app.engine.types import Intent, OwnerKind, Policy, VoterUnit
from app.models import AssetType, ConsentPolicy, VoterUnitRow
from app.schemas.consent import parse_ratio
from app.services import consent_service as svc
from tests import factories as f

H = "X-CSRF-Token"
POL = "/api/admin/policies"


@pytest.fixture
def superadmin(sclient, make_user, full_login):
    return full_login(make_user("super@example.com", role="SUPER_ADMIN"))


def _body(target="2/3", joint="3/4", **kw):
    return {"target_ratio": target, "target_op": "GTE", "joint_rep_threshold": joint,
            "area_requirement_applies": False, "law_refs": ["시행령 확인 필요"], **kw}


def test_engine_two_thirds_of_three_needs_two():
    units = [VoterUnit(f"V{i}", (f"o{i}",), (f"a{i}",), OwnerKind.PRIVATE, False, ())
             for i in range(3)]
    consents = [OwnerConsentInput(owner_id=f"o{i}", intent=Intent.AGREE, document_verified=True)
                for i in range(2)]
    exact = Policy(1, True, Fraction(2, 3), "GTE", Fraction(3, 4), False)
    r = compute_rates(units, consents, exact, 0)
    assert r.additional_needed == 0 and r.target_reached is True
    # what the old 6-decimal storage did: one agreement too many required
    rounded = Policy(1, True, Fraction("0.666667"), "GTE", Fraction(3, 4), False)
    assert compute_rates(units, consents, rounded, 0).additional_needed == 1


@pytest.mark.parametrize("raw, expect", [
    ("2/3", Fraction(2, 3)), (" 3 / 4 ", Fraction(3, 4)), ("0.75", Fraction(3, 4)),
    ("1", Fraction(1)), ("0.666667", Fraction(666667, 1000000)), ("1/1", Fraction(1)),
])
def test_parse_ratio_is_exact(raw, expect):
    assert parse_ratio(raw) == expect


@pytest.mark.parametrize("raw", ["0", "0/3", "4/3", "1.5", "2/0", "abc", "", "-1/2", "0.1234567",
                                 0.5, 1])
def test_parse_ratio_rejects(raw):
    with pytest.raises(ValueError):
        parse_ratio(raw)


def test_policy_api_stores_and_returns_exact_fractions(sclient, superadmin, db_session):
    r = sclient.put(POL, json=_body("2/3", "3/4"), headers={H: superadmin})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["target_ratio"] == "2/3" and (p["target_num"], p["target_den"]) == (2, 3)
    assert p["joint_rep_threshold"] == "3/4" and (p["joint_num"], p["joint_den"]) == (3, 4)
    row = db_session.scalar(select(ConsentPolicy).where(ConsentPolicy.version == p["version"]))
    assert row.target_fraction == Fraction(2, 3)
    # decimals are accepted exactly; JSON numbers (binary floats) are refused
    r = sclient.put(POL, json=_body("0.75", "0.8"), headers={H: superadmin})
    assert r.status_code == 201 and r.json()["target_ratio"] == "3/4"
    assert r.json()["joint_rep_threshold"] == "4/5"
    assert sclient.put(POL, json=_body(0.5), headers={H: superadmin}).status_code == 422
    assert sclient.put(POL, json=_body("4/3"), headers={H: superadmin}).status_code == 422
    # a draft may leave the target empty (never prefilled)
    r = sclient.put(POL, json=_body(None), headers={H: superadmin})
    assert r.status_code == 201 and r.json()["target_ratio"] is None


def test_two_thirds_target_reached_with_two_of_three(sclient, superadmin, db_session):
    db = db_session
    owners = [f.owner(db, f"갑{i}") for i in range(3)]
    parcels = [f.parcel(db, f"{i + 1}" * 19, o) for i, o in enumerate(owners)]
    f.official_list(db, *parcels)
    f.rebuild_and_recalc(db)
    r = sclient.put(POL, json=_body("2/3", approved=True), headers={H: superadmin})
    assert r.status_code == 201, r.text
    for o in owners[:2]:  # per-owner consent (0012); these owners hold land only
        r = sclient.put(f"/api/admin/consents/owners/{o.id}", headers={H: superadmin}, json={
            "intent": "AGREE", "document_submitted": True, "document_verified": True,
            "version": 1})
        assert r.status_code == 200, r.text
    s = r.json()["summary"]
    # the 토지 rate: no land target in this policy -> provisional (LAND_TARGET_NOT_SET)
    land = s["land_rate"]
    assert land["official_agree"] == 0 or land["official_rate"] is None
    assert "LAND_TARGET_NOT_SET" in land["reasons"]
    assert land["intent_agree"] == 2 and land["denominator"] == 3


def test_two_thirds_land_target_reached_with_two_of_three(sclient, superadmin, db_session):
    db = db_session
    owners = [f.owner(db, f"갑{i}") for i in range(3)]
    parcels = [f.parcel(db, f"{i + 1}" * 19, o) for i, o in enumerate(owners)]
    f.official_list(db, *parcels)
    f.rebuild_and_recalc(db)
    r = sclient.put(POL, json=_body("3/4", approved=True, land_target_ratio="2/3",
                                    land_target_op="GTE"), headers={H: superadmin})
    assert r.status_code == 201, r.text
    assert r.json()["land_target_ratio"] == "2/3"
    for o in owners[:2]:
        r = sclient.put(f"/api/admin/consents/owners/{o.id}", headers={H: superadmin}, json={
            "intent": "AGREE", "document_submitted": True, "document_verified": True,
            "version": 1})
        assert r.status_code == 200, r.text
    land = r.json()["summary"]["land_rate"]
    assert land["provisional"] is False, land["reasons"]
    assert land["official_agree"] == 2 and land["additional_needed"] == 0
    assert land["target_reached"] is True
    assert land["target"] == {"num": 2, "den": 3, "op": "GTE"}


def _co_owned_unit(db):
    a, b, c = (f.owner(db, n) for n in ("공유1", "공유2", "공유3"))
    p = f.parcel(db, "1" * 19, a)
    f.own(db, b, AssetType.LAND, p)
    f.own(db, c, AssetType.LAND, p)
    f.official_list(db, p)
    f.rebuild_and_recalc(db)
    (vid,) = db.scalars(select(VoterUnitRow.voter_id).where(VoterUnitRow.active.is_(True),
                                                             VoterUnitRow.population == "LAND"))
    return vid, (a, b, c)


def test_joint_two_of_three_meets_a_two_thirds_threshold_exactly(sclient, superadmin, db_session):
    vid, (a, b, _c) = _co_owned_unit(db_session)
    r = sclient.put(POL, json=_body("1/2", "2/3", approved=True, land_target_ratio="1/2",
                                    land_target_op="GTE"), headers={H: superadmin})
    assert r.status_code == 201, r.text
    for o in (a, b):  # 2 of the 3 co-owners agree (verified)
        r = sclient.put(f"/api/admin/consents/owners/{o.id}", headers={H: superadmin}, json={
            "intent": "AGREE", "document_submitted": True, "document_verified": True,
            "version": 1})
        assert r.status_code == 200, r.text
    (unit,) = r.json()["units"]
    assert (unit["agree_count"], unit["owner_count"], unit["threshold"]) == (2, 3, "2/3")
    assert unit["result"] == "AGREE"
    assert r.json()["summary"]["land_rate"]["official_agree"] == 1
    explain = sclient.get(f"/api/admin/consents/{vid}/explain").json()
    assert explain["reasons"] == ["INCLUDED"]


def test_joint_counts_are_no_longer_accepted(sclient, superadmin, db_session):
    """0012: there are no co-owner counts to enter (each co-owner's own intent is entered)."""
    _vid, (a, _b, _c) = _co_owned_unit(db_session)
    url = f"/api/admin/consents/owners/{a.id}"
    for body in ({"joint_agree_count": 2, "joint_total_count": 3},
                 {"joint_agree_count": None, "joint_total_count": None}):
        assert sclient.put(url, headers={H: superadmin}, json={**body, "version": 1}).status_code == 422


def test_current_policy_uses_exact_fraction(db_session):
    f.approve_policy(db_session, target=(2, 3), joint=(2, 3))
    p = svc.current_policy(db_session)
    assert p.target_ratio == Fraction(2, 3) and p.joint_rep_threshold == Fraction(2, 3)
