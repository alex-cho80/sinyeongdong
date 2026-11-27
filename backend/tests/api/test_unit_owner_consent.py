"""(C) Per-세대 consent entry on the units list: each 호 shows its UNIT owners (or none) and,
once an owner exists and the unit is in the calculation, the consent row of the voter unit
it belongs to (same shape as /api/admin/consents rows, so the existing PUT is reused).
Listing never creates owners."""
import pytest
from sqlalchemy import func, select

from app.models import AssetType, Owner
from app.security import crypto
from tests import factories as f
from tests.leaks import has_phone, has_token, json_keys

H = "X-CSRF-Token"
BASE = "/api/admin/assets"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-uc@example.com", role=role)
        return full_login(made[role])

    return _go


@pytest.fixture
def world(db_session):
    p = f.parcel(db_session, "1111018600102140039")
    f.official_list(db_session, p)  # confirmed list: the unit is in the calculation
    b = f.building(db_session, "R-UC", p)
    u1, u2 = f.unit(db_session, b, "101"), f.unit(db_session, b, "102")
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    return b, u1, u2


def _units(sclient, b):
    r = sclient.get(f"{BASE}/buildings/{b.id}/units")
    assert r.status_code == 200, r.text
    return {i["ho"]: i for i in r.json()["items"]}


def test_unowned_units_show_no_owner_and_no_consent(sclient, login_as, world, db_session):
    b, _u1, _u2 = world
    login_as()
    n0 = db_session.scalar(select(func.count()).select_from(Owner))
    items = _units(sclient, b)
    assert items["101"]["owners"] == [] and items["101"]["consent"] is None
    assert db_session.scalar(select(func.count()).select_from(Owner)) == n0  # nothing fabricated


def test_assigning_an_owner_enables_consent_through_the_existing_put(sclient, login_as, world):
    b, u1, _u2 = world
    csrf = login_as()
    o = sclient.post("/api/admin/people/owners",
                     json={"kind": "PRIVATE", "display_name": "김소유"}, headers={H: csrf}).json()
    r = sclient.post("/api/admin/people/ownerships",
                     json={"owner_id": o["id"], "asset_type": "UNIT", "asset_id": str(u1.id),
                           "verified": False}, headers={H: csrf})
    assert r.status_code == 201, r.text
    row = _units(sclient, b)["101"]
    assert row["owners"] == [{"owner_id": o["id"], "display_name": "김소유", "is_provisional": False}]
    c = row["consent"]
    assert c["intent"] == "UNKNOWN" and c["voter_id"].startswith("V-") and c["owner_count"] == 1
    r = sclient.put(f"/api/admin/consents/{c['voter_id']}",
                    json={"intent": "AGREE", "version": c["version"]}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert _units(sclient, b)["101"]["consent"]["intent"] == "AGREE"
    assert _units(sclient, b)["102"]["consent"] is None


def test_read_only_sees_owner_names_but_never_contact(sclient, login_as, world, db_session):
    b, u1, _u2 = world
    o = f.owner(db_session, "박소유", contact_encrypted=crypto.encrypt("010-1234-5678"))
    f.own(db_session, o, AssetType.UNIT, u1)
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    login_as("READ_ONLY")
    r = sclient.get(f"{BASE}/buildings/{b.id}/units")
    assert "contact" not in json_keys(r.json())
    assert not has_phone(r.text) and not has_token(r.text, "010-1234-5678")
    by_ho = {i["ho"]: i for i in r.json()["items"]}
    assert by_ho["101"]["owners"][0]["display_name"] == "박소유"


def test_owner_outside_the_calculation_has_no_consent_row(sclient, login_as, db_session):
    """A unit on a parcel outside the official list: the owner shows, consent does not."""
    p_in, p_out = f.parcel(db_session, "1" * 19), f.parcel(db_session, "2" * 19)
    f.official_list(db_session, p_in)
    b = f.building(db_session, "R-OUT", p_out)
    u = f.unit(db_session, b, "301")
    f.own(db_session, f.owner(db_session, "밖소유"), AssetType.UNIT, u)
    f.rebuild_and_recalc(db_session)
    db_session.commit()
    login_as()
    row = _units(sclient, b)["301"]
    assert row["owners"][0]["display_name"] == "밖소유" and row["consent"] is None
