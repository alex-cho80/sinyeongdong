import uuid
import pytest

H = "X-CSRF-Token"
PNU = "1168010100100010000"
BASE = "/api/admin/assets"
ZERO = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        u = make_user(f"{role.lower()}@example.com", role=role)
        return full_login(u)

    return _go


def _parcel(sclient, csrf, pnu=PNU, **kw):
    return sclient.post(f"{BASE}/parcels", json={"pnu": pnu, **kw}, headers={H: csrf})


def test_create_parcel_requires_valid_pnu(sclient, login_as):
    csrf = login_as()
    assert _parcel(sclient, csrf, pnu="123").status_code == 422
    assert _parcel(sclient, csrf, pnu="1" * 18 + "a").status_code == 422
    assert _parcel(sclient, csrf, pnu="1" * 20).status_code == 422
    r = _parcel(sclient, csrf, address="서울 강남", area_m2="123.45")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["pnu"] == PNU and body["source"] == "MANUAL" and "id" in body


def test_validation_error_does_not_echo_input(sclient, login_as):
    csrf = login_as()
    r = _parcel(sclient, csrf, pnu="SECRETISH")
    assert r.status_code == 422
    assert "SECRETISH" not in r.text


def test_duplicate_pnu_rejected(sclient, login_as):
    csrf = login_as()
    assert _parcel(sclient, csrf).status_code == 201
    assert _parcel(sclient, csrf).status_code == 409


def test_parcel_get_put_and_audit(sclient, login_as, db_session):
    from sqlalchemy import select

    from app.models import AuditLog

    csrf = login_as()
    pid = _parcel(sclient, csrf).json()["id"]
    r = sclient.put(f"{BASE}/parcels/{pid}", json={"address": "새 주소"}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["address"] == "새 주소"
    assert sclient.get(f"{BASE}/parcels/{pid}").json()["address"] == "새 주소"
    r = sclient.put(f"{BASE}/parcels/{pid}", json={"pnu": "9" * 19}, headers={H: csrf})
    assert r.status_code == 422
    actions = [a.action for a in db_session.scalars(select(AuditLog))]
    assert "parcel.create" in actions and "parcel.update" in actions
    assert sclient.get(f"{BASE}/parcels/{ZERO}").status_code == 404
    assert sclient.put(f"{BASE}/parcels/{ZERO}", json={"address": "x"}, headers={H: csrf}).status_code == 404


def test_building_with_two_parcels_and_many_units(sclient, login_as):
    csrf = login_as()
    p1 = _parcel(sclient, csrf, pnu="1" * 19).json()["id"]
    p2 = _parcel(sclient, csrf, pnu="2" * 19).json()["id"]
    r = sclient.post(
        f"{BASE}/buildings",
        json={"register_id": "REG-1", "name": "신영빌라", "parcel_ids": [p1, p2]},
        headers={H: csrf},
    )
    assert r.status_code == 201, r.text
    b = r.json()
    assert sorted(b["parcel_ids"]) == sorted([p1, p2])
    assert b["housing_type"] == "UNCLASSIFIED" and b["source"] == "MANUAL"
    for i in range(1, 4):
        ru = sclient.post(
            f"{BASE}/buildings/{b['id']}/units",
            json={"dong": "101", "ho": str(i)},
            headers={H: csrf},
        )
        assert ru.status_code == 201, ru.text
        assert ru.json()["source"] == "MANUAL"
    lst = sclient.get(f"{BASE}/buildings/{b['id']}/units").json()
    assert lst["total"] == 3 and len(lst["items"]) == 3
    got = sclient.get(f"{BASE}/buildings/{b['id']}").json()
    assert sorted(got["parcel_ids"]) == sorted([p1, p2])
    r = sclient.put(f"{BASE}/buildings/{b['id']}", json={"parcel_ids": [p1]}, headers={H: csrf})
    assert r.status_code == 200 and r.json()["parcel_ids"] == [p1]
    uid = lst["items"][0]["id"]
    r = sclient.put(
        f"{BASE}/buildings/{b['id']}/units/{uid}", json={"ho": "999"}, headers={H: csrf}
    )
    assert r.status_code == 200 and r.json()["ho"] == "999"


def test_get_unit_by_id(sclient, make_user, full_login):
    admin = full_login(make_user("admin-u@example.com", role="ADMIN"))
    b = sclient.post(f"{BASE}/buildings", json={"register_id": "REG-U"}, headers={H: admin}).json()
    u = sclient.post(
        f"{BASE}/buildings/{b['id']}/units", json={"dong": "1", "ho": "2"}, headers={H: admin}
    ).json()
    sclient.post("/api/auth/logout", headers={H: admin})
    # unauthenticated
    assert sclient.get(f"{BASE}/units/{u['id']}").status_code == 401
    # READ_ONLY may read it
    full_login(make_user("ro-u@example.com", role="READ_ONLY"))
    got = sclient.get(f"{BASE}/units/{u['id']}")
    assert got.status_code == 200
    assert got.json()["building_id"] == b["id"] and got.json()["ho"] == "2"
    assert sclient.get(f"{BASE}/units/{ZERO}").status_code == 404


def test_duplicate_building_register_id_and_unknown_parcel(sclient, login_as):
    csrf = login_as()
    body = {"register_id": "REG-D"}
    assert sclient.post(f"{BASE}/buildings", json=body, headers={H: csrf}).status_code == 201
    assert sclient.post(f"{BASE}/buildings", json=body, headers={H: csrf}).status_code == 409
    r = sclient.post(
        f"{BASE}/buildings",
        json={"register_id": "REG-X", "parcel_ids": [ZERO]},
        headers={H: csrf},
    )
    assert r.status_code == 422


def test_building_housing_type_not_editable(sclient, login_as):
    csrf = login_as()
    b = sclient.post(f"{BASE}/buildings", json={"register_id": "REG-H"}, headers={H: csrf}).json()
    r = sclient.put(
        f"{BASE}/buildings/{b['id']}", json={"housing_type": "APARTMENT"}, headers={H: csrf}
    )
    assert r.status_code == 422
    r = sclient.post(
        f"{BASE}/buildings",
        json={"register_id": "REG-H2", "housing_type": "APARTMENT"},
        headers={H: csrf},
    )
    assert r.status_code == 422


def test_unit_on_unknown_building_404(sclient, login_as):
    csrf = login_as()
    r = sclient.post(f"{BASE}/buildings/{ZERO}/units", json={"ho": "1"}, headers={H: csrf})
    assert r.status_code == 404


@pytest.mark.parametrize("role", ["READ_ONLY", "CONSENT_REVIEWER"])
def test_read_only_role_cannot_mutate(sclient, make_user, full_login, db_session, role):
    from app.models import Building, Parcel

    p = Parcel(pnu=PNU)
    b = Building(register_id="R-RO")
    db_session.add_all([p, b])
    db_session.flush()
    csrf = full_login(make_user(f"{role.lower()}@example.com", role=role))
    assert sclient.get(f"{BASE}/parcels").status_code == 200
    assert sclient.post(f"{BASE}/parcels", json={"pnu": "2" * 19}, headers={H: csrf}).status_code == 403
    assert sclient.put(f"{BASE}/parcels/{p.id}", json={"address": "x"}, headers={H: csrf}).status_code == 403
    assert sclient.post(f"{BASE}/buildings", json={"register_id": "n"}, headers={H: csrf}).status_code == 403
    assert sclient.put(f"{BASE}/buildings/{b.id}", json={"name": "x"}, headers={H: csrf}).status_code == 403
    assert sclient.post(f"{BASE}/buildings/{b.id}/units", json={"ho": "1"}, headers={H: csrf}).status_code == 403


@pytest.mark.parametrize("role", ["DATA_ENTRY", "SUPER_ADMIN"])
def test_data_entry_and_super_can_mutate(sclient, login_as, role):
    csrf = login_as(role)
    assert _parcel(sclient, csrf).status_code == 201


def test_sort_whitelist(sclient, login_as):
    csrf = login_as()
    _parcel(sclient, csrf, pnu="2" * 19, address="B")
    _parcel(sclient, csrf, pnu="1" * 19, address="A")
    r = sclient.get(f"{BASE}/parcels?sort=pnu")
    assert [i["pnu"] for i in r.json()["items"]] == ["1" * 19, "2" * 19]
    r = sclient.get(f"{BASE}/parcels?sort=-pnu")
    assert [i["pnu"] for i in r.json()["items"]] == ["2" * 19, "1" * 19]
    assert sclient.get(f"{BASE}/parcels?sort=geom").status_code == 422
    assert sclient.get(f"{BASE}/parcels", params={"sort": "pnu;drop table parcels"}).status_code == 422


def test_q_wildcards_are_escaped(sclient, login_as):
    csrf = login_as()
    _parcel(sclient, csrf, pnu="1" * 19, address="100% 해당")
    _parcel(sclient, csrf, pnu="2" * 19, address="1000 other")
    _parcel(sclient, csrf, pnu="3" * 19, address="a_b")
    _parcel(sclient, csrf, pnu="4" * 19, address="axb")
    assert sclient.get(f"{BASE}/parcels", params={"q": "100%"}).json()["total"] == 1
    assert sclient.get(f"{BASE}/parcels", params={"q": "%"}).json()["total"] == 1
    assert sclient.get(f"{BASE}/parcels", params={"q": "a_b"}).json()["total"] == 1
    assert sclient.get(f"{BASE}/parcels", params={"q": "' OR 1=1 --"}).json()["total"] == 0


def test_page_size_cap_and_paging(sclient, login_as):
    csrf = login_as()
    for i in range(5):
        _parcel(sclient, csrf, pnu=str(i) * 19)
    assert sclient.get(f"{BASE}/parcels?page_size=201").status_code == 422
    assert sclient.get(f"{BASE}/parcels?page_size=0").status_code == 422
    assert sclient.get(f"{BASE}/parcels?page=0").status_code == 422
    assert sclient.get(f"{BASE}/parcels?page_size=200").status_code == 200
    r = sclient.get(f"{BASE}/parcels?page_size=2&page=3&sort=pnu").json()
    assert r["total"] == 5 and [i["pnu"] for i in r["items"]] == ["4" * 19]
    assert len(sclient.get(f"{BASE}/parcels").json()["items"]) == 5


# ---- building name source (migration 0007) + neutral label input ---------------------------
def test_admin_typed_name_is_marked_manual_and_carries_the_parcel_address(sclient, login_as):
    csrf = login_as()
    p = _parcel(sclient, csrf, pnu="1111018600102140039", address="서울특별시 종로구 신영동 214-39").json()["id"]
    r = sclient.post(f"{BASE}/buildings", json={"register_id": "R-NS", "parcel_ids": [p]},
                     headers={H: csrf})
    b = r.json()
    assert b["name"] is None and b["name_source"] is None
    assert b["parcel_address"] == "서울특별시 종로구 신영동 214-39"
    r = sclient.put(f"{BASE}/buildings/{b['id']}", json={"name": "신영빌라"}, headers={H: csrf})
    assert r.json()["name_source"] == "MANUAL"
    r = sclient.put(f"{BASE}/buildings/{b['id']}", json={"name": None}, headers={H: csrf})
    assert r.json()["name"] is None and r.json()["name_source"] is None


def test_admin_edit_turns_a_lot_estimated_name_into_a_manual_one(sclient, login_as, db_session):
    """An API_ADDRESS_LOT (필지 기준 추정) name is overwritten by an admin edit -> MANUAL."""
    from app.models.assets import Building

    csrf = login_as()
    b = sclient.post(f"{BASE}/buildings", json={"register_id": "R-LOT"}, headers={H: csrf}).json()
    row = db_session.get(Building, uuid.UUID(b["id"]))
    row.name, row.name_source = "추정빌라", "API_ADDRESS_LOT"
    db_session.commit()
    assert sclient.get(f"{BASE}/buildings/{b['id']}").json()["name_source"] == "API_ADDRESS_LOT"
    r = sclient.put(f"{BASE}/buildings/{b['id']}", json={"name": "확인빌라"}, headers={H: csrf})
    assert (r.json()["name"], r.json()["name_source"]) == ("확인빌라", "MANUAL")
