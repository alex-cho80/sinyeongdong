import pytest
from sqlalchemy import select

from app.models import AuditLog, Building, BuildingParcel, HousingType, Parcel, Source

H = "X-CSRF-Token"
ASSETS = "/api/admin/assets"
UNCONF = "/api/admin/housing/unconfirmed"
ZERO = "00000000-0000-0000-0000-000000000000"
ACTION = "building.housing_type.confirm"


def put_url(bid):
    return f"/api/admin/buildings/{bid}/housing-type"


@pytest.fixture(autouse=True)
def _reset_cache():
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


_seq = [0]


def mk(db, n=1, etc="다가구주택", main="단독주택", htype=HousingType.UNCLASSIFIED, **kw):
    out = []
    for _ in range(n):
        _seq[0] += 1
        b = Building(register_id=f"H-{_seq[0]}", main_use_name=main, etc_use_text=etc,
                     housing_type=htype, source=Source.IMPORT,
                     housing_type_suggested="MULTI_HOUSEHOLD", **kw)
        db.add(b)
        out.append(b)
    db.flush()
    return out


def public_by(client):
    from app.api.public import reset_public_cache

    reset_public_cache()
    r = client.get("/api/public/summary")
    assert r.status_code == 200, r.text
    return {b["type"]: b["count"] for b in r.json()["by_housing_type"]}


def test_unconfirmed_building_not_counted_in_public_type_stats(sclient, db_session):
    mk(db_session, 6)
    assert public_by(sclient) == {"미분류": 6}


def test_confirm_sets_type_actor_and_updates_public_summary(sclient, login_as, db_session):
    bs = mk(db_session, 6)
    csrf = login_as("ADMIN")
    assert public_by(sclient) == {"미분류": 6}
    for b in bs[:5]:
        r = sclient.put(put_url(b.id), json={"housing_type": "MULTI_HOUSEHOLD", "note": "확인"},
                        headers={H: csrf})
        assert r.status_code == 200, r.text
    body = r.json()
    assert body["housing_type"] == "MULTI_HOUSEHOLD"
    assert not any("owner" in k or "contact" in k for k in body)
    db_session.refresh(bs[0])
    assert bs[0].housing_type == HousingType.MULTI_HOUSEHOLD
    assert bs[0].housing_type_confirmed_by is not None
    assert bs[0].housing_type_confirmed_at is not None
    by = public_by(sclient)
    assert by["다가구"] == 5
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == ACTION)).all()
    assert len(a) == 5
    d = a[0].detail
    assert d["before"] == "UNCLASSIFIED" and d["after"] == "MULTI_HOUSEHOLD" and d["note"] == "확인"


def test_note_truncated_in_audit(sclient, login_as, db_session):
    (b,) = mk(db_session)
    csrf = login_as()
    r = sclient.put(put_url(b.id), json={"housing_type": "APARTMENT", "note": "가" * 500},
                    headers={H: csrf})
    assert r.status_code == 200
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == ACTION)).one()
    assert len(a.detail["note"]) == 200 and a.detail["note_length"] == 500


@pytest.mark.parametrize("role,code", [
    ("ADMIN", 200), ("SUPER_ADMIN", 200), ("DATA_ENTRY", 403),
    ("CONSENT_REVIEWER", 403), ("READ_ONLY", 403)])
def test_confirm_requires_admin_role(sclient, login_as, db_session, role, code):
    (b,) = mk(db_session)
    csrf = login_as(role)
    r = sclient.put(put_url(b.id), json={"housing_type": "APARTMENT"}, headers={H: csrf})
    assert r.status_code == code
    if code == 403:
        db_session.refresh(b)
        assert b.housing_type == HousingType.UNCLASSIFIED


def test_unconfirm_clears_actor(sclient, login_as, db_session):
    (b,) = mk(db_session)
    csrf = login_as()
    sclient.put(put_url(b.id), json={"housing_type": "APARTMENT"}, headers={H: csrf})
    db_session.refresh(b)
    assert b.housing_type_confirmed_by is not None
    r = sclient.put(put_url(b.id), json={"housing_type": "UNCLASSIFIED"}, headers={H: csrf})
    assert r.status_code == 200
    db_session.refresh(b)
    assert b.housing_type == HousingType.UNCLASSIFIED
    assert b.housing_type_confirmed_by is None and b.housing_type_confirmed_at is None


def test_invalid_enum_422_without_echo(sclient, login_as, db_session):
    (b,) = mk(db_session)
    csrf = login_as()
    r = sclient.put(put_url(b.id), json={"housing_type": "SECRETVALUE"}, headers={H: csrf})
    assert r.status_code == 422 and "SECRETVALUE" not in r.text
    assert sclient.put(put_url(ZERO), json={"housing_type": "APARTMENT"},
                       headers={H: csrf}).status_code == 404


def test_confirm_is_atomic_when_recalculate_fails(sclient, login_as, db_session, monkeypatch):
    (b,) = mk(db_session)
    bid = b.id
    csrf = login_as()

    def boom(db, *a, **k):
        raise RuntimeError("fail")

    monkeypatch.setattr("app.services.consent_service.recalculate", boom)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as c2:
        c2.cookies.update(sclient.cookies)
        r = c2.put(put_url(bid), json={"housing_type": "APARTMENT"}, headers={H: csrf})
    assert r.status_code == 500
    db_session.expire_all()
    b = db_session.get(Building, bid)
    assert b.housing_type == HousingType.UNCLASSIFIED and b.housing_type_confirmed_by is None
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == ACTION)).all() == []


def test_recalculate_called_once(sclient, login_as, db_session, monkeypatch):
    (b,) = mk(db_session)
    csrf = login_as()
    calls = []
    monkeypatch.setattr("app.services.consent_service.recalculate", lambda db, *a, **k: calls.append(1))
    r = sclient.put(put_url(b.id), json={"housing_type": "APARTMENT"}, headers={H: csrf})
    assert r.status_code == 200 and calls == [1]


def test_resync_style_reapply_keeps_confirmed(sclient, login_as, db_session):
    from app.domain.housing import apply_suggestion, suggest_for_building

    (b,) = mk(db_session)
    csrf = login_as()
    sclient.put(put_url(b.id), json={"housing_type": "APARTMENT"}, headers={H: csrf})
    db_session.refresh(b)
    b.etc_use_text = "다세대주택"
    s, villa = suggest_for_building(b)
    apply_suggestion(b, s, villa)
    db_session.flush()
    assert b.housing_type == HousingType.APARTMENT
    assert b.housing_type_suggested == "MULTI_UNIT"
    assert b.housing_type_confirmed_by is not None


def test_unconfirmed_list_roles_and_content(sclient, login_as, db_session):
    p = Parcel(pnu="1" * 19, source=Source.IMPORT)
    db_session.add(p)
    (b,) = mk(db_session, floors=3, household_count=7)
    from datetime import UTC, datetime

    (conf,) = mk(db_session, etc="아파트", htype=HousingType.APARTMENT)
    conf.housing_type_confirmed_at = datetime.now(UTC)
    db_session.flush()
    db_session.add(BuildingParcel(building_id=b.id, parcel_id=p.id))
    db_session.flush()
    login_as("READ_ONLY")
    r = sclient.get(UNCONF)
    assert r.status_code == 200
    d = r.json()
    assert d["total"] == 1
    it = d["items"][0]
    assert it["id"] == str(b.id) and it["pnus"] == ["1" * 19]
    assert it["suggested_type"] == "MULTI_HOUSEHOLD" and it["floors"] == 3
    assert it["household_count"] == 7 and "warnings" in it and "basis" in it
    assert "name_hint_villa" in it
    assert not any("owner" in k for k in it)


def test_unconfirmed_list_requires_login(sclient):
    assert sclient.get(UNCONF).status_code in (401, 403)


def test_admin_create_and_update_populate_suggestion(sclient, login_as):
    csrf = login_as()
    r = sclient.post(f"{ASSETS}/buildings",
                     json={"register_id": "NEW-1", "name": "행복빌라", "main_use_name": "단독주택",
                           "etc_use_text": "다가구주택", "floors": 5},
                     headers={H: csrf})
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    assert r.json()["housing_type"] == "UNCLASSIFIED" and r.json()["name_hint_villa"] is True
    it = next(i for i in sclient.get(UNCONF).json()["items"] if i["id"] == bid)
    assert it["suggested_type"] == "MULTI_HOUSEHOLD"
    assert "MULTI_HOUSEHOLD_EXCEEDS_LIMITS" in it["warnings"]
    r = sclient.put(f"{ASSETS}/buildings/{bid}", json={"etc_use_text": "다세대주택", "name": "ABC"},
                    headers={H: csrf})
    assert r.status_code == 200
    it = next(i for i in sclient.get(UNCONF).json()["items"] if i["id"] == bid)
    assert it["suggested_type"] == "MULTI_UNIT" and it["name_hint_villa"] is False


def test_building_update_still_rejects_housing_type(sclient, login_as):
    csrf = login_as()
    bid = sclient.post(f"{ASSETS}/buildings", json={"register_id": "NEW-2"},
                       headers={H: csrf}).json()["id"]
    for f in ("housing_type", "housing_type_suggested", "housing_type_confirmed_by"):
        r = sclient.put(f"{ASSETS}/buildings/{bid}", json={f: "APARTMENT"}, headers={H: csrf})
        assert r.status_code == 422
