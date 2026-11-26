"""Settings support: approve an existing policy draft, structured law_refs, approver email."""
import pytest
from sqlalchemy import select

from app.models import AuditLog, CalculationSnapshot, ConsentPolicy

H = "X-CSRF-Token"
POL = "/api/admin/policies"
BODY = {
    "target_ratio": "0.5", "target_op": "GT", "joint_rep_threshold": "0.75",
    "area_requirement_applies": False,
    "law_refs": [{"law": "테스트법", "article": "제1조", "note": "검토용",
                  "url": "https://example.org/law"}],
}


@pytest.fixture
def as_role(sclient, make_user, full_login):
    def _go(role):
        sclient.cookies.clear()
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


def test_structured_law_refs_and_url_scheme(sclient, as_role):
    csrf = as_role("SUPER_ADMIN")
    r = sclient.put(POL, json=BODY, headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["law_refs"] == BODY["law_refs"]
    for bad in ("javascript:alert(1)", "ftp://x.org/a", "notaurl"):
        refs = [{**BODY["law_refs"][0], "url": bad}]
        assert sclient.put(POL, json={**BODY, "law_refs": refs}, headers={H: csrf}).status_code == 422
    # plain strings (older clients) are still accepted
    r = sclient.put(POL, json={**BODY, "law_refs": ["시행령 제33조"]}, headers={H: csrf})
    assert r.status_code == 201
    assert sclient.put(POL, json={**BODY, "law_refs": [{"article": "x"}]}, headers={H: csrf}).status_code == 422


def test_approve_draft_in_place(sclient, as_role, db_session):
    csrf = as_role("SUPER_ADMIN")
    v = sclient.put(POL, json=BODY, headers={H: csrf}).json()["version"]
    assert sclient.post(f"{POL}/{v}/approve").status_code == 403  # CSRF
    r = sclient.post(f"{POL}/{v}/approve", headers={H: csrf})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["approved"] is True and p["approved_by_email"] == "super_admin@example.com"
    assert p["target_ratio"] == "1/2" and p["target_op"] == "GT"  # I2: exact fraction text
    active = sclient.get(POL).json()["active"]
    assert active["version"] == v and active["provisional"] is False
    assert sclient.post(f"{POL}/{v}/approve", headers={H: csrf}).status_code == 409
    snap = db_session.scalars(
        select(CalculationSnapshot).order_by(CalculationSnapshot.created_at.desc())).first()
    assert snap is not None and snap.policy_version == v
    (a,) = db_session.scalars(select(AuditLog).where(AuditLog.action == "policy.approve")).all()
    assert a.detail == {"version": v}
    items = sclient.get(POL).json()["items"]
    assert items[0]["approved_by_email"] == "super_admin@example.com"


def test_approve_rules(sclient, as_role, db_session):
    csrf = as_role("SUPER_ADMIN")
    no_ratio = sclient.put(POL, json={**BODY, "target_ratio": None}, headers={H: csrf}).json()["version"]
    r = sclient.post(f"{POL}/{no_ratio}/approve", headers={H: csrf})
    assert r.status_code == 422 and r.json()["detail"] == "an approved policy requires target_ratio"
    assert sclient.post(f"{POL}/999/approve", headers={H: csrf}).status_code == 404
    old = sclient.put(POL, json=BODY, headers={H: csrf}).json()["version"]
    new = sclient.put(POL, json=BODY, headers={H: csrf}).json()["version"]
    assert sclient.post(f"{POL}/{new}/approve", headers={H: csrf}).status_code == 200
    r = sclient.post(f"{POL}/{old}/approve", headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "newer policy already approved"
    assert db_session.get(ConsentPolicy, db_session.scalar(
        select(ConsentPolicy.id).where(ConsentPolicy.version == old))).approved is False


@pytest.mark.parametrize("role", ["ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"])
def test_only_super_admin_approves(sclient, as_role, make_user, full_login, role):
    csrf = as_role("SUPER_ADMIN")
    v = sclient.put(POL, json=BODY, headers={H: csrf}).json()["version"]
    csrf = as_role(role)
    assert sclient.post(f"{POL}/{v}/approve", headers={H: csrf}).status_code == 403
