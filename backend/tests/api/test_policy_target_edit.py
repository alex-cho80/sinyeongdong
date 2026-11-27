"""Item N: 목표 동의율 set/edit from the settings screen.

Editing is always a NEW version (immutability unchanged); the change reason goes into the
policy.create audit row; a stale form (another version saved meanwhile) gets 409. The values
below are arbitrary TEST values typed by the test, never product defaults.
"""
import pytest
from sqlalchemy import select

from app.models import AuditLog, ConsentPolicy

H = "X-CSRF-Token"
POL = "/api/admin/policies"
BODY = {
    "target_ratio": "2/3", "target_op": "GTE", "joint_rep_threshold": "1/2",
    "area_requirement_applies": False,
    "law_refs": [{"law": "시험용 법령", "article": "제1조", "note": None, "url": None}],
}


@pytest.fixture
def as_role(sclient, make_user, full_login):
    def _go(role):
        sclient.cookies.clear()
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


def _audit(db_session, version):
    return db_session.scalars(select(AuditLog).where(
        AuditLog.action == "policy.create", AuditLog.target == f"policy:{version}")).one()


def test_edit_is_a_new_version_with_reason_in_audit_and_listing(sclient, as_role, db_session):
    csrf = as_role("SUPER_ADMIN")
    r = sclient.put(POL, json={**BODY, "approved": True, "change_reason": "  최초 설정  ",
                                "expected_latest_version": 0}, headers={H: csrf})
    assert r.status_code == 201, r.text
    v1 = r.json()
    assert v1["change_reason"] == "최초 설정" and v1["created_by_email"] == "super_admin@example.com"
    r = sclient.put(POL, json={**BODY, "target_ratio": "3/4", "approved": True,
                                "change_reason": "목표 변경", "expected_latest_version": 1,
                                "based_on_version": 1}, headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["version"] == 2 and r.json()["target_ratio"] == "3/4"
    # version 1 is untouched (immutable), version 2 is the effective one
    rows = db_session.scalars(select(ConsentPolicy).order_by(ConsentPolicy.version)).all()
    assert [(p.version, p.target_num, p.target_den, p.approved) for p in rows] == [
        (1, 2, 3, True), (2, 3, 4, True)]
    a = _audit(db_session, 2)
    assert a.detail == {"version": 2, "approved": True, "reason": "목표 변경", "based_on": 1}
    body = sclient.get(POL).json()
    assert body["active"]["version"] == 2
    assert body["active"]["target_ratio"] == {"num": 3, "den": 4}
    by_v = {p["version"]: p for p in body["items"]}
    assert by_v[2]["change_reason"] == "목표 변경" and by_v[2]["based_on_version"] == 1
    assert by_v[1]["change_reason"] == "최초 설정"
    assert by_v[1]["created_by_email"] == "super_admin@example.com"


def test_without_reason_the_old_contract_is_unchanged(sclient, as_role, db_session):
    csrf = as_role("SUPER_ADMIN")
    r = sclient.put(POL, json=BODY, headers={H: csrf})
    assert r.status_code == 201
    assert r.json()["change_reason"] is None and r.json()["based_on_version"] is None
    assert _audit(db_session, 1).detail == {"version": 1, "approved": False}


@pytest.mark.parametrize("reason", ["", "   ", "x" * 501])
def test_reason_validation(sclient, as_role, reason):
    csrf = as_role("SUPER_ADMIN")
    r = sclient.put(POL, json={**BODY, "change_reason": reason}, headers={H: csrf})
    assert r.status_code == 422


def test_reason_at_the_limit_is_kept_whole(sclient, as_role, db_session):
    csrf = as_role("SUPER_ADMIN")
    reason = "가" * 500
    assert sclient.put(POL, json={**BODY, "change_reason": reason}, headers={H: csrf}).status_code == 201
    assert _audit(db_session, 1).detail["reason"] == reason


def test_concurrent_edit_is_refused(sclient, as_role, db_session):
    """Two editors opened the form when the newest version was 1: the second save gets 409
    and creates nothing."""
    csrf = as_role("SUPER_ADMIN")
    assert sclient.put(POL, json=BODY, headers={H: csrf}).status_code == 201
    first = sclient.put(POL, json={**BODY, "change_reason": "A", "expected_latest_version": 1},
                        headers={H: csrf})
    assert first.status_code == 201
    second = sclient.put(POL, json={**BODY, "approved": True, "change_reason": "B",
                                    "expected_latest_version": 1}, headers={H: csrf})
    assert second.status_code == 409 and second.json()["detail"] == "policy changed"
    assert db_session.scalar(select(ConsentPolicy).where(ConsentPolicy.version == 3)) is None
    assert not db_session.scalars(select(AuditLog).where(AuditLog.target == "policy:3")).all()


def test_based_on_must_exist(sclient, as_role):
    csrf = as_role("SUPER_ADMIN")
    r = sclient.put(POL, json={**BODY, "based_on_version": 5}, headers={H: csrf})
    assert r.status_code == 422


def test_area_rule_still_cannot_be_approved_with_a_reason(sclient, as_role):
    csrf = as_role("SUPER_ADMIN")
    r = sclient.put(POL, json={**BODY, "area_requirement_applies": True, "approved": True,
                                "change_reason": "면적"}, headers={H: csrf})
    assert r.status_code == 422
    # a draft with the area rule is still allowed (and cannot be approved later)
    r = sclient.put(POL, json={**BODY, "area_requirement_applies": True, "change_reason": "면적"},
                    headers={H: csrf})
    assert r.status_code == 201
    assert sclient.post(f"{POL}/{r.json()['version']}/approve", headers={H: csrf}).status_code == 422


def test_drafting_roles_unchanged_and_approval_super_admin_only(sclient, as_role):
    csrf = as_role("ADMIN")  # ADMIN may still draft (as before), never approve
    body = {**BODY, "change_reason": "초안"}
    assert sclient.put(POL, json=body, headers={H: csrf}).status_code == 201
    assert sclient.put(POL, json={**body, "approved": True}, headers={H: csrf}).status_code == 403
    for role in ("DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"):
        csrf = as_role(role)
        assert sclient.put(POL, json=body, headers={H: csrf}).status_code == 403
    csrf = as_role("SUPER_ADMIN")
    assert sclient.put(POL, json=body).status_code == 403  # CSRF


def test_listing_is_readable_by_read_only_but_has_no_contact(sclient, as_role):
    csrf = as_role("SUPER_ADMIN")
    sclient.put(POL, json={**BODY, "change_reason": "사유"}, headers={H: csrf})
    as_role("READ_ONLY")
    r = sclient.get(POL)
    assert r.status_code == 200
    item = r.json()["items"][0]
    assert set(item) >= {"change_reason", "created_by_email", "based_on_version"}
    assert not any(k in item for k in ("phone", "contact", "password"))
