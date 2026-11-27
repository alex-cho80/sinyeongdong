import pytest
from sqlalchemy import select

from app.models import (
    AuditLog,
    Building,
    BuildingUnit,
    Owner,
    Ownership,
    OwnershipHistory,
    Parcel,
)
from app.security import crypto
from tests.leaks import has_phone, has_token

H = "X-CSRF-Token"
P = "/api/admin/people"
ZERO = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


@pytest.fixture
def assets(db_session):
    p = Parcel(pnu="1" * 19)
    b = Building(register_id="R-1")
    db_session.add_all([p, b])
    db_session.flush()
    u = BuildingUnit(building_id=b.id, ho="101")
    db_session.add(u)
    db_session.flush()
    return p, b, u


def _owner(sclient, csrf, **kw):
    body = {"kind": "PRIVATE", "display_name": "홍길동", **kw}
    return sclient.post(f"{P}/owners", json=body, headers={H: csrf})


def test_owner_kind_required_and_public_needs_agency(sclient, login_as):
    csrf = login_as()
    r = sclient.post(f"{P}/owners", json={"display_name": "x"}, headers={H: csrf})
    assert r.status_code == 422
    assert _owner(sclient, csrf, kind="PUBLIC").status_code == 422
    r = _owner(sclient, csrf, kind="PUBLIC", agency_id="LH")
    assert r.status_code == 201 and r.json()["agency_id"] == "LH"
    assert _owner(sclient, csrf, kind="BOGUS").status_code == 422


def test_owner_update_public_requires_agency(sclient, login_as):
    csrf = login_as()
    oid = _owner(sclient, csrf).json()["id"]
    r = sclient.put(f"{P}/owners/{oid}", json={"kind": "PUBLIC"}, headers={H: csrf})
    assert r.status_code == 422
    r = sclient.put(
        f"{P}/owners/{oid}", json={"kind": "PUBLIC", "agency_id": "LH"}, headers={H: csrf}
    )
    assert r.status_code == 200 and r.json()["kind"] == "PUBLIC"
    r = sclient.put(f"{P}/owners/{oid}", json={"display_name": None}, headers={H: csrf})
    assert r.status_code == 422


def test_one_owner_on_many_assets_creates_single_owner_row(sclient, login_as, assets, db_session):
    p, b, u = assets
    csrf = login_as()
    oid = _owner(sclient, csrf).json()["id"]
    for t, a in (("LAND", p.id), ("BUILDING", b.id), ("UNIT", u.id)):
        r = sclient.post(
            f"{P}/ownerships",
            json={"owner_id": oid, "asset_type": t, "asset_id": str(a), "verified": True},
            headers={H: csrf},
        )
        assert r.status_code == 201, r.text
        assert r.json()["share_num"] == 1 and r.json()["share_den"] == 1
    assert len(db_session.scalars(select(Owner)).all()) == 1
    assert len(db_session.scalars(select(Ownership)).all()) == 3
    assert len(sclient.get(f"{P}/owners/{oid}").json()["ownerships"]) == 3


def test_ownership_change_writes_history_and_audit(sclient, login_as, assets, db_session):
    p, _, _ = assets
    csrf = login_as()
    oid = _owner(sclient, csrf).json()["id"]
    r = sclient.post(
        f"{P}/ownerships",
        json={"owner_id": oid, "asset_type": "LAND", "asset_id": str(p.id),
              "share_num": 1, "share_den": 2, "verified": False},
        headers={H: csrf},
    )
    own_id = r.json()["id"]
    r = sclient.put(
        f"{P}/ownerships/{own_id}", json={"verified": True, "share_num": 2}, headers={H: csrf}
    )
    assert r.status_code == 200 and r.json()["verified"] is True
    assert sclient.delete(f"{P}/ownerships/{own_id}", headers={H: csrf}).status_code == 204
    hist = db_session.scalars(select(OwnershipHistory)).all()
    assert len(hist) == 3
    assert {(h.before is None, h.after is None) for h in hist} == {
        (True, False), (False, False), (False, True)
    }
    created = next(h for h in hist if h.before is None)
    assert created.after["share_den"] == 2 and created.changed_by is not None
    assert all(str(h.ownership_id) == own_id for h in hist)
    actions = {a.action for a in db_session.scalars(select(AuditLog))}
    assert {"owner.create", "ownership.create", "ownership.update", "ownership.delete"} <= actions
    assert db_session.get(Ownership, own_id) is None


def test_ownership_validation(sclient, login_as, assets):
    p, _, _ = assets
    csrf = login_as()
    oid = _owner(sclient, csrf).json()["id"]
    base = {"owner_id": oid, "asset_type": "LAND", "asset_id": str(p.id), "verified": False}
    r = sclient.post(f"{P}/ownerships", json={**base, "asset_id": ZERO}, headers={H: csrf})
    assert r.status_code == 404
    r = sclient.post(f"{P}/ownerships", json={**base, "asset_type": "BUILDING"}, headers={H: csrf})
    assert r.status_code == 404
    r = sclient.post(f"{P}/ownerships", json={**base, "owner_id": ZERO}, headers={H: csrf})
    assert r.status_code == 404
    r = sclient.post(
        f"{P}/ownerships",
        json={"owner_id": oid, "asset_id": str(p.id), "verified": False},
        headers={H: csrf},
    )
    assert r.status_code == 422
    for num, den in ((3, 2), (1, 0), (-1, 2)):
        r = sclient.post(
            f"{P}/ownerships", json={**base, "share_num": num, "share_den": den}, headers={H: csrf}
        )
        assert r.status_code == 422, (num, den)
    r = sclient.post(f"{P}/ownerships", json={**base, "share_num": 1}, headers={H: csrf})
    assert r.status_code == 422
    assert sclient.delete(f"{P}/ownerships/{ZERO}", headers={H: csrf}).status_code == 404


def test_hook_called_on_ownership_and_owner_mutations(sclient, login_as, assets, monkeypatch):
    from app.services import hooks

    calls = []
    monkeypatch.setattr(hooks, "after_data_change", lambda db: calls.append(1))
    p, _, _ = assets
    csrf = login_as()
    oid = _owner(sclient, csrf).json()["id"]
    assert len(calls) == 1
    r = sclient.post(
        f"{P}/ownerships",
        json={"owner_id": oid, "asset_type": "LAND", "asset_id": str(p.id), "verified": True},
        headers={H: csrf},
    )
    assert len(calls) == 2
    own_id = r.json()["id"]
    sclient.put(f"{P}/ownerships/{own_id}", json={"verified": False}, headers={H: csrf})
    assert len(calls) == 3
    sclient.delete(f"{P}/ownerships/{own_id}", headers={H: csrf})
    assert len(calls) == 4
    sclient.put(f"{P}/owners/{oid}", json={"display_name": "y"}, headers={H: csrf})
    assert len(calls) == 5


@pytest.mark.parametrize("role", ["READ_ONLY", "CONSENT_REVIEWER"])
def test_read_only_role_cannot_mutate(sclient, make_user, full_login, db_session, assets, role):
    p, _, _ = assets
    o = Owner(kind="PRIVATE", display_name="seed")
    db_session.add(o)
    db_session.flush()
    own = Ownership(owner_id=o.id, asset_type="LAND", asset_id=p.id, share_num=1, share_den=1)
    db_session.add(own)
    db_session.flush()
    csrf = full_login(make_user(f"{role.lower()}@example.com", role=role))
    assert sclient.get(f"{P}/owners").status_code == 200
    assert _owner(sclient, csrf).status_code == 403
    r = sclient.put(f"{P}/owners/{o.id}", json={"display_name": "z"}, headers={H: csrf})
    assert r.status_code == 403
    r = sclient.post(
        f"{P}/ownerships",
        json={"owner_id": str(o.id), "asset_type": "LAND", "asset_id": str(p.id), "verified": True},
        headers={H: csrf},
    )
    assert r.status_code == 403
    r = sclient.put(f"{P}/ownerships/{own.id}", json={"verified": True}, headers={H: csrf})
    assert r.status_code == 403
    assert sclient.delete(f"{P}/ownerships/{own.id}", headers={H: csrf}).status_code == 403


def test_owner_contact_encrypted_and_admin_writable(sclient, login_as, db_session):
    csrf = login_as("ADMIN")
    r = _owner(sclient, csrf, contact="010-1234-5678")
    assert r.status_code == 201 and r.json()["contact"] == "010-1234-5678"
    row = db_session.scalars(select(Owner)).one()
    assert row.contact_encrypted and "010" not in row.contact_encrypted
    assert crypto.decrypt(row.contact_encrypted) == "010-1234-5678"
    audits = " ".join(str(a.detail) for a in db_session.scalars(select(AuditLog)))
    assert "010-1234" not in audits and "contact" not in audits.lower()
    r = sclient.put(f"{P}/owners/{row.id}", json={"contact": None}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["contact"] is None
    assert db_session.scalars(select(Owner)).one().contact_encrypted is None


def test_data_entry_cannot_write_contact_but_can_create_owner(sclient, login_as):
    csrf = login_as("DATA_ENTRY")
    assert _owner(sclient, csrf, contact="010-1").status_code == 403
    r = _owner(sclient, csrf)
    assert r.status_code == 201 and "contact" not in r.json()
    r = sclient.put(f"{P}/owners/{r.json()['id']}", json={"contact": "x"}, headers={H: csrf})
    assert r.status_code == 403


@pytest.mark.parametrize("role", ["DATA_ENTRY", "READ_ONLY", "CONSENT_REVIEWER"])
def test_owner_contact_never_returned_to_non_admin_roles(
    sclient, make_user, full_login, db_session, role
):
    o = Owner(kind="PRIVATE", display_name="홍", contact_encrypted=crypto.encrypt("010-9999-0000"))
    db_session.add(o)
    db_session.flush()
    full_login(make_user(f"{role.lower()}@example.com", role=role))
    r = sclient.get(f"{P}/owners/{o.id}")
    assert r.status_code == 200 and "contact" not in r.json()
    assert not has_phone(r.text) and not has_token(r.text, "010-9999-0000")
    lst = sclient.get(f"{P}/owners")
    assert lst.json()["total"] == 1 and "contact" not in lst.json()["items"][0]
    assert "010-9999" not in lst.text


@pytest.mark.parametrize("role", ["ADMIN", "SUPER_ADMIN"])
def test_owner_contact_returned_to_admins(sclient, make_user, full_login, db_session, role):
    o = Owner(kind="PRIVATE", display_name="홍", contact_encrypted=crypto.encrypt("010-9999-0000"))
    db_session.add(o)
    db_session.flush()
    full_login(make_user(f"{role.lower()}@example.com", role=role))
    assert sclient.get(f"{P}/owners/{o.id}").json()["contact"] == "010-9999-0000"
    assert sclient.get(f"{P}/owners").json()["items"][0]["contact"] == "010-9999-0000"


def test_owner_list_q_sort_and_escape(sclient, login_as):
    csrf = login_as()
    _owner(sclient, csrf, display_name="김_철수")
    _owner(sclient, csrf, display_name="김영희")
    assert sclient.get(f"{P}/owners", params={"q": "김_"}).json()["total"] == 1
    assert sclient.get(f"{P}/owners", params={"q": "%"}).json()["total"] == 0
    asc = [i["display_name"] for i in sclient.get(f"{P}/owners?sort=display_name").json()["items"]]
    desc = [i["display_name"] for i in sclient.get(f"{P}/owners?sort=-display_name").json()["items"]]
    assert len(asc) == 2 and asc == desc[::-1]
    assert sclient.get(f"{P}/owners?sort=contact_encrypted").status_code == 422
    assert sclient.get(f"{P}/owners?page_size=500").status_code == 422


def test_duplicate_ownership_returns_409(sclient, login_as, assets, db_session):
    p, _, _ = assets
    csrf = login_as()
    oid = _owner(sclient, csrf).json()["id"]
    body = {"owner_id": oid, "asset_type": "LAND", "asset_id": str(p.id), "verified": True}
    assert sclient.post(f"{P}/ownerships", json=body, headers={H: csrf}).status_code == 201
    r = sclient.post(f"{P}/ownerships", json=body, headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "duplicate ownership"
    assert len(db_session.scalars(select(Ownership)).all()) == 1


def test_duplicate_ownership_blocked_by_db_index(assets, db_session):
    from sqlalchemy.exc import IntegrityError

    p, _, _ = assets
    o = Owner(display_name="중복")
    db_session.add(o)
    db_session.flush()
    for _ in range(2):
        db_session.add(Ownership(owner_id=o.id, asset_type="LAND", asset_id=p.id,
                                 share_num=1, share_den=1))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


# ---- pre-merge fix 1: contact encrypted under another CONNECTION_ENC_KEY ------
def _foreign_token(plain: str) -> str:
    """A contact encrypted under a DIFFERENT key (as after a CONNECTION_ENC_KEY change)."""
    from cryptography.fernet import Fernet

    return Fernet(Fernet.generate_key()).encrypt(plain.encode()).decode()


def test_owner_contact_unreadable_after_key_change_never_500s(
    sclient, make_user, full_login, db_session
):
    token = _foreign_token("010-7777-1234")
    bad = Owner(kind="PRIVATE", display_name="키변경", contact_encrypted=token)
    good = Owner(kind="PRIVATE", display_name="정상", contact_encrypted=crypto.encrypt("010-2222-3333"))
    db_session.add_all([bad, good])
    db_session.flush()
    full_login(make_user("admin@example.com", role="ADMIN"))

    lst = sclient.get(f"{P}/owners")
    assert lst.status_code == 200, lst.text
    by_name = {i["display_name"]: i for i in lst.json()["items"]}
    assert by_name["키변경"]["contact"] is None and by_name["키변경"]["contact_unreadable"] is True
    assert by_name["정상"]["contact"] == "010-2222-3333"
    assert by_name["정상"]["contact_unreadable"] is False
    one = sclient.get(f"{P}/owners/{bad.id}")
    assert one.status_code == 200, one.text
    assert one.json()["contact"] is None and one.json()["contact_unreadable"] is True
    for body in (lst.text, one.text):
        assert token not in body and not has_token(body, "010-7777-1234")

    rows = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "owner.contact_unreadable")
        .order_by(AuditLog.created_at)).all()
    assert len(rows) == 2  # one per request (list page, detail), type + count only
    for a in rows:
        assert token not in str(a.detail) and not has_token(str(a.detail), "010-7777-1234")
        assert a.detail == {"owners": 1}


def test_owner_with_unreadable_contact_can_be_given_a_new_one(sclient, login_as, db_session):
    csrf = login_as()
    o = Owner(kind="PRIVATE", display_name="교체", contact_encrypted=_foreign_token("x"))
    db_session.add(o)
    db_session.flush()
    r = sclient.put(f"{P}/owners/{o.id}", json={"display_name": "교체2"}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["contact_unreadable"] is True
    r = sclient.put(f"{P}/owners/{o.id}", json={"contact": "010-1111-2222"}, headers={H: csrf})
    assert r.status_code == 200
    assert r.json()["contact"] == "010-1111-2222" and r.json()["contact_unreadable"] is False
