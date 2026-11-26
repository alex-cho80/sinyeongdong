"""I3: 소재불명 (whereabouts_unknown) excludes an owner from the denominator, so it needs a
written basis (whereabouts_note, 1-500 chars) and only ADMIN / SUPER_ADMIN may set or change it
(API create/update on the MERGED state, and imports)."""
import pytest
from sqlalchemy import select

from app.models import Owner

H = "X-CSRF-Token"
P = "/api/admin/people"
NOTE = "등기부 주소 반송 2회 (2026-11-01, 11-15), 주민센터 확인 불가"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        sclient.cookies.clear()
        return full_login(make_user(f"{role.lower()}@example.com", role=role))

    return _go


def _create(sclient, csrf, **kw):
    return sclient.post(f"{P}/owners", headers={H: csrf},
                        json={"kind": "PRIVATE", "display_name": "홍길동", **kw})


@pytest.mark.parametrize("role", ["ADMIN", "SUPER_ADMIN"])
def test_admin_sets_whereabouts_unknown_only_with_a_note(sclient, login_as, role):
    csrf = login_as(role)
    for note in (None, "", "   "):
        r = _create(sclient, csrf, whereabouts_unknown=True, whereabouts_note=note)
        assert r.status_code == 422, note
    assert _create(sclient, csrf, whereabouts_unknown=True, whereabouts_note="x" * 501).status_code == 422
    r = _create(sclient, csrf, whereabouts_unknown=True, whereabouts_note=NOTE)
    assert r.status_code == 201, r.text
    assert r.json()["whereabouts_note"] == NOTE


def test_data_entry_cannot_set_or_change_the_flag(sclient, login_as, db_session):
    admin = login_as("ADMIN")
    flagged = _create(sclient, admin, whereabouts_unknown=True, whereabouts_note=NOTE).json()["id"]
    plain = _create(sclient, admin).json()["id"]
    csrf = login_as("DATA_ENTRY")
    assert _create(sclient, csrf, whereabouts_unknown=True, whereabouts_note=NOTE).status_code == 403
    # creating a normal owner (flag false) stays allowed
    assert _create(sclient, csrf, whereabouts_unknown=False).status_code == 201
    r = sclient.put(f"{P}/owners/{plain}", headers={H: csrf},
                    json={"whereabouts_unknown": True, "whereabouts_note": NOTE})
    assert r.status_code == 403
    r = sclient.put(f"{P}/owners/{flagged}", headers={H: csrf}, json={"whereabouts_unknown": False})
    assert r.status_code == 403
    # other fields of a flagged owner remain editable, and re-sending the same value is no change
    r = sclient.put(f"{P}/owners/{flagged}", headers={H: csrf},
                    json={"display_name": "홍길동(개명)", "whereabouts_unknown": True})
    assert r.status_code == 200, r.text
    assert db_session.get(Owner, __import__("uuid").UUID(plain)).whereabouts_unknown is False


def test_update_validates_the_merged_state(sclient, login_as):
    csrf = login_as("ADMIN")
    oid = _create(sclient, csrf).json()["id"]
    # flag without a note (none stored) -> refused
    r = sclient.put(f"{P}/owners/{oid}", headers={H: csrf}, json={"whereabouts_unknown": True})
    assert r.status_code == 422
    r = sclient.put(f"{P}/owners/{oid}", headers={H: csrf},
                    json={"whereabouts_unknown": True, "whereabouts_note": NOTE})
    assert r.status_code == 200
    # clearing the note while the flag stays set -> refused (merged state)
    for note in (None, "  "):
        r = sclient.put(f"{P}/owners/{oid}", headers={H: csrf}, json={"whereabouts_note": note})
        assert r.status_code == 422, note
    # clearing flag and note together is fine
    r = sclient.put(f"{P}/owners/{oid}", headers={H: csrf},
                    json={"whereabouts_unknown": False, "whereabouts_note": None})
    assert r.status_code == 200


def _upload(sclient, csrf, csv: str):
    return sclient.post("/api/admin/imports", headers={H: csrf}, data={"kind": "owners"},
                        files={"file": ("o.csv", csv.encode(), "text/csv")})


def test_import_requires_a_note_and_an_admin_for_the_flag(sclient, login_as, db_session):
    csv = ("owner_key,kind,display_name,whereabouts_unknown,whereabouts_note\n"
           "K-1,PRIVATE,갑,true,\n"
           f"K-2,PRIVATE,을,true,{NOTE}\n"
           "K-3,PRIVATE,병,false,\n")
    csrf = login_as("ADMIN")
    r = _upload(sclient, csrf, csv)
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert (s["valid"], s["error_rows"]) == (2, 1)
    csrf = login_as("DATA_ENTRY")
    r = _upload(sclient, csrf, csv)
    assert r.status_code == 201
    s = r.json()["summary"]
    assert (s["valid"], s["error_rows"]) == (1, 2)  # only K-3 is valid for DATA_ENTRY
    bid = r.json()["id"]
    csrf = login_as("SUPER_ADMIN")  # approval is ADMIN/SUPER_ADMIN only; the row errors stay
    r = sclient.post(f"/api/admin/imports/{bid}/approve", headers={H: csrf},
                     json={"skip_error_rows": True})
    assert r.status_code == 200, r.text
    assert db_session.scalar(select(Owner).where(Owner.external_key == "K-2")) is None
