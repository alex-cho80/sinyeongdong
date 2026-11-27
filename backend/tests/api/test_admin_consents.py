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
    ConsentRecord,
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


def _vid(db, owner) -> str:
    rows = db.scalars(select(VoterUnitRow).where(VoterUnitRow.active.is_(True))).all()
    return next(r.voter_id for r in rows if str(owner.id) in r.owner_ids)


def _approve_policy(db, version=1, target="0.75"):
    from fractions import Fraction

    t = Fraction(Decimal(target))
    db.add(ConsentPolicy(
        version=version, approved=True, target_num=t.numerator, target_den=t.denominator,
        target_op="GTE", joint_num=3, joint_den=4, area_requirement_applies=False,
        law_refs=["도시정비법 시행령 제33조"],
    ))
    db.flush()


def _put(sclient, csrf, vid, **body):
    return sclient.put(f"{C}/{vid}", json=body, headers={H: csrf})


def _count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


# ---- brief tests ------------------------------------------------------------
def test_default_intent_is_unknown_and_not_disagree(sclient, login_as, world, db_session):
    login_as()
    r = sclient.get(C)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 2
    assert {i["intent"] for i in items} == {"UNKNOWN"}
    snap = db_session.scalars(
        select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())
    ).first()
    counts = snap.result["counts_by_intent"]
    assert counts["UNKNOWN"] == 2 and counts["DISAGREE"] == 0
    assert snap.result["intent_agree"] == 0


def test_set_agree_updates_summary_and_history(sclient, login_as, world, db_session):
    csrf = login_as()
    vid = _vid(db_session, world["a"])
    r = _put(sclient, csrf, vid, intent="AGREE", version=1)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["row"]["intent"] == "AGREE" and body["row"]["version"] == 2
    s = body["summary"]
    assert s["counts_by_intent"]["AGREE"] == 1 and s["counts_by_intent"]["UNKNOWN"] == 1
    assert s["intent_agree"] == 1 and s["denominator"] == 2
    assert s["intent_rate"] == {"num": 1, "den": 2} and s["intent_rate_float"] == 0.5
    hist = db_session.scalars(
        select(ConsentHistory).where(ConsentHistory.voter_id == vid)
    ).all()
    assert len(hist) == 1
    assert hist[0].before["intent"] == "UNKNOWN" and hist[0].after["intent"] == "AGREE"
    assert hist[0].changed_by is not None
    rec = db_session.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))
    assert rec.agreed_on is not None and rec.updated_by is not None
    assert db_session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "consent.update")
    ) == 1


def test_agree_without_verified_document_counts_in_intent_only(
    sclient, login_as, world, db_session
):
    _approve_policy(db_session)
    csrf = login_as()
    vid = _vid(db_session, world["a"])
    r = _put(sclient, csrf, vid, intent="AGREE", document_submitted=True, version=1)
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert s["provisional"] is False
    assert s["intent_agree"] == 1 and s["official_agree"] == 0
    # 0/2 is stored normalised (Fraction) but is a real 0, not None.
    assert s["official_rate"] == {"num": 0, "den": 1} and s["official_rate_float"] == 0.0
    assert s["target_reached"] is False and s["additional_needed"] == 2
    r = sclient.get(f"{C}/{vid}/explain")
    assert r.status_code == 200
    assert r.json()["reasons"] == ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"]


def test_stale_version_returns_409(sclient, login_as, world, db_session):
    vid = _vid(db_session, world["a"])
    csrf1 = login_as(email="admin1@example.com")
    assert _put(sclient, csrf1, vid, intent="AGREE", version=1).status_code == 200
    csrf2 = login_as(email="admin2@example.com")
    r = _put(sclient, csrf2, vid, intent="DISAGREE", version=1)
    assert r.status_code == 409
    assert r.json() == {"detail": "stale_version", "current_version": 2}
    rec = db_session.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))
    assert rec.intent == Intent.AGREE
    assert _count(db_session, ConsentHistory) == 1


def test_failure_mid_transaction_leaves_no_history_or_snapshot(
    sclient, login_as, world, db_session, monkeypatch
):
    from app.services import consent_service

    csrf = login_as()
    vid = _vid(db_session, world["a"])
    hist0, snap0 = _count(db_session, ConsentHistory), _count(db_session, CalculationSnapshot)
    audit0 = _count(db_session, AuditLog)

    def boom(db, as_of=None):
        raise RuntimeError("recalc failed")

    monkeypatch.setattr(consent_service, "recalculate", boom)
    with pytest.raises(RuntimeError):
        _put(sclient, csrf, vid, intent="AGREE", version=1)
    db_session.expire_all()
    assert _count(db_session, ConsentHistory) == hist0
    assert _count(db_session, CalculationSnapshot) == snap0
    assert _count(db_session, AuditLog) == audit0
    rec = db_session.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))
    assert rec.intent == Intent.UNKNOWN and rec.version == 1


def test_only_consent_reviewer_or_admin_can_set_document_verified(
    sclient, login_as, world, db_session
):
    vid = _vid(db_session, world["a"])
    csrf = login_as("DATA_ENTRY")
    # Even an unchanged value is rejected for DATA_ENTRY.
    assert _put(sclient, csrf, vid, document_verified=False, version=1).status_code == 403
    assert _put(sclient, csrf, vid, document_verified=True, version=1).status_code == 403
    r = _put(sclient, csrf, vid, intent="AGREE", document_submitted=True, version=1)
    assert r.status_code == 200
    csrf = login_as("READ_ONLY")
    assert _put(sclient, csrf, vid, note="x", version=2).status_code == 403
    csrf = login_as("CONSENT_REVIEWER")
    assert _put(sclient, csrf, vid, intent="DISAGREE", version=2).status_code == 403
    r = _put(sclient, csrf, vid, document_verified=True, version=2)
    assert r.status_code == 200, r.text
    assert r.json()["row"]["document_verified"] is True
    csrf = login_as("ADMIN")
    r = _put(sclient, csrf, vid, document_verified=False, version=3)
    assert r.status_code == 200


def test_unapproved_policy_marks_summary_provisional(sclient, login_as, world, db_session):
    csrf = login_as()
    vid = _vid(db_session, world["a"])
    s = _put(sclient, csrf, vid, intent="AGREE", version=1).json()["summary"]
    assert s["provisional"] is True
    assert "PROVISIONAL_POLICY_UNAPPROVED" in s["reasons"]
    assert s["policy_version"] == 0
    assert s["target_reached"] is None and s["additional_needed"] is None
    assert s["official_rate"] is None and s["official_rate_float"] is None


# ---- additional tests -------------------------------------------------------
def test_provisional_snapshot_stores_null_target_even_with_approved_policy(
    sclient, login_as, world, db_session
):
    """Approved policy + unverified ownership -> provisional; never reads as achieved."""
    _approve_policy(db_session, target="0.5")
    db_session.execute(
        Ownership.__table__.update().where(Ownership.owner_id == world["b"].id)
        .values(verified=False)
    )
    csrf = login_as()
    for o in (world["a"], world["b"]):
        r = _put(sclient, csrf, _vid(db_session, o), intent="AGREE",
                 document_submitted=True, document_verified=True, version=1)
        assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert s["provisional"] is True and "UNVERIFIED_ASSETS" in s["reasons"]
    assert s["target_reached"] is None and s["additional_needed"] is None
    snap = db_session.scalars(
        select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())
    ).first()
    assert snap.policy_version == 1
    assert snap.result["target_reached"] is None and snap.result["additional_needed"] is None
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
    csrf = login_as("SUPER_ADMIN")
    r = sclient.put(POL, json={**body, "approved": True, "target_ratio": None}, headers={H: csrf})
    assert r.status_code == 422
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
    snap = db_session.scalars(
        select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())
    ).first()
    assert snap.policy_version == 2
    assert {r.policy_version for r in db_session.scalars(
        select(VoterUnitRow).where(VoterUnitRow.active.is_(True)))} == {2}
    csrf = login_as("DATA_ENTRY")
    assert sclient.put(POL, json=body, headers={H: csrf}).status_code == 403


def test_consent_rows_never_contain_contact(sclient, login_as, world, db_session):
    csrf = login_as("SUPER_ADMIN")
    vid = _vid(db_session, world["a"])
    r = _put(sclient, csrf, vid, intent="AGREE", note="방문 확인", version=1)
    assert r.status_code == 200
    texts = [r.text, sclient.get(C).text, sclient.get(f"{C}/{vid}/explain").text]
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
    _put(sclient, csrf, va, intent="AGREE", version=1)
    rows = {i["voter_id"]: i for i in sclient.get(C).json()["items"]}
    rb = rows[vb]
    assert rb["jibun"] == "신영동 1-1" and rb["building_name"] == "신영빌라"
    assert rb["housing_type"] == "MULTI_UNIT" and rb["dong"] == "A" and rb["ho"] == "101"
    assert rb["owner_display_name"] == "이을순"
    assert rows[va]["jibun"] == "신영동 1-1, 신영동 2-2"
    for k in ("intent", "document_submitted", "document_verified", "confirmed_on", "method",
              "note", "updated_by", "updated_at", "version"):
        assert k in rb
    ids = lambda **p: {i["voter_id"] for i in sclient.get(C, params=p).json()["items"]}  # noqa: E731
    assert ids(building_id=str(world["b1"].id)) == {vb}
    assert ids(parcel_id=str(world["p1"].id)) == {va, vb}
    assert ids(parcel_id=str(world["p2"].id)) == {va}
    assert ids(intent="AGREE") == {va}
    r = sclient.get(C, params={"page_size": 1, "page": 2})
    assert r.json()["total"] == 2 and len(r.json()["items"]) == 1
    assert sclient.get(C, params={"page_size": 201}).status_code == 422
    assert sclient.get(C, params={"intent": "MAYBE"}).status_code == 422


def test_explain_unknown_voter_404(sclient, login_as, world):
    login_as()
    assert sclient.get(f"{C}/V-doesnotexist/explain").status_code == 404
    csrf = login_as("SUPER_ADMIN")
    assert _put(sclient, csrf, "V-doesnotexist", note="x", version=1).status_code == 404


def test_superseded_units_after_owner_merge(sclient, login_as, world, db_session):
    csrf = login_as()
    va, vb = _vid(db_session, world["a"]), _vid(db_session, world["b"])
    assert _put(sclient, csrf, va, intent="AGREE", version=1).status_code == 200
    # B becomes co-owner of A's parcel -> A and B merge into one voter unit.
    r = sclient.post(
        "/api/admin/people/ownerships",
        json={"owner_id": str(world["b"].id), "asset_type": "LAND",
              "asset_id": str(world["p1"].id), "verified": True},
        headers={H: csrf},
    )
    assert r.status_code == 201, r.text
    assert _count(db_session, VoterUnitRow) == 3  # never deleted
    old = {r.voter_id: r for r in db_session.scalars(
        select(VoterUnitRow).where(VoterUnitRow.voter_id.in_([va, vb])))}
    assert not old[va].active and not old[vb].active
    rec_a = db_session.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == va))
    assert rec_a.intent == Intent.AGREE  # preserved
    sup_hist = db_session.scalars(
        select(ConsentHistory).where(ConsentHistory.voter_id == va)
        .order_by(ConsentHistory.created_at)).all()
    assert sup_hist[-1].after["superseded"] is True
    items = sclient.get(C).json()["items"]
    assert len(items) == 1 and items[0]["intent"] == "UNKNOWN"
    merged = items[0]["voter_id"]
    sup = sclient.get(f"{C}/superseded").json()["items"]
    assert [i["voter_id"] for i in sup] == [va]
    assert sup[0]["intent"] == "AGREE" and merged in sup[0]["superseded_by"]
    # inactive units are not editable
    assert _put(sclient, csrf, va, intent="DISAGREE", version=2).status_code == 409
    snap = db_session.scalars(
        select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())
    ).first()
    assert snap.result["denominator"] == 1 and snap.result["intent_agree"] == 0


def _denominator(db) -> int:
    db.expire_all()
    snap = db.scalars(
        select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())
    ).first()
    return snap.result["denominator"]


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
    assert _denominator(db_session) == 0

    p = Parcel(pnu="3" * 19)
    db_session.add(p)
    db_session.commit()
    r = sclient.post("/api/admin/people/ownerships",
                     json={"owner_id": owner_id, "asset_type": "LAND", "asset_id": str(p.id),
                           "verified": True}, headers={H: csrf})
    assert r.status_code == 201, r.text
    rows = db_session.scalars(select(VoterUnitRow)).all()
    assert [r.owner_ids for r in rows] == [[owner_id]]
    rec = db_session.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == rows[0].voter_id))
    assert rec.intent == Intent.UNKNOWN
    assert _denominator(db_session) == 1
    r = sclient.put(f"/api/admin/people/owners/{owner_id}",
                    json={"whereabouts_unknown": True, "whereabouts_note": "반송 확인"}, headers={H: csrf})
    assert r.status_code == 200
    db_session.refresh(rows[0])
    assert rows[0].excluded is True


def test_creating_an_owner_does_not_change_the_denominator(sclient, login_as, world, db_session):
    csrf = login_as()
    before = _denominator(db_session)
    units_before = _count(db_session, VoterUnitRow)
    r = sclient.post("/api/admin/people/owners",
                     json={"kind": "PRIVATE", "display_name": "무자산"}, headers={H: csrf})
    assert r.status_code == 201
    assert _denominator(db_session) == before
    assert _count(db_session, VoterUnitRow) == units_before
    pub = sclient.post("/api/admin/people/owners",
                       json={"kind": "PUBLIC", "agency_id": "AG-1", "display_name": "시험 기관"},
                       headers={H: csrf})
    assert pub.status_code == 201
    assert _denominator(db_session) == before


def test_deleting_the_last_ownership_deactivates_the_unit_keeping_history(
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
    assert _put(sclient, csrf, vid, intent="AGREE", version=1).status_code == 200
    assert _denominator(db_session) == 1

    assert sclient.delete(f"/api/admin/people/ownerships/{own['id']}", headers={H: csrf}).status_code == 204
    db_session.expire_all()
    row = db_session.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id == vid)).one()
    assert row.active is False  # never deleted
    rec = db_session.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))
    assert rec.intent == Intent.AGREE  # consent kept
    hist = db_session.scalars(
        select(ConsentHistory).where(ConsentHistory.voter_id == vid).order_by(ConsentHistory.created_at)
    ).all()
    assert hist[-1].after["superseded"] is True and len(hist) >= 2
    assert _denominator(db_session) == 0
    assert sclient.get(C).json()["items"] == []
    # the owner row itself is untouched
    assert sclient.get(f"/api/admin/people/owners/{owner['id']}").status_code == 200


def test_change_away_from_agree_is_plain_recorded_change(sclient, login_as, world, db_session):
    """No withdrawal window / deemed consent: those rules were removed by the user."""
    csrf = login_as()
    vid = _vid(db_session, world["a"])
    r = _put(sclient, csrf, vid, intent="AGREE", confirmed_on="2026-01-02", version=1)
    assert r.status_code == 200 and r.json()["row"]["agreed_on"] == "2026-01-02"
    r = _put(sclient, csrf, vid, intent="DISAGREE", version=2)
    assert r.status_code == 200, r.text
    assert "withdrawn" not in r.json()["row"]
    assert r.json()["summary"]["intent_agree"] == 0
    hist = db_session.scalars(select(ConsentHistory).where(ConsentHistory.voter_id == vid)
                              .order_by(ConsentHistory.created_at, ConsentHistory.id)).all()
    assert [(h.before["intent"], h.after["intent"]) for h in hist][-1] == ("AGREE", "DISAGREE")
    for removed in ({"withdraw": True}, {"requested_on": "2026-01-01"}, {"withdrawn": True}):
        assert _put(sclient, csrf, vid, version=3, **removed).status_code == 422
    assert sclient.get(f"{C}/deemed-candidates").status_code in (404, 405)


# ---- document verification reset (review fix) -------------------------------
def _rec(db, vid):
    db.expire_all()
    return db.scalar(select(ConsentRecord).where(ConsentRecord.voter_id == vid))


def _verified_agree(sclient, csrf, vid, version=1, **extra):
    """ADMIN (a verifier) agrees and verifies in one combined patch."""
    r = _put(sclient, csrf, vid, intent="AGREE", document_submitted=True,
             document_verified=True, version=version, **extra)
    assert r.status_code == 200, r.text
    return r


def test_data_entry_intent_flip_resets_verification(sclient, login_as, world, db_session):
    vid = _vid(db_session, world["a"])
    r = _verified_agree(sclient, login_as("ADMIN"), vid)
    # verifier's own combined patch keeps verification
    assert r.json()["row"]["document_verified"] is True
    assert r.json()["summary"]["official_agree"] == 1
    csrf = login_as("DATA_ENTRY")
    r = _put(sclient, csrf, vid, intent="DISAGREE", version=2)
    assert r.status_code == 200, r.text
    assert r.json()["row"]["document_verified"] is False
    assert r.json()["summary"]["official_agree"] == 0
    r = _put(sclient, csrf, vid, intent="AGREE", version=3)
    assert r.status_code == 200, r.text
    assert r.json()["row"]["document_verified"] is False
    assert r.json()["summary"]["official_agree"] == 0
    assert r.json()["summary"]["intent_agree"] == 1
    hist = db_session.scalars(select(ConsentHistory).where(ConsentHistory.voter_id == vid)
                              .order_by(ConsentHistory.created_at, ConsentHistory.id)).all()
    flip = hist[1]
    assert flip.before["document_verified"] is True and flip.after["document_verified"] is False
    audits = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "consent.update")
        .order_by(AuditLog.created_at, AuditLog.id)).all()
    assert [a.detail.get("verification_reset") for a in audits].count(True) == 1


def test_data_entry_joint_ratio_edit_resets_verification(sclient, login_as, world, db_session):
    from app.services.consent_service import rebuild_voter_units, recalculate

    db = db_session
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
    vid = _vid(db, c)
    r = _verified_agree(sclient, login_as("ADMIN"), vid,
                        joint_agree_count=1, joint_total_count=2)
    assert r.json()["summary"]["official_agree"] == 0  # 1/2 below 3/4
    csrf = login_as("DATA_ENTRY")
    # the total must equal the unit's owner count (2): R6 / pre-merge fix 6
    r = _put(sclient, csrf, vid, joint_agree_count=2, joint_total_count=2, version=2)
    assert r.status_code == 200, r.text
    assert r.json()["row"]["document_verified"] is False
    assert r.json()["summary"]["official_agree"] == 0
    assert r.json()["summary"]["intent_agree"] == 1


def test_document_submitted_change_resets_verification(sclient, login_as, world, db_session):
    vid = _vid(db_session, world["a"])
    _verified_agree(sclient, login_as("ADMIN"), vid)
    r = _put(sclient, login_as("DATA_ENTRY"), vid, document_submitted=False, version=2)
    assert r.status_code == 200
    assert r.json()["row"]["document_verified"] is False
    # unrelated fields do not reset verification
    vb = _vid(db_session, world["b"])
    _verified_agree(sclient, login_as("ADMIN", email="admin2@example.com"), vb)
    r = _put(sclient, login_as("DATA_ENTRY", email="de2@example.com"), vb, note="메모", version=2)
    assert r.json()["row"]["document_verified"] is True


def test_admin_intent_edit_without_verified_flag_resets(sclient, login_as, world, db_session):
    vid = _vid(db_session, world["a"])
    csrf = login_as("ADMIN")
    _verified_agree(sclient, csrf, vid)
    r = _put(sclient, csrf, vid, intent="PENDING", version=2)
    assert r.status_code == 200
    assert r.json()["row"]["document_verified"] is False
    assert _rec(db_session, vid).document_verified is False


def test_verifying_without_submitted_document_is_422(sclient, login_as, world, db_session):
    vid = _vid(db_session, world["a"])
    _put(sclient, login_as("DATA_ENTRY"), vid, intent="AGREE", version=1)
    csrf = login_as("CONSENT_REVIEWER")
    r = _put(sclient, csrf, vid, document_verified=True, version=2)
    assert r.status_code == 422
    assert "true" not in r.text.lower()
    assert _rec(db_session, vid).document_verified is False
    assert _count(db_session, ConsentHistory) == 1
    r = _put(sclient, login_as("ADMIN"), vid, document_verified=True,
             document_submitted=False, version=2)
    assert r.status_code == 422
