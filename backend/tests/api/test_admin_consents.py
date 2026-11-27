from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.engine.types import Intent, OwnerKind
from app.models import (
    AssetType,
    AuditLog,
    Building,
    BuildingParcel,
    BuildingUnit,
    CalculationSnapshot,
    ConsentHistory,
    ConsentPolicy,
    OwnerConsent,
    HousingType,
    Owner,
    Ownership,
    Parcel,
    VoterUnitRow,
)
from app.security import crypto

H = "X-CSRF-Token"
C = "/api/admin/consents"
POL = "/api/admin/policies"
SECRET_CONTACT = "010-9999-8888"


# ---- fixtures / helpers -----------------------------------------------------
@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN", email=None):
        return full_login(make_user(email or f"{role.lower()}@example.com", role=role))

    return _go


def _owner(db, name, kind=OwnerKind.PRIVATE, agency=None, contact=None):
    o = Owner(
        kind=kind, agency_id=agency, display_name=name,
        contact_encrypted=crypto.encrypt(contact) if contact else None,
    )
    db.add(o)
    db.flush()
    return o


def _own(db, owner, asset_type, asset, verified=True):
    db.add(Ownership(owner_id=owner.id, asset_type=asset_type, asset_id=asset.id,
                     share_num=1, share_den=1, verified=verified))
    db.flush()


@pytest.fixture
def world(db_session):
    """p1 (LAND of A), building b1 on p1 with unit u1 (UNIT of B). All verified."""
    from app.services.consent_service import rebuild_voter_units, recalculate

    db = db_session
    p1 = Parcel(pnu="1" * 19, address="신영동 1-1")
    p2 = Parcel(pnu="2" * 19, address="신영동 2-2")
    db.add_all([p1, p2])
    db.flush()
    b1 = Building(register_id="R-1", name="신영빌라", housing_type=HousingType.MULTI_UNIT)
    db.add(b1)
    db.flush()
    db.add(BuildingParcel(building_id=b1.id, parcel_id=p1.id))
    u1 = BuildingUnit(building_id=b1.id, dong="A", ho="101")
    db.add(u1)
    db.flush()
    a = _owner(db, "김갑동", contact=SECRET_CONTACT)
    b = _owner(db, "이을순", contact=SECRET_CONTACT)
    _own(db, a, AssetType.LAND, p1)
    _own(db, a, AssetType.LAND, p2)
    _own(db, b, AssetType.UNIT, u1)
    from tests.factories import official_list

    official_list(db, p1, p2)  # C1: without the official list nothing is ever OFFICIAL
    rebuild_voter_units(db)
    recalculate(db)
    return dict(p1=p1, p2=p2, b1=b1, u1=u1, a=a, b=b)


def _vid(db, owner, population=None) -> str:
    rows = db.scalars(select(VoterUnitRow).where(VoterUnitRow.active.is_(True),
                                                 VoterUnitRow.population.is_not(None))).all()
    return next(r.voter_id for r in rows if str(owner.id) in r.owner_ids
                and (population is None or r.population == population))


def _approve_policy(db, version=1, target="0.75"):
    from fractions import Fraction

    t = Fraction(Decimal(target))
    db.add(ConsentPolicy(
        version=version, approved=True, target_num=t.numerator, target_den=t.denominator,
        target_op="GTE", joint_num=3, joint_den=4, area_requirement_applies=False,
        law_refs=["도시정비법 시행령 제33조"],
    ))
    db.flush()


def _put(sclient, csrf, owner, **body):
    """(0012) consent is entered per OWNER."""
    oid = owner if isinstance(owner, str) else owner.id
    return sclient.put(f"{C}/owners/{oid}", json=body, headers={H: csrf})


def _oc(db, owner):
    db.expire_all()
    return db.scalar(select(OwnerConsent).where(OwnerConsent.owner_id == owner.id))


def _count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def _snap(db):
    db.expire_all()
    return db.scalars(
        select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())).first()


# ---- brief tests (per-owner consent, 0012) --------------------------------------
# world: A holds the lots p1 + p2 (토지 population: one unit, 다물권자), B holds 호 u1 (건물).
def test_default_intent_is_unknown_and_not_disagree(sclient, login_as, world, db_session):
    login_as()
    r = sclient.get(C)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 2 and r.json()["counts"] == {"BUILDING": 1, "LAND": 1}
    assert {i["result"] for i in items} == {"UNKNOWN"}
    assert {m["intent"] for i in items for m in i["members"]} == {"UNKNOWN"}
    res = _snap(db_session).result
    for key in ("building_rate", "land_rate"):
        counts = res[key]["counts_by_result"]
        assert counts["UNKNOWN"] == 1 and counts["DISAGREE"] == 0
        assert res[key]["intent_agree"] == 0
    assert "counts_by_intent" not in res and "denominator" not in res  # no combined rate


def test_set_agree_updates_summary_and_history(sclient, login_as, world, db_session):
    csrf = login_as()
    a = world["a"]
    r = _put(sclient, csrf, a, intent="AGREE", version=1)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["consent"]["intent"] == "AGREE" and body["consent"]["version"] == 2
    assert [u["population"] for u in body["units"]] == ["LAND"]
    assert body["units"][0]["result"] == "AGREE"
    land, bld = body["summary"]["land_rate"], body["summary"]["building_rate"]
    assert land["counts_by_result"]["AGREE"] == 1 and land["denominator"] == 1
    assert land["intent_rate"] == {"num": 1, "den": 1} and land["intent_rate_float"] == 1.0
    assert bld["intent_agree"] == 0 and bld["counts_by_result"]["UNKNOWN"] == 1
    hist = db_session.scalars(select(ConsentHistory).where(ConsentHistory.owner_id == a.id)).all()
    assert len(hist) == 1 and hist[0].voter_id is None
    assert hist[0].before["intent"] == "UNKNOWN" and hist[0].after["intent"] == "AGREE"
    assert hist[0].changed_by is not None
    rec = _oc(db_session, a)
    assert rec.agreed_on is not None and rec.updated_by is not None
    assert db_session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "consent.update")
    ) == 1


def test_agree_without_verified_document_counts_in_intent_only(
    sclient, login_as, world, db_session
):
    _approve_policy(db_session)
    csrf = login_as()
    r = _put(sclient, csrf, world["b"], intent="AGREE", document_submitted=True, version=1)
    assert r.status_code == 200, r.text
    s = r.json()["summary"]["building_rate"]
    assert s["provisional"] is False, s["reasons"]
    assert s["intent_agree"] == 1 and s["official_agree"] == 0
    # 0/1 is stored normalised (Fraction) but is a real 0, not None.
    assert s["official_rate"] == {"num": 0, "den": 1} and s["official_rate_float"] == 0.0
    assert s["target_reached"] is False and s["additional_needed"] == 1
    vid = _vid(db_session, world["b"])
    r = sclient.get(f"{C}/{vid}/explain")
    assert r.status_code == 200
    assert r.json()["reasons"] == ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"]


def test_stale_version_returns_409(sclient, login_as, world, db_session):
    a = world["a"]
    csrf1 = login_as(email="admin1@example.com")
    assert _put(sclient, csrf1, a, intent="AGREE", version=1).status_code == 200
    csrf2 = login_as(email="admin2@example.com")
    r = _put(sclient, csrf2, a, intent="DISAGREE", version=1)
    assert r.status_code == 409
    assert r.json() == {"detail": "stale_version", "current_version": 2}
    assert _oc(db_session, a).intent == Intent.AGREE
    assert _count(db_session, ConsentHistory) == 1


def test_failure_mid_transaction_leaves_no_history_or_snapshot(
    sclient, login_as, world, db_session, monkeypatch
):
    from app.services import consent_service

    csrf = login_as()
    hist0, snap0 = _count(db_session, ConsentHistory), _count(db_session, CalculationSnapshot)
    audit0 = _count(db_session, AuditLog)

    def boom(db, as_of=None):
        raise RuntimeError("recalc failed")

    monkeypatch.setattr(consent_service, "recalculate", boom)
    with pytest.raises(RuntimeError):
        _put(sclient, csrf, world["a"], intent="AGREE", version=1)
    db_session.expire_all()
    assert _count(db_session, ConsentHistory) == hist0
    assert _count(db_session, CalculationSnapshot) == snap0
    assert _count(db_session, AuditLog) == audit0
    rec = _oc(db_session, world["a"])
    assert rec.intent == Intent.UNKNOWN and rec.version == 1


def test_only_consent_reviewer_or_admin_can_set_document_verified(
    sclient, login_as, world, db_session
):
    a = world["a"]
    csrf = login_as("DATA_ENTRY")
    # Even an unchanged value is rejected for DATA_ENTRY.
    assert _put(sclient, csrf, a, document_verified=False, version=1).status_code == 403
    assert _put(sclient, csrf, a, document_verified=True, version=1).status_code == 403
    r = _put(sclient, csrf, a, intent="AGREE", document_submitted=True, version=1)
    assert r.status_code == 200
    csrf = login_as("READ_ONLY")
    assert _put(sclient, csrf, a, note="x", version=2).status_code == 403
    csrf = login_as("CONSENT_REVIEWER")
    assert _put(sclient, csrf, a, intent="DISAGREE", version=2).status_code == 403
    r = _put(sclient, csrf, a, document_verified=True, version=2)
    assert r.status_code == 200, r.text
    assert r.json()["consent"]["document_verified"] is True
    csrf = login_as("ADMIN")
    r = _put(sclient, csrf, a, document_verified=False, version=3)
    assert r.status_code == 200


def test_unapproved_policy_marks_summary_provisional(sclient, login_as, world, db_session):
    csrf = login_as()
    s = _put(sclient, csrf, world["a"], intent="AGREE", version=1).json()["summary"]
    assert s["provisional"] is True and s["policy_version"] == 0
    for rate in (s["building_rate"], s["land_rate"]):
        assert "PROVISIONAL_POLICY_UNAPPROVED" in rate["reasons"]
        assert rate["target_reached"] is None and rate["additional_needed"] is None
        assert rate["official_rate"] is None and rate["official_rate_float"] is None
        assert rate["target"] is None


# ---- additional tests -------------------------------------------------------
def test_provisional_snapshot_stores_null_target_even_with_approved_policy(
    sclient, login_as, world, db_session
):
    """Approved policy + unverified ownership -> BOTH rates provisional; never 'achieved'."""
    _approve_policy(db_session, target="0.5")
    db_session.execute(
        Ownership.__table__.update().where(Ownership.owner_id == world["b"].id)
        .values(verified=False)
    )
    csrf = login_as()
    for o in (world["a"], world["b"]):
        r = _put(sclient, csrf, o, intent="AGREE",
                 document_submitted=True, document_verified=True, version=1)
        assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert s["provisional"] is True
    for rate in (s["building_rate"], s["land_rate"]):
        assert "UNVERIFIED_ASSETS" in rate["reasons"]
        assert rate["target_reached"] is None and rate["additional_needed"] is None
    snap = _snap(db_session)
    assert snap.policy_version == 1
    assert snap.result["building_rate"]["target_reached"] is None
    assert snap.result["data_source"]["unverified_asset_count"] == 1


def test_policy_approve_role_gate_and_versioning(sclient, login_as, world, db_session):
    body = {
        "target_ratio": "0.75", "target_op": "GTE", "joint_rep_threshold": "0.75",
        "area_requirement_applies": False, "law_refs": ["시행령 제33조"], "approved": False,
    }
    csrf = login_as()
    r = sclient.get(POL)
    assert r.status_code == 200
    assert r.json()["active"]["version"] == 0 and r.json()["active"]["provisional"] is True
    no_op = {k: v for k, v in body.items() if k != "target_op"}
    assert sclient.put(POL, json=no_op, headers={H: csrf}).status_code == 422
    assert sclient.put(POL, json={**body, "approved": True}, headers={H: csrf}).status_code == 403
    r = sclient.put(POL, json=body, headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["version"] == 1 and r.json()["approved"] is False
    assert r.json()["land_target_ratio"] is None and r.json()["land_count_each_coowner"] is False
    csrf = login_as("SUPER_ADMIN")
    r = sclient.put(POL, json={**body, "approved": True, "target_ratio": None}, headers={H: csrf})
    assert r.status_code == 422
    # a land target needs its operator, and vice versa
    assert sclient.put(POL, json={**body, "land_target_ratio": "3/10"},
                       headers={H: csrf}).status_code == 422
    assert sclient.put(POL, json={**body, "land_target_op": "GTE"},
                       headers={H: csrf}).status_code == 422
    # approval WITHOUT a land target is allowed
    r = sclient.put(POL, json={**body, "approved": True, "target_op": "GT"}, headers={H: csrf})
    assert r.status_code == 201, r.text
    v2 = r.json()
    assert v2["version"] == 2 and v2["approved"] is True
    assert v2["approved_by"] is not None and v2["approved_at"] is not None
    rows = db_session.scalars(select(ConsentPolicy).order_by(ConsentPolicy.version)).all()
    assert [(p.version, p.approved, p.target_op) for p in rows] == [
        (1, False, "GTE"), (2, True, "GT")]
    active = sclient.get(POL).json()["active"]
    assert active["version"] == 2 and active["provisional"] is False
    assert active["land_target_ratio"] is None
    snap = _snap(db_session)
    assert snap.policy_version == 2
    assert "LAND_TARGET_NOT_SET" in snap.result["land_rate"]["reasons"]
    assert snap.result["land_rate"]["provisional"] is True
    assert {r.policy_version for r in db_session.scalars(
        select(VoterUnitRow).where(VoterUnitRow.active.is_(True)))} == {2}
    # a later version WITH a land target and the co-owner switch
    r = sclient.put(POL, json={**body, "approved": True, "land_target_ratio": "3/10",
                               "land_target_op": "GTE", "land_count_each_coowner": True},
                    headers={H: csrf})
    assert r.status_code == 201, r.text
    v3 = r.json()
    assert (v3["land_target_ratio"], v3["land_target_num"], v3["land_target_den"],
            v3["land_target_op"], v3["land_count_each_coowner"]) == ("3/10", 3, 10, "GTE", True)
    assert _snap(db_session).result["land_rate"]["target"] == {"num": 3, "den": 10, "op": "GTE"}
    csrf = login_as("DATA_ENTRY")
    assert sclient.put(POL, json=body, headers={H: csrf}).status_code == 403


def test_consent_rows_never_contain_contact(sclient, login_as, world, db_session):
    csrf = login_as("SUPER_ADMIN")
    r = _put(sclient, csrf, world["a"], intent="AGREE", note="방문 확인", version=1)
    assert r.status_code == 200
    vid = _vid(db_session, world["a"])
    texts = [r.text, sclient.get(C).text, sclient.get(f"{C}/{vid}/explain").text,
             sclient.get(f"{C}/owners/{world['a'].id}").text]
    for t in texts:
        assert SECRET_CONTACT not in t and "contact" not in t
    assert "김갑동" in texts[1]
    for h in db_session.scalars(select(ConsentHistory)):
        assert "contact" not in str(h.before) + str(h.after)
    for a in db_session.scalars(select(AuditLog)):
        assert SECRET_CONTACT not in str(a.detail) and "contact" not in str(a.detail)


def test_list_rows_fields_filters_and_paging(sclient, login_as, world, db_session):
    csrf = login_as()
    va, vb = _vid(db_session, world["a"]), _vid(db_session, world["b"])
    assert va.startswith("L-") and vb.startswith("B-")
    _put(sclient, csrf, world["a"], intent="AGREE", version=1)
    rows = {i["voter_id"]: i for i in sclient.get(C).json()["items"]}
    rb = rows[vb]
    assert rb["population"] == "BUILDING" and rows[va]["population"] == "LAND"
    assert rb["jibun"] == "신영동 1-1" and rb["building_name"] == "신영빌라"
    assert rb["housing_type"] == "MULTI_UNIT" and rb["dong"] == "A" and rb["ho"] == "101"
    assert rb["owner_display_name"] == "이을순"
    # (0013) p1 carries the building: A's LAND of p1 is no 토지 동의율 input, the unit is p2 only
    assert rows[va]["jibun"] == "신영동 2-2"
    for k in ("result", "agree_count", "owner_count", "threshold", "members"):
        assert k in rb
    (m,) = rb["members"]
    for k in ("owner_id", "display_name", "intent", "document_submitted", "document_verified",
              "confirmed_on", "method", "note", "updated_by", "updated_at", "version"):
        assert k in m
    ids = lambda **p: {i["voter_id"] for i in sclient.get(C, params=p).json()["items"]}  # noqa: E731
    # (0013) the building's lot p1 forms no 토지 unit: only the 호
    assert ids(building_id=str(world["b1"].id)) == {vb}
    assert ids(parcel_id=str(world["p1"].id)) == {vb}
    assert ids(parcel_id=str(world["p2"].id)) == {va}
    assert ids(intent="AGREE") == {va}
    assert ids(population="BUILDING") == {vb} and ids(population="LAND") == {va}
    assert ids(owner_id=str(world["b"].id)) == {vb}
    assert ids(joint=True) == set() and ids(joint=False) == {va, vb}
    r = sclient.get(C, params={"page_size": 1, "page": 2})
    assert r.json()["total"] == 2 and len(r.json()["items"]) == 1
    assert sclient.get(C, params={"page_size": 201}).status_code == 422
    assert sclient.get(C, params={"intent": "MAYBE"}).status_code == 422
    assert sclient.get(C, params={"population": "BOTH"}).status_code == 422


def test_explain_unknown_voter_and_owner_404(sclient, login_as, world):
    login_as()
    assert sclient.get(f"{C}/V-doesnotexist/explain").status_code == 404
    csrf = login_as("SUPER_ADMIN")
    missing = "00000000-0000-0000-0000-000000000000"
    assert _put(sclient, csrf, missing, note="x", version=1).status_code == 404
    assert sclient.get(f"{C}/owners/{missing}").status_code == 404


def test_the_old_voter_unit_put_is_gone(sclient, login_as, world, db_session):
    csrf = login_as("SUPER_ADMIN")
    vid = _vid(db_session, world["a"])
    r = sclient.put(f"{C}/{vid}", json={"intent": "AGREE", "version": 1}, headers={H: csrf})
    assert r.status_code in (404, 405)


def test_owner_merge_keeps_the_owner_consent(sclient, login_as, world, db_session):
    """Before 0012 a merge superseded the unit record (re-entry). Now the consent belongs to the
    owner: B becoming A's co-owner of p2 merges the LAND units, nothing is lost or re-entered,
    and the merged unit is derived from both owners' own intents."""
    csrf = login_as()
    va = _vid(db_session, world["a"])
    assert _put(sclient, csrf, world["a"], intent="AGREE", version=1).status_code == 200
    r = sclient.post(
        "/api/admin/people/ownerships",
        # (0013) p2 is building-less; p1 carries the building, so it forms no 토지 unit
        json={"owner_id": str(world["b"].id), "asset_type": "LAND",
              "asset_id": str(world["p2"].id), "verified": True},
        headers={H: csrf},
    )
    assert r.status_code == 201, r.text
    db_session.expire_all()
    assert not db_session.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == va)).one().active
    assert _oc(db_session, world["a"]).intent == Intent.AGREE  # preserved, on the owner
    land = sclient.get(C, params={"population": "LAND"}).json()["items"]
    assert len(land) == 1 and land[0]["owner_count"] == 2
    assert land[0]["agree_count"] == 1 and land[0]["result"] == "UNKNOWN"  # 1/2 < 3/4, open
    # nothing legacy to re-review (no consent_records were ever written)
    assert sclient.get(f"{C}/superseded").json()["items"] == []
    # B agrees too -> 2/2 >= 3/4: the 토지 unit is AGREE; B also agrees in the 건물 rate
    r = _put(sclient, csrf, world["b"], intent="AGREE", version=1)
    s = r.json()["summary"]
    assert s["land_rate"]["intent_agree"] == 1 and s["building_rate"]["intent_agree"] == 1
    assert sorted(u["population"] for u in r.json()["units"]) == ["BUILDING", "LAND"]


def _land_denominator(db) -> int:
    return _snap(db).result["land_rate"]["denominator"]


def test_ownership_change_rebuilds_voter_units(sclient, login_as, db_session):
    """An owner alone is not a consent target; the first ownership makes it one."""
    csrf = login_as()
    snap0 = _count(db_session, CalculationSnapshot)
    r = sclient.post("/api/admin/people/owners",
                     json={"kind": "PRIVATE", "display_name": "박병철"}, headers={H: csrf})
    assert r.status_code == 201
    owner_id = r.json()["id"]
    assert db_session.scalars(select(VoterUnitRow)).all() == []
    assert _count(db_session, CalculationSnapshot) == snap0 + 1  # still recalculated
    assert _land_denominator(db_session) == 0
    assert _count(db_session, OwnerConsent) == 0  # no consent record without a unit

    p = Parcel(pnu="3" * 19)
    db_session.add(p)
    db_session.commit()
    r = sclient.post("/api/admin/people/ownerships",
                     json={"owner_id": owner_id, "asset_type": "LAND", "asset_id": str(p.id),
                           "verified": True}, headers={H: csrf})
    assert r.status_code == 201, r.text
    rows = db_session.scalars(select(VoterUnitRow)).all()
    assert [(r.owner_ids, r.population) for r in rows] == [([owner_id], "LAND")]
    rec = db_session.scalar(select(OwnerConsent).where(OwnerConsent.owner_id == rows[0].owner_ids[0]))
    assert rec.intent == Intent.UNKNOWN
    assert _land_denominator(db_session) == 1
    r = sclient.put(f"/api/admin/people/owners/{owner_id}",
                    json={"whereabouts_unknown": True, "whereabouts_note": "반송 확인"}, headers={H: csrf})
    assert r.status_code == 200
    db_session.refresh(rows[0])
    assert rows[0].excluded is True
    assert _land_denominator(db_session) == 0


def test_creating_an_owner_does_not_change_the_denominator(sclient, login_as, world, db_session):
    csrf = login_as()
    before = _snap(db_session).result
    units_before = _count(db_session, VoterUnitRow)
    r = sclient.post("/api/admin/people/owners",
                     json={"kind": "PRIVATE", "display_name": "무자산"}, headers={H: csrf})
    assert r.status_code == 201
    pub = sclient.post("/api/admin/people/owners",
                       json={"kind": "PUBLIC", "agency_id": "AG-1", "display_name": "시험 기관"},
                       headers={H: csrf})
    assert pub.status_code == 201
    after = _snap(db_session).result
    for k in ("building_rate", "land_rate"):
        assert after[k]["denominator"] == before[k]["denominator"]
    assert _count(db_session, VoterUnitRow) == units_before


def test_deleting_the_last_ownership_deactivates_the_unit_keeping_the_consent(
    sclient, login_as, db_session
):
    csrf = login_as()
    owner = sclient.post("/api/admin/people/owners",
                         json={"kind": "PRIVATE", "display_name": "단일"}, headers={H: csrf}).json()
    p = Parcel(pnu="4" * 19)
    db_session.add(p)
    db_session.commit()
    own = sclient.post("/api/admin/people/ownerships",
                       json={"owner_id": owner["id"], "asset_type": "LAND",
                             "asset_id": str(p.id), "verified": True}, headers={H: csrf}).json()
    vid = db_session.scalars(select(VoterUnitRow)).one().voter_id
    assert _put(sclient, csrf, owner["id"], intent="AGREE", version=1).status_code == 200
    assert _land_denominator(db_session) == 1

    assert sclient.delete(f"/api/admin/people/ownerships/{own['id']}", headers={H: csrf}).status_code == 204
    db_session.expire_all()
    row = db_session.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == vid)).one()
    assert row.active is False  # never deleted
    rec = db_session.scalar(select(OwnerConsent).where(OwnerConsent.owner_id == row.owner_ids[0]))
    assert rec.intent == Intent.AGREE  # consent kept on the owner
    assert _land_denominator(db_session) == 0
    assert sclient.get(C).json()["items"] == []
    # an owner in no unit: an edit would count nowhere -> 409
    assert _put(sclient, csrf, owner["id"], intent="DISAGREE", version=2).status_code == 409
    assert sclient.get(f"/api/admin/people/owners/{owner['id']}").status_code == 200


def test_change_away_from_agree_is_plain_recorded_change(sclient, login_as, world, db_session):
    """No withdrawal window / deemed consent: those rules were removed by the user."""
    csrf = login_as()
    a = world["a"]
    r = _put(sclient, csrf, a, intent="AGREE", confirmed_on="2026-01-02", version=1)
    assert r.status_code == 200 and r.json()["consent"]["agreed_on"] == "2026-01-02"
    r = _put(sclient, csrf, a, intent="DISAGREE", version=2)
    assert r.status_code == 200, r.text
    assert "withdrawn" not in r.json()["consent"]
    assert r.json()["summary"]["land_rate"]["intent_agree"] == 0
    hist = db_session.scalars(select(ConsentHistory).where(ConsentHistory.owner_id == a.id)
                              .order_by(ConsentHistory.created_at, ConsentHistory.id)).all()
    assert [(h.before["intent"], h.after["intent"]) for h in hist][-1] == ("AGREE", "DISAGREE")
    for removed in ({"withdraw": True}, {"requested_on": "2026-01-01"}, {"withdrawn": True}):
        assert _put(sclient, csrf, a, version=3, **removed).status_code == 422
    assert sclient.get(f"{C}/deemed-candidates").status_code in (404, 405)


# ---- document verification reset (review fix) -------------------------------
def _verified_agree(sclient, csrf, owner, version=1, **extra):
    """ADMIN (a verifier) agrees and verifies in one combined patch."""
    r = _put(sclient, csrf, owner, intent="AGREE", document_submitted=True,
             document_verified=True, version=version, **extra)
    assert r.status_code == 200, r.text
    return r


def test_data_entry_intent_flip_resets_verification(sclient, login_as, world, db_session):
    _approve_policy(db_session)
    a = world["a"]
    r = _verified_agree(sclient, login_as("ADMIN"), a)
    assert r.json()["consent"]["document_verified"] is True
    assert r.json()["summary"]["land_rate"]["intent_agree"] == 1
    assert r.json()["units"][0]["official"] is True
    csrf = login_as("DATA_ENTRY")
    r = _put(sclient, csrf, a, intent="DISAGREE", version=2)
    assert r.status_code == 200, r.text
    assert r.json()["consent"]["document_verified"] is False
    r = _put(sclient, csrf, a, intent="AGREE", version=3)
    assert r.status_code == 200, r.text
    assert r.json()["consent"]["document_verified"] is False
    assert r.json()["units"][0]["official"] is False
    assert r.json()["summary"]["land_rate"]["intent_agree"] == 1
    hist = db_session.scalars(select(ConsentHistory).where(ConsentHistory.owner_id == a.id)
                              .order_by(ConsentHistory.created_at, ConsentHistory.id)).all()
    flip = hist[1]
    assert flip.before["document_verified"] is True and flip.after["document_verified"] is False
    audits = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "consent.update")
        .order_by(AuditLog.created_at, AuditLog.id)).all()
    assert [a.detail.get("verification_reset") for a in audits].count(True) == 1


def test_joint_unit_official_needs_enough_verified_members(sclient, login_as, world, db_session):
    """A 공유 unit is AGREE when its members' agreement reaches the threshold, and OFFICIAL only
    when enough of them carry a VERIFIED document (replaces the joint-count edit test)."""
    from app.services.consent_service import rebuild_voter_units, recalculate

    db = db_session
    _approve_policy(db)
    c, d = _owner(db, "공유1"), _owner(db, "공유2")
    p3 = Parcel(pnu="3" * 19)
    db.add(p3)
    db.flush()
    _own(db, c, AssetType.LAND, p3)
    _own(db, d, AssetType.LAND, p3)
    from tests.factories import official_list

    official_list(db, p3)  # the world has an official list: p3 must be on it to count
    rebuild_voter_units(db)
    recalculate(db)
    r = _verified_agree(sclient, login_as("ADMIN"), c)
    (unit,) = r.json()["units"]
    assert (unit["agree_count"], unit["owner_count"], unit["result"]) == (1, 2, "UNKNOWN")
    csrf = login_as("DATA_ENTRY")
    r = _put(sclient, csrf, d, intent="AGREE", document_submitted=True, version=1)
    (unit,) = r.json()["units"]
    assert unit["result"] == "AGREE" and unit["official"] is False  # 1 verified of 2 < 3/4
    land = r.json()["summary"]["land_rate"]
    assert land["intent_agree"] == 1 and land["joint_units"] == 1
    r = _put(sclient, login_as("CONSENT_REVIEWER"), d, document_verified=True, version=2)
    assert r.json()["units"][0]["official"] is True


def test_document_submitted_change_resets_verification(sclient, login_as, world, db_session):
    _verified_agree(sclient, login_as("ADMIN"), world["a"])
    r = _put(sclient, login_as("DATA_ENTRY"), world["a"], document_submitted=False, version=2)
    assert r.status_code == 200
    assert r.json()["consent"]["document_verified"] is False
    # unrelated fields do not reset verification
    _verified_agree(sclient, login_as("ADMIN", email="admin2@example.com"), world["b"])
    r = _put(sclient, login_as("DATA_ENTRY", email="de2@example.com"), world["b"], note="메모",
             version=2)
    assert r.json()["consent"]["document_verified"] is True


def test_admin_intent_edit_without_verified_flag_resets(sclient, login_as, world, db_session):
    csrf = login_as("ADMIN")
    _verified_agree(sclient, csrf, world["a"])
    r = _put(sclient, csrf, world["a"], intent="PENDING", version=2)
    assert r.status_code == 200
    assert r.json()["consent"]["document_verified"] is False
    assert _oc(db_session, world["a"]).document_verified is False


def test_verifying_without_submitted_document_is_422(sclient, login_as, world, db_session):
    a = world["a"]
    _put(sclient, login_as("DATA_ENTRY"), a, intent="AGREE", version=1)
    csrf = login_as("CONSENT_REVIEWER")
    r = _put(sclient, csrf, a, document_verified=True, version=2)
    assert r.status_code == 422
    assert "true" not in r.text.lower()
    assert _oc(db_session, a).document_verified is False
    assert _count(db_session, ConsentHistory) == 1
    r = _put(sclient, login_as("ADMIN"), a, document_verified=True,
             document_submitted=False, version=2)
    assert r.status_code == 422
