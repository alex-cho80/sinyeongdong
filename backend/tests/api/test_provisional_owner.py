"""(G) Provisional owner (임시 소유자) from 세대 동의 입력 — Ruling: the user decided that on
세대 및 전유부 관리 the 동의 select must work without an owner. Counting stays owner-based, so an
EXPLICIT, user-initiated provisional owner (is_provisional, migration 0011) is created for that one
호 (UNIT ownership verified=False), never in bulk by itself and never automatically.

- POST /api/admin/assets/units/{unit_id}/provisional-owner: the intent-entry roles (ADMIN,
  DATA_ENTRY, SUPER_ADMIN — as the consent PUT), CSRF, audited
  (ids only), 409 when the 호 already has an owner, returns the consent row of the new voter unit
- POST /api/admin/assets/units/provisional-owners: ADMIN/SUPER_ADMIN, explicit list of 호
- 이름 확정: PUT owner {display_name, is_provisional: false} keeps the owner id -> same voter_id
- POST /api/admin/assets/units/{unit_id}/replace-provisional-owner: a real owner replaces it;
  the voter_id changes, so the consent must be re-entered (reported, never carried over)
- a provisional owner never makes a rate OFFICIAL (its ownership is unverified)
"""
import pytest
from sqlalchemy import func, select

from app.engine.types import Intent
from app.models import AssetType, AuditLog, Owner, Ownership, VoterUnitRow
from app.services import consent_service as svc
from tests import factories as f

H = "X-CSRF-Token"
A = "/api/admin/assets"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-pv@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def world(db_session):
    p = f.parcel(db_session, "1111018600102140039", address="서울특별시 종로구 신영동 214-39")
    q = f.parcel(db_session, "1111018600102140040", address="서울특별시 종로구 신영동 214-40")
    f.official_list(db_session, p, q)
    named = f.building(db_session, "R-PV", p, name="가빌라")
    nameless = f.building(db_session, "R-PN", q)
    u1 = f.unit(db_session, named, "101", dong="가")
    u2 = f.unit(db_session, named, "102", dong="가")
    u3 = f.unit(db_session, nameless, "201")
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    return named, nameless, u1, u2, u3


def _make(sclient, csrf, unit):
    return sclient.post(f"{A}/units/{unit.id}/provisional-owner", headers={H: csrf})


def _owners_of(db, unit):
    return db.scalars(select(Owner).join(Ownership, Ownership.owner_id == Owner.id)
                      .where(Ownership.asset_type == AssetType.UNIT, Ownership.asset_id == unit.id)).all()


def test_creates_a_named_provisional_owner_and_returns_the_consent_row(sclient, login_as, world, db_session):
    _n, _nl, u1, _u2, _u3 = world
    csrf = login_as("DATA_ENTRY")  # an intent-entry role
    r = _make(sclient, csrf, u1)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["display_name"] == "가빌라 가동 101호 소유자(미확인)"
    c = body["consent"]
    assert c["voter_id"].startswith("B-") and c["result"] == "UNKNOWN" and c["owner_count"] == 1
    (o,) = _owners_of(db_session, u1)
    assert o.is_provisional is True and o.kind.value == "PRIVATE" and o.contact_encrypted is None
    owns = db_session.scalars(select(Ownership).where(Ownership.owner_id == o.id)).all()
    # (0012) the 호 + an unverified 대지권 share of the building's lot
    assert {(x.asset_type, x.verified) for x in owns} == {(AssetType.UNIT, False), (AssetType.LAND, False)}
    # the same user action then saves the consent of the new owner (per-owner PUT)
    (m,) = c["members"]
    r = sclient.put(f"/api/admin/consents/owners/{m['owner_id']}",
                    json={"intent": "AGREE", "version": m["version"]}, headers={H: csrf})
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert s["building_rate"]["intent_agree"] == 1
    # (0013) the 대지권 sits on a building lot: kept (unverified) but no 토지 동의율 input by default
    assert s["land_rate"]["intent_agree"] == 0 and s["land_rate"]["denominator"] == 0
    a = db_session.scalar(select(AuditLog).where(AuditLog.action == "owner.create_provisional"))
    assert a.detail == {"unit_id": str(u1.id), "owner_id": str(o.id), "lots_added": 1,
                        "origin": "provisional (created from 세대 동의 입력)"}
    assert "가빌라" not in str(a.detail)  # ids only


def test_nameless_building_uses_the_lot_and_units_list_flags_it(sclient, login_as, world):
    _n, nameless, _u1, _u2, u3 = world
    csrf = login_as()
    assert _make(sclient, csrf, u3).json()["display_name"] == "신영동 214-40 201호 소유자(미확인)"
    (row,) = sclient.get(f"{A}/buildings/{nameless.id}/units").json()["items"]
    assert row["owners"][0]["is_provisional"] is True


def test_rbac_csrf_and_409_when_the_unit_already_has_an_owner(sclient, login_as, world, db_session):
    _n, _nl, u1, u2, _u3 = world
    for role in ("READ_ONLY", "CONSENT_REVIEWER"):  # the reviewer verifies documents, never enters intent
        csrf = login_as(role)
        assert _make(sclient, csrf, u1).status_code == 403
    csrf = login_as("DATA_ENTRY")
    assert sclient.post(f"{A}/units/{u1.id}/provisional-owner").status_code == 403  # CSRF
    assert _make(sclient, csrf, u1).status_code == 201
    r = _make(sclient, csrf, u1)
    assert r.status_code == 409 and r.json()["detail"] == "unit_has_owner"  # idempotent: no second owner
    real = f.owner(db_session, "김실명")
    f.own(db_session, real, AssetType.UNIT, u2)
    db_session.commit()
    assert _make(sclient, csrf, u2).status_code == 409
    assert sclient.post(f"{A}/units/00000000-0000-0000-0000-000000000000/provisional-owner",
                        headers={H: csrf}).status_code == 404


def test_one_voter_unit_per_provisional_owner_documented_limitation(sclient, login_as, world, db_session):
    """Two 호 of what may in reality be ONE person get two provisional owners and therefore two
    voter units until the names are confirmed and merged by a person (documented in docs/09)."""
    _n, _nl, u1, u2, _u3 = world
    csrf = login_as()
    v1 = _make(sclient, csrf, u1).json()["consent"]["voter_id"]
    v2 = _make(sclient, csrf, u2).json()["consent"]["voter_id"]
    assert v1 != v2
    rows = db_session.scalars(select(VoterUnitRow).where(VoterUnitRow.voter_id.in_([v1, v2]))).all()
    assert all(r.active for r in rows) and len(rows) == 2


def test_confirming_the_name_keeps_the_voter_unit_and_its_consent(sclient, login_as, world, db_session):
    _n, _nl, u1, _u2, _u3 = world
    csrf = login_as()
    body = _make(sclient, csrf, u1).json()
    c = body["consent"]
    sclient.put(f"/api/admin/consents/owners/{body['owner_id']}", json={"intent": "AGREE", "version": 1}, headers={H: csrf})
    r = sclient.put(f"/api/admin/people/owners/{body['owner_id']}",
                    json={"display_name": "김확정", "is_provisional": False}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["is_provisional"] is False and r.json()["display_name"] == "김확정"
    row = next(i for i in sclient.get("/api/admin/consents").json()["items"] if i["voter_id"] == c["voter_id"])
    assert row["result"] == "AGREE" and row["active"] is True  # same owner: nothing re-entered
    r = sclient.put(f"/api/admin/people/owners/{body['owner_id']}", json={"is_provisional": True}, headers={H: csrf})
    assert r.status_code == 422  # an owner never becomes provisional again by hand


def test_replacing_by_a_real_owner_recreates_the_consent_target(sclient, login_as, world, db_session):
    _n, _nl, u1, _u2, _u3 = world
    csrf = login_as()
    body = _make(sclient, csrf, u1).json()
    old = body["consent"]
    sclient.put(f"/api/admin/consents/owners/{body['owner_id']}", json={"intent": "AGREE", "version": 1}, headers={H: csrf})
    real = sclient.post("/api/admin/people/owners", json={"kind": "PRIVATE", "display_name": "김실명"}, headers={H: csrf}).json()
    r = sclient.post(f"{A}/units/{u1.id}/replace-provisional-owner",
                     json={"owner_id": real["id"], "verified": False}, headers={H: csrf})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["old_owner_id"] == body["owner_id"] and out["consent_reentry_required"] is True
    assert out["consent"]["voter_id"] != old["voter_id"] and out["consent"]["result"] == "UNKNOWN"
    assert [o.display_name for o in _owners_of(db_session, u1)] == ["김실명"]
    assert db_session.get(Owner, __import__("uuid").UUID(body["owner_id"])) is None  # stand-in removed
    # the 대지권 share moved too (unverified); the stand-in's consent is closed in the history
    lands = db_session.scalars(select(Ownership).where(Ownership.owner_id == real["id"],
                                                       Ownership.asset_type == AssetType.LAND)).all()
    assert len(lands) == 1 and lands[0].verified is False
    from app.models import ConsentHistory
    last = db_session.scalars(select(ConsentHistory).where(ConsentHistory.owner_id == body["owner_id"])
                              .order_by(ConsentHistory.created_at.desc(), ConsentHistory.id.desc())).first()
    assert last.after["removed"] is True and last.after["intent"] == "AGREE"
    # only a 호 whose sole owner is provisional can be replaced this way
    r = sclient.post(f"{A}/units/{u1.id}/replace-provisional-owner", json={"owner_id": real["id"], "verified": False},
                     headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "no_provisional_owner"


def test_bulk_is_admin_only_and_skips_owned_units(sclient, login_as, world, db_session):
    _n, _nl, u1, u2, u3 = world
    real = f.owner(db_session, "김실명")
    f.own(db_session, real, AssetType.UNIT, u2)
    db_session.commit()
    url = f"{A}/units/provisional-owners"
    csrf = login_as("DATA_ENTRY")
    assert sclient.post(url, json={"unit_ids": [str(u1.id)]}, headers={H: csrf}).status_code == 403
    csrf = login_as("ADMIN")
    r = sclient.post(url, json={"unit_ids": [str(u1.id), str(u2.id), str(u3.id)]}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json() == {"created": 2, "skipped": 1}
    assert db_session.scalar(select(func.count()).select_from(Owner).where(Owner.is_provisional.is_(True))) == 2
    assert sclient.post(url, json={"unit_ids": []}, headers={H: csrf}).status_code == 422
    assert sclient.post(url, json={"unit_ids": [str(u1.id)] * 201}, headers={H: csrf}).status_code == 422


def test_owner_list_filter_validation_warning_and_dashboard_counter(sclient, login_as, world, db_session):
    _n, _nl, u1, _u2, _u3 = world
    csrf = login_as()
    _make(sclient, csrf, u1)
    f.owner(db_session, "김실명")
    db_session.commit()
    items = sclient.get("/api/admin/people/owners?provisional=true").json()["items"]
    assert [i["is_provisional"] for i in items] == [True]
    assert all(not i["is_provisional"] for i in sclient.get("/api/admin/people/owners?provisional=false").json()["items"])
    s = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}["provisional_owners"]
    assert s["severity"] == "warning" and s["count"] == 1
    assert sclient.get("/api/admin/dashboard").json()["provisional_owners"] == 1


def test_a_provisional_owner_never_makes_a_rate_official(db_session):
    o = f.owner(db_session, "갑")
    p = f.parcel(db_session, "3" * 19, o)
    b = f.building(db_session, "R-OF", p)
    u = f.unit(db_session, b, "301")
    f.own(db_session, o, AssetType.UNIT, u)
    f.official_list(db_session, p)
    f.approve_policy_land(db_session, target=(1, 2), land=(1, 2))
    svc.rebuild_voter_units(db_session)
    f.agree_all_verified(db_session)
    assert svc.recalculate(db_session).result["provisional"] is False  # official-capable world
    u2 = f.unit(db_session, b, "302")
    stand_in = f.owner(db_session, "가빌라 302호 소유자(미확인)", is_provisional=True)
    f.own(db_session, stand_in, AssetType.UNIT, u2, verified=False)
    svc.rebuild_voter_units(db_session)
    f.agree_all_verified(db_session)  # even if every unit (stand-in included) says AGREE + verified doc
    r = svc.recalculate(db_session).result
    assert r["provisional"] is True
    assert r["building_rate"]["official_rate"] is None and r["land_rate"]["official_rate"] is None
    assert Intent.AGREE  # (imported for the narrative)


def test_provisional_name_never_doubles_a_suffix_with_real_register_values(sclient, login_as, world, db_session):
    named, _nl, _u1, _u2, _u3 = world
    real = f.unit(db_session, named, "2층302호", dong="다동")  # 건축HUB values carry the suffix
    plain = f.unit(db_session, named, "302", dong="1")
    db_session.commit()
    csrf = login_as()
    assert _make(sclient, csrf, real).json()["display_name"] == "가빌라 다동 2층302호 소유자(미확인)"
    assert _make(sclient, csrf, plain).json()["display_name"] == "가빌라 1동 302호 소유자(미확인)"
    names = [o.display_name for o in db_session.scalars(select(Owner)).all()]
    assert not any("호호" in n or "동동" in n for n in names)
