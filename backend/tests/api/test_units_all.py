"""(F) GET /api/admin/assets/units: every 호 across buildings (paged, sortable, filterable) with the
same row shape as the per-building list (owners without contact, the consent row), plus its
building's label fields and counts. Read roles only; never creates owners."""
import pytest
from sqlalchemy import func, select

from app.models import AssetType, Owner
from app.security import crypto
from tests import factories as f
from tests.leaks import has_phone, has_token, json_keys, text_of

H = "X-CSRF-Token"
URL = "/api/admin/assets/units"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-ua@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def world(db_session):
    p1 = f.parcel(db_session, "1111018600102140039", address="서울특별시 종로구 신영동 214-39")
    p2 = f.parcel(db_session, "1111018600102140040", address="서울특별시 종로구 신영동 214-40")
    f.official_list(db_session, p1, p2)
    a = f.building(db_session, "R-A", p1, name="가빌라")
    b = f.building(db_session, "R-B", p2)  # no name: labelled by its lot
    ua = [f.unit(db_session, a, ho, dong="가") for ho in ("101", "102")]
    ub = [f.unit(db_session, b, ho) for ho in ("201", "202", "203")]
    o = f.owner(db_session, "김소유", contact_encrypted=crypto.encrypt("010-1234-5678"))
    f.own(db_session, o, AssetType.UNIT, ua[0])
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    return a, b, ua, ub


def _get(sclient, **params):
    r = sclient.get(URL, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_lists_every_unit_across_buildings_with_building_label_and_counts(sclient, login_as, world, db_session):
    a, b, ua, _ub = world
    login_as("READ_ONLY")
    n0 = db_session.scalar(select(func.count()).select_from(Owner))
    body = _get(sclient)
    assert body["total"] == 5 and len(body["items"]) == 5
    assert body["summary"] == {"units": 5, "owner_missing": 4, "agree": 0}
    row = next(i for i in body["items"] if i["id"] == str(ua[0].id))
    assert (row["building_id"], row["building_name"], row["building_register_id"]) == (str(a.id), "가빌라", "R-A")
    assert row["owners"][0]["display_name"] == "김소유" and row["consent"]["result"] == "UNKNOWN"
    nameless = next(i for i in body["items"] if i["building_id"] == str(b.id))
    assert nameless["building_name"] is None and nameless["building_parcel_address"].endswith("214-40")
    # no contact leaked: no such key anywhere, and neither the value nor any phone shape in the text
    assert "contact" not in json_keys(body)
    assert not has_phone(text_of(body)) and not has_token(text_of(body), "010-1234-5678")
    assert db_session.scalar(select(func.count()).select_from(Owner)) == n0


def test_filters_paging_and_sorting(sclient, login_as, world):
    a, b, ua, ub = world
    csrf = login_as()
    assert _get(sclient, owner="none")["total"] == 4
    assigned = _get(sclient, owner="assigned")
    assert [i["id"] for i in assigned["items"]] == [str(ua[0].id)]
    only_b = _get(sclient, building_id=str(b.id))
    assert only_b["total"] == 3 and only_b["summary"] == {"units": 3, "owner_missing": 3, "agree": 0}
    page = _get(sclient, sort="ho", page_size=2, page=2)
    assert [i["ho"] for i in page["items"]] == ["201", "202"] and page["total"] == 5
    desc = _get(sclient, sort="-building", page_size=1)
    assert desc["items"][0]["building_id"] == str(b.id)  # R-B after R-A by register id
    assert _get(sclient, q="203")["total"] == 1
    # consent filter: set 동의 on the owned unit
    (m,) = assigned["items"][0]["consent"]["members"]  # (0012) per-owner consent
    r = sclient.put(f"/api/admin/consents/owners/{m['owner_id']}",
                    json={"intent": "AGREE", "version": m["version"]}, headers={H: csrf})
    assert r.status_code == 200, r.text
    agree = _get(sclient, intent="AGREE")
    assert [i["id"] for i in agree["items"]] == [str(ua[0].id)] and agree["summary"]["agree"] == 1
    assert _get(sclient, intent="NONE")["total"] == 4  # no consent target (no owner)
    assert _get(sclient, intent="UNKNOWN")["total"] == 0


@pytest.mark.parametrize("params", [{"sort": "nope"}, {"owner": "maybe"}, {"intent": "YES"}, {"page_size": 201}])
def test_bad_params_are_422(sclient, login_as, world, params):
    login_as()
    assert sclient.get(URL, params=params).status_code == 422


def test_requires_login(sclient):
    assert sclient.get(URL).status_code == 401
