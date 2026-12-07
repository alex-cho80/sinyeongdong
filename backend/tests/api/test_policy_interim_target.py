"""(0017) Optional INTERIM (1차) 건물 동의율 target next to the FINAL (2차) ``target_ratio``.

The interim target is a policy parameter like every other: entered explicitly (never defaulted),
stored on the immutable policy version, approved with it, copied into the calculation snapshot's
``policy`` block and the BUILDING rate, and shown on the public summary / Pages snapshot as a
marker (``building.interim_target``). The values below are arbitrary TEST values typed by the
test, never product defaults."""
import json

import pytest
from sqlalchemy import select

from app.models import CalculationSnapshot, ConsentPolicy
from app.services import consent_service as svc
from tests.api.test_admin_consents import world  # noqa: F401 (fixture)
from tests.api.test_public import snap

H = "X-CSRF-Token"
POL = "/api/admin/policies"
BODY = {
    "target_ratio": "4/5", "target_op": "GTE", "joint_rep_threshold": "3/4",
    "area_requirement_applies": False,
    "law_refs": [{"law": "시험용 법령", "article": "제1조", "note": None, "url": None}],
}


@pytest.fixture(autouse=True)
def _reset():
    from app.api.public import reset_public_cache
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    yield
    reset_public_cache()
    public_limiter.clear()


@pytest.fixture
def as_super(sclient, make_user, full_login):
    return lambda: full_login(make_user("super_admin@example.com", role="SUPER_ADMIN"))


def _latest_snap(db):
    return db.scalars(select(CalculationSnapshot).order_by(
        CalculationSnapshot.created_at.desc(), CalculationSnapshot.id.desc())).first()


# ---- PolicyIn validation --------------------------------------------------------------------
@pytest.mark.parametrize("interim, target", [
    ("4/5", "4/5"),      # equal to the final target
    ("0.9", "4/5"),      # above the final target
    ("1/2", None),       # no final target at all
    ("0", "4/5"),        # not > 0
    ("1.2", "4/5"),      # not a ratio <= 1
    ("abc", "4/5"),
])
def test_invalid_interim_is_refused(sclient, as_super, db_session, interim, target):
    csrf = as_super()
    r = sclient.put(POL, json={**BODY, "target_ratio": target, "interim_target_ratio": interim},
                    headers={H: csrf})
    assert r.status_code == 422, r.text
    assert db_session.scalar(select(ConsentPolicy.id)) is None


def test_interim_is_optional_and_never_defaulted(sclient, as_super, db_session):
    csrf = as_super()
    r = sclient.put(POL, json=BODY, headers={H: csrf})
    assert r.status_code == 201, r.text
    assert r.json()["interim_target_ratio"] is None
    assert r.json()["interim_target_num"] is None and r.json()["interim_target_den"] is None
    p = db_session.scalars(select(ConsentPolicy)).one()
    assert p.interim_target_num is None and p.interim_target_den is None


def test_interim_is_stored_exactly_and_listed(sclient, as_super, db_session):
    csrf = as_super()
    r = sclient.put(POL, json={**BODY, "interim_target_ratio": "0.51"}, headers={H: csrf})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["interim_target_ratio"] == "51/100"
    assert (out["interim_target_num"], out["interim_target_den"]) == (51, 100)
    assert out["target_ratio"] == "4/5"  # the final target is untouched
    item = sclient.get(POL).json()["items"][0]
    assert item["interim_target_ratio"] == "51/100"


def test_db_check_refuses_an_interim_not_below_the_final(db_session):
    from sqlalchemy.exc import IntegrityError

    db_session.add(ConsentPolicy(version=1, approved=False, target_num=1, target_den=2,
                                 target_op="GTE", interim_target_num=1, interim_target_den=2,
                                 joint_num=3, joint_den=4, area_requirement_applies=False,
                                 law_refs=["x"]))
    with pytest.raises(IntegrityError):
        db_session.flush()


# ---- approve flow + snapshot ----------------------------------------------------------------
def test_approve_copies_interim_into_snapshot_policy_and_building_rate(
    sclient, as_super, world, db_session  # noqa: F811
):
    csrf = as_super()
    v = sclient.put(POL, json={**BODY, "interim_target_ratio": "1/2"}, headers={H: csrf}).json()["version"]
    r = sclient.post(f"{POL}/{v}/approve", headers={H: csrf})
    assert r.status_code == 200, r.text
    assert r.json()["interim_target_ratio"] == "1/2"
    active = sclient.get(POL).json()["active"]
    assert active["interim_target_ratio"] == {"num": 1, "den": 2}

    s = _latest_snap(db_session)
    assert s.policy_version == v
    assert s.result["policy"]["interim_target_ratio"] == {"num": 1, "den": 2}
    b = s.result["building_rate"]
    assert b["target"] == {"num": 4, "den": 5, "op": "GTE"}
    assert b["interim_target"] == {"num": 1, "den": 2, "op": "GTE"}
    # the world is official with 0 verified agreements: same rule as the final target
    assert b["provisional"] is False, b["reasons"]
    assert b["interim_target_reached"] is False and b["interim_additional_needed"] == 1
    # the 토지 rate never carries the interim target
    assert "interim_target" not in s.result["land_rate"]

    from app.services.export_service import _calculation

    rows = dict(_calculation(db_session)[1])
    assert rows["building.interim_target"] == "1/2 GTE"
    assert rows["building.interim_target_reached"] is False
    assert "land.interim_target" not in rows

    dash = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]["building_rate"]
    assert dash["interim_target"] == {"num": 1, "den": 2, "op": "GTE"}
    assert dash["interim_target_reached"] is False and dash["interim_additional_needed"] == 1


def test_without_interim_the_policy_block_and_rate_are_unchanged(db_session):
    """No interim target: the policy JSON (input hash) and the stored rate carry no new key, so a
    policy approved before 0017 hashes exactly as before."""
    p = svc.PROVISIONAL_POLICY
    assert "interim_target_ratio" not in svc.policy_json(p)
    from app.engine.rates import compute_rates

    rj = svc.rate_json(compute_rates([], [], p, 0))
    assert not any(k.startswith("interim") for k in rj)


def test_provisional_view_never_shows_an_interim_verdict():
    rate = {"provisional": True, "interim_target": {"num": 1, "den": 2, "op": "GTE"},
            "interim_target_reached": True, "interim_additional_needed": 0}
    out = svc._rate_view(rate)
    assert out["interim_target"] == {"num": 1, "den": 2, "op": "GTE"}
    assert out["interim_target_reached"] is None and out["interim_additional_needed"] is None


# ---- public summary + Pages snapshot --------------------------------------------------------
def _snap_with_interim(db, provisional=False, approved=True, interim=(51, 100)):
    s = snap(db, 10, 10, 10, 10, provisional=provisional, official_rate=0.2, official_agree=8,
             additional_needed=22,
             policy={"approved": approved, "target_ratio": {"num": 3, "den": 4}, "target_op": "GTE"})
    r = json.loads(json.dumps(s.result))
    if interim:
        r["policy"]["interim_target_ratio"] = {"num": interim[0], "den": interim[1]}
        r["building_rate"]["interim_target"] = {"num": interim[0], "den": interim[1], "op": "GTE"}
        r["building_rate"]["interim_target_reached"] = False
        r["building_rate"]["interim_additional_needed"] = 13
    s.result = r
    db.flush()
    return s


def test_public_summary_has_the_interim_target_next_to_the_target(client, db_session):
    _snap_with_interim(db_session)
    d = client.get("/api/public/summary").json()
    assert d["building"]["target"] == {"num": 3, "den": 4, "op": "GTE"}
    assert d["building"]["interim_target"] == {"num": 51, "den": 100, "op": "GTE"}
    assert d["land"]["interim_target"] is None
    # a marker only: no interim verdict or gap is ever published
    assert not any(k.startswith("interim_target_") or k.startswith("interim_add")
                   for k in d["building"])


def test_public_interim_target_also_shown_while_provisional(client, db_session):
    _snap_with_interim(db_session, provisional=True)
    b = client.get("/api/public/summary").json()["building"]
    assert b["status"] == "PROVISIONAL"
    assert b["interim_target"] == {"num": 51, "den": 100, "op": "GTE"}
    assert b["target_ratio"] is None and b["additional_needed"] is None


def test_public_interim_target_null_without_one_or_unapproved(client, db_session):
    _snap_with_interim(db_session, interim=None)
    assert client.get("/api/public/summary").json()["building"]["interim_target"] is None
    from app.api.public import reset_public_cache

    reset_public_cache()
    _snap_with_interim(db_session, approved=False)
    assert client.get("/api/public/summary").json()["building"]["interim_target"] is None


def test_public_schema_allows_interim_target_and_nothing_personal():
    from app.schemas.public import PopulationSummary

    props = set(PopulationSummary.model_json_schema()["properties"])
    assert "interim_target" in props
    assert {k for k in props if k.startswith("interim")} == {"interim_target"}


def test_pages_snapshot_contains_the_interim_target(db_session):
    from datetime import UTC, datetime

    from app.services import pages_publish as pp

    _snap_with_interim(db_session)
    doc, _ = pp.build_document(db_session, datetime.now(UTC))
    assert doc["summary"]["building"]["interim_target"] == {"num": 51, "den": 100, "op": "GTE"}
    assert doc["summary"]["land"]["interim_target"] is None
    text = pp.serialize(doc).decode()
    assert '"interim_target": {' in text and "interim_target_reached" not in text
