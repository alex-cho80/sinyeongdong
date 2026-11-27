"""B1/B2: consent and ownership change history (read roles; emails, never contact)."""
import pytest
from sqlalchemy import select

from app.engine.types import OwnerKind
from app.models import (
    AssetType,
    Building,
    BuildingUnit,
    ConsentHistory,
    HousingType,
    Owner,
    Parcel,
    VoterUnitRow,
)
from app.security import crypto

H = "X-CSRF-Token"
CH = "/api/admin/history/consents"
OH = "/api/admin/history/ownerships"
NAME = "김비밀소유자"
CONTACT = "010-7777-6666"
READ_ROLES = ("SUPER_ADMIN", "ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY")


@pytest.fixture
def users(make_user):
    return {r: make_user(f"{r.lower()}@example.com", role=r) for r in READ_ROLES}


@pytest.fixture
def as_role(sclient, users, full_login):
    def _go(role):
        sclient.cookies.clear()
        return full_login(users[role])

    return _go


@pytest.fixture
def world(sclient, db_session, as_role):
    """Owner with one LAND and one UNIT ownership created through the API."""
    p = Parcel(pnu="1" * 19, address="신영동 1-1")
    b = Building(register_id="R-1", name="신영빌라", housing_type=HousingType.MULTI_UNIT)
    db_session.add_all([p, b])
    db_session.flush()
    u = BuildingUnit(building_id=b.id, dong="A", ho="101")
    db_session.add(u)
    o = Owner(kind=OwnerKind.PRIVATE, display_name=NAME, contact_encrypted=crypto.encrypt(CONTACT))
    db_session.add(o)
    db_session.flush()
    csrf = as_role("DATA_ENTRY")
    ids = []
    for t, a in (("LAND", p.id), ("UNIT", u.id)):
        r = sclient.post("/api/admin/people/ownerships", headers={H: csrf}, json={
            "owner_id": str(o.id), "asset_type": t, "asset_id": str(a), "verified": True})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    r = sclient.put(f"/api/admin/people/ownerships/{ids[0]}", headers={H: csrf},
                    json={"share_num": 1, "share_den": 2})
    assert r.status_code == 200, r.text
    assert sclient.delete(f"/api/admin/people/ownerships/{ids[1]}", headers={H: csrf}).status_code == 204
    vid = db_session.scalars(
        select(VoterUnitRow.voter_id).where(VoterUnitRow.active.is_(True))).one()
    url = f"/api/admin/consents/owners/{o.id}"  # (0012) consent is per owner
    csrf = as_role("ADMIN")
    r = sclient.put(url, headers={H: csrf}, json={
        "intent": "AGREE", "document_submitted": True, "version": 1, "note": NAME})
    assert r.status_code == 200, r.text
    csrf = as_role("SUPER_ADMIN")
    r = sclient.put(url, headers={H: csrf},
                    json={"document_verified": True, "version": 2})
    assert r.status_code == 200, r.text
    # changing the intent voids the verification automatically
    r = sclient.put(url, headers={H: csrf},
                    json={"intent": "DISAGREE", "version": 3})
    assert r.status_code == 200, r.text
    return dict(p=p, b=b, u=u, o=o, vid=vid, ownerships=ids)


def test_history_requires_login(sclient):
    assert sclient.get(CH).status_code == 401
    assert sclient.get(OH).status_code == 401


@pytest.mark.parametrize("role", READ_ROLES)
def test_all_read_roles_may_read_history(sclient, as_role, world, role):
    as_role(role)
    assert sclient.get(CH).status_code == 200
    assert sclient.get(OH).status_code == 200


def test_consent_history_rows_diffs_and_emails(sclient, as_role, world):
    as_role("READ_ONLY")
    r = sclient.get(CH)
    assert r.status_code == 200, r.text
    d = r.json()
    items = d["items"]
    assert d["total"] == len(items) == 3
    newest = items[0]  # changed_at desc
    assert newest["owner_id"] == str(world["o"].id) and newest["voter_id"] is None
    assert newest["changed_by"] == "super_admin@example.com"
    assert newest["before"]["intent"] == "AGREE" and newest["after"]["intent"] == "DISAGREE"
    assert newest["before"]["document_verified"] is True
    assert newest["after"]["document_verified"] is False
    assert newest["verification_reset"] is True
    assert set(newest["after"]) == {
        "intent", "document_submitted", "document_verified", "confirmed_on", "method", "version"}
    oldest = items[-1]
    assert oldest["changed_by"] == "admin@example.com"
    assert oldest["before"]["intent"] == "UNKNOWN" and oldest["verification_reset"] is False
    assert items[1]["verification_reset"] is False
    assert [i["changed_at"] for i in items] == sorted((i["changed_at"] for i in items), reverse=True)


def test_consent_history_never_contains_names_contact_or_uuid_actor(
    sclient, as_role, world, users
):
    as_role("SUPER_ADMIN")
    text = sclient.get(CH).text
    assert NAME not in text and CONTACT not in text  # note field is never returned
    for u in users.values():
        assert str(u.id) not in text


def test_consent_history_filters_and_paging(sclient, as_role, world):
    as_role("ADMIN")
    assert sclient.get(CH, params={"intent": "DISAGREE"}).json()["total"] == 1
    assert sclient.get(CH, params={"intent": "AGREE"}).json()["total"] == 2
    assert sclient.get(CH, params={"changed_by": "ADMIN@example.com"}).json()["total"] == 1
    assert sclient.get(CH, params={"changed_by": "nobody@example.com"}).json()["total"] == 0
    assert sclient.get(CH, params={"owner_id": str(world["o"].id)}).json()["total"] == 3
    assert sclient.get(CH, params={"voter_id": world["vid"]}).json()["total"] == 0  # per owner now
    assert sclient.get(CH, params={"voter_id": "nope"}).json()["total"] == 0
    assert sclient.get(CH, params={"owner_id": "not-a-uuid"}).status_code == 422
    assert sclient.get(CH, params={"date_from": "2000-01-01", "date_to": "2000-01-02"}).json()["total"] == 0
    assert sclient.get(CH, params={"date_from": "2000-01-01"}).json()["total"] == 3
    p1 = sclient.get(CH, params={"page": 1, "page_size": 2}).json()
    p2 = sclient.get(CH, params={"page": 2, "page_size": 2}).json()
    assert p1["total"] == 3 and len(p1["items"]) == 2 and len(p2["items"]) == 1
    assert {i["id"] for i in p1["items"]}.isdisjoint({i["id"] for i in p2["items"]})
    assert sclient.get(CH, params={"intent": "BOGUS"}).status_code == 422
    assert sclient.get(CH, params={"page_size": 500}).status_code == 422


def test_deactivating_the_unit_keeps_the_owner_history(sclient, as_role, world, db_session):
    """(0012) deleting the last ownership deactivates the unit; the consent and its history stay
    with the OWNER (no superseded row: nothing has to be re-entered)."""
    csrf = as_role("ADMIN")
    r = sclient.delete(f"/api/admin/people/ownerships/{world['ownerships'][0]}", headers={H: csrf})
    assert r.status_code == 204
    rows = sclient.get(CH, params={"owner_id": str(world["o"].id)}).json()["items"]
    assert len(rows) == 3 and all(r["superseded"] is False for r in rows)
    assert db_session.scalars(select(ConsentHistory)).all()


def test_ownership_history_actions_and_labels(sclient, as_role, world):
    as_role("CONSENT_REVIEWER")
    d = sclient.get(OH).json()
    assert d["total"] == 4
    actions = [i["action"] for i in d["items"]]
    assert sorted(actions) == ["create", "create", "delete", "update"]
    upd = next(i for i in d["items"] if i["action"] == "update")
    assert upd["changed_by"] == "data_entry@example.com"
    assert upd["before"]["share"] == "1/1" and upd["after"]["share"] == "1/2"
    assert upd["after"]["asset_type"] == "LAND" and "1111111111111111111" in upd["after"]["asset_label"]
    assert upd["owner_display_name"] == NAME
    dele = next(i for i in d["items"] if i["action"] == "delete")
    assert dele["after"] is None and dele["before"]["asset_label"] == "신영빌라 (R-1) A동 101호"
    text = sclient.get(OH).text
    assert CONTACT not in text and "contact" not in text


def test_ownership_history_filters(sclient, as_role, world):
    as_role("READ_ONLY")
    assert sclient.get(OH, params={"asset_type": "UNIT"}).json()["total"] == 2
    assert sclient.get(OH, params={"owner_id": str(world["o"].id)}).json()["total"] == 4
    zero = "00000000-0000-0000-0000-000000000000"
    assert sclient.get(OH, params={"owner_id": zero}).json()["total"] == 0
    assert sclient.get(OH, params={"date_to": "2000-01-01"}).json()["total"] == 0
    assert sclient.get(OH, params={"asset_type": "X"}).status_code == 422
    assert len(sclient.get(OH, params={"page_size": 1}).json()["items"]) == 1
