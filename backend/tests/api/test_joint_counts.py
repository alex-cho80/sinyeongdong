"""공유 (multi-owner) units since migration 0012 (replaces the pre-merge fix 3/6 joint-COUNT tests).

There are no co-owner counts to enter any more: every co-owner's own intent is entered, and the
unit's result is DERIVED (engine.rates.derive_unit): AGREE iff agree/total >= the policy joint
threshold, DISAGREE once that can no longer be reached, else PENDING/UNKNOWN. A partially agreed
unit is never 동의 (public cells: 동의/비동의/보류/미확인 always sum to the denominator); it is
listed on the validation screen (joint_partial) and counted on the dashboard (joint_partial).
"""
import pytest
from sqlalchemy import select

from app.engine.types import Intent, OwnerKind
from app.models import AssetType, VoterUnitRow
from app.services import consent_service as svc
from tests import factories as f

H = "X-CSRF-Token"
C = "/api/admin/consents"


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
def admin(sclient, make_user, full_login):
    return full_login(make_user("admin@example.com", role="ADMIN"))


def _vid_of(db, owner) -> str:
    return next(r.voter_id for r in db.scalars(select(VoterUnitRow).where(
        VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None)))
        if str(owner.id) in r.owner_ids)


def _co_owned(db, n=3, pnu="1" * 19):
    owners = [f.owner(db, f"공유{pnu[0]}{i}") for i in range(n)]
    p = f.parcel(db, pnu, owners[0])
    for o in owners[1:]:
        f.own(db, o, AssetType.LAND, p)
    return owners, p


def _recalc(db):
    """Rebuild + recalc, then commit the test savepoint: an API error path (db.rollback())
    must not wipe the fixture data."""
    snap = f.rebuild_and_recalc(db)
    db.commit()
    return snap


def _put(sclient, csrf, owner, **body):
    return sclient.put(f"{C}/owners/{owner.id}", headers={H: csrf}, json=body)


def test_joint_result_follows_the_members(sclient, admin, db_session):
    owners, p = _co_owned(db_session, 4)
    f.official_list(db_session, p)
    _recalc(db_session)
    vid = _vid_of(db_session, owners[0])
    results = []
    for o, intent in zip(owners, ("AGREE", "AGREE", "DISAGREE", "AGREE")):
        r = _put(sclient, admin, o, intent=intent, version=1)
        assert r.status_code == 200, r.text
        (u,) = r.json()["units"]
        results.append((u["agree_count"], u["result"]))
    # 1/4 open, 2/4 open, 2/4 + 1 undecided = 3/4 still reachable, 3/4 reached
    assert results == [(1, "UNKNOWN"), (2, "UNKNOWN"), (2, "UNKNOWN"), (3, "AGREE")]
    assert r.json()["summary"]["land_rate"]["intent_agree"] == 1
    assert sclient.get(f"{C}/{vid}/explain").json()["threshold"] == "3/4"
    # a second refusal makes 3/4 unreachable -> DISAGREE (never collapsed into another cell)
    r = _put(sclient, admin, owners[1], intent="DISAGREE", version=2)
    (u,) = r.json()["units"]
    assert u["result"] == "DISAGREE"
    assert r.json()["summary"]["land_rate"]["counts_by_result"]["DISAGREE"] == 1


def test_rows_carry_owner_count_and_members(sclient, admin, db_session):
    owners, p = _co_owned(db_session, 2)
    solo = f.owner(db_session, "단독")
    f.parcel(db_session, "2" * 19, solo)
    _recalc(db_session)
    items = {i["voter_id"]: i for i in sclient.get(C).json()["items"]}
    joint = items[_vid_of(db_session, owners[0])]
    assert joint["owner_count"] == 2 and len(joint["members"]) == 2
    assert {m["owner_id"] for m in joint["members"]} == {str(o.id) for o in owners}
    assert items[_vid_of(db_session, solo)]["owner_count"] == 1
    assert items[_vid_of(db_session, solo)]["threshold"] == "1/1"


def test_public_agency_unit_needs_every_record(sclient, admin, db_session):
    """PUBLIC owners of one agency (재산관리청) are ONE unit; several records of the same agency are
    the same decision maker: the unit agrees only when every record says AGREE (Ruling)."""
    db = db_session
    g1 = f.owner(db, "기관1", kind=OwnerKind.PUBLIC, agency="LH")
    g2 = f.owner(db, "기관2", kind=OwnerKind.PUBLIC, agency="LH")
    p = f.parcel(db, "3" * 19, g1)
    f.own(db, g2, AssetType.LAND, p)
    _recalc(db)
    r = _put(sclient, admin, g1, intent="AGREE", version=1)
    (u,) = r.json()["units"]
    assert u["result"] == "UNKNOWN" and u["threshold"] == "1/1"
    r = _put(sclient, admin, g2, intent="AGREE", version=1)
    assert r.json()["units"][0]["result"] == "AGREE"
    # a third record of the agency: the same unit, now 2 of 3
    g3 = f.owner(db, "기관3", kind=OwnerKind.PUBLIC, agency="LH")
    f.own(db, g3, AssetType.LAND, p)
    snap = _recalc(db)
    assert _vid_of(db, g3) == _vid_of(db, g1)
    assert snap.result["land_rate"]["intent_agree"] == 0


def test_partial_joint_is_listed_everywhere(sclient, admin, db_session):
    db = db_session
    owners, _p = _co_owned(db, 2)
    _recalc(db)
    r = _put(sclient, admin, owners[0], intent="AGREE", version=1)
    land = r.json()["summary"]["land_rate"]
    assert land["counts_by_result"]["AGREE"] == 0 and land["intent_agree"] == 0
    assert land["joint_partial"] == 1 and land["joint_units"] == 1
    dash = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert dash["land_rate"]["joint_partial"] == 1
    summ = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}
    assert summ["joint_partial"]["count"] == 1
    assert "agree_incomplete_joint" not in summ
    (item,) = sclient.get("/api/admin/validation/joint_partial").json()["items"]
    assert item["owner_count"] == 2 and item["agree_count"] == 1 and item["population"] == "LAND"
    csv = sclient.get("/api/admin/exports/calculation?format=csv").text
    assert "land.joint_partial,1" in csv


def _units(db, n_single_agree, n_joint_partial, n_unknown):
    """Single-owner AGREE land units, 2-owner land units with ONE agreeing member, UNKNOWN units."""
    k = 0
    agree = []
    for _ in range(n_single_agree):
        o = f.owner(db, f"s{k}")
        f.parcel(db, f"{k + 1:019d}", o)
        agree.append(o)
        k += 1
    for _ in range(n_joint_partial):
        a, b = f.owner(db, f"j{k}a"), f.owner(db, f"j{k}b")
        p = f.parcel(db, f"{k + 1:019d}", a)
        f.own(db, b, AssetType.LAND, p)
        agree.append(a)
        k += 1
    for _ in range(n_unknown):
        o = f.owner(db, f"u{k}")
        f.parcel(db, f"{k + 1:019d}", o)
        k += 1
    svc.rebuild_voter_units(db)
    for o in agree:
        f.set_intent(db, o, Intent.AGREE)
    return svc.recalculate(db)


def test_public_counts_agree_matches_rate_numerator(client, db_session):
    snap = _units(db_session, 6, 5, 7)
    land = snap.result["land_rate"]
    assert land["intent_agree"] == 6 and land["joint_partial"] == 5
    d = client.get("/api/public/summary").json()["land"]
    assert d["counts"]["agree"] == 6  # == the rate numerator; partial joint units are 미확인
    assert d["counts"]["unknown"] == 12
    assert "agree_incomplete_joint" not in d["counts"]
    assert d["voter_units"] == 18 == sum(d["counts"].values())
    assert d["intent_rate"] == pytest.approx(6 / 18)


def test_public_legacy_snapshot_is_outdated_not_relabelled(client, db_session):
    """A pre-0012 snapshot holds ONE combined rate: it is never shown as the 건물 or 토지 rate."""
    from datetime import UTC, datetime

    from app.models import CalculationSnapshot

    db_session.add(CalculationSnapshot(
        as_of=datetime.now(UTC), policy_version=0, input_hash="x" * 64,
        result={"as_of": "2026-11-26", "provisional": True, "reasons": [], "blockers": [],
                "denominator": 30, "intent_agree": 10, "official_agree": 0,
                "counts_by_intent": {"AGREE": 15, "DISAGREE": 5, "PENDING": 5, "UNKNOWN": 5},
                "intent_rate_float": 10 / 30, "official_rate_float": None}))
    db_session.flush()
    d = client.get("/api/public/summary").json()
    for k in ("building", "land"):
        assert d[k]["status"] == "UNAVAILABLE"
        assert d[k]["intent_rate"] is None and d[k]["voter_units"] is None
        assert d[k]["counts"] == {"agree": 0, "disagree": 0, "pending": 0, "unknown": 0}
        assert d[k]["provisional_reasons"] == ["재계산 전 이전 결과 (잠정)"]
    assert "intent_rate" not in d and "counts" not in d


# ---- import path ------------------------------------------------------------------------
def test_consent_import_is_per_owner_and_cannot_set_joint_counts(sclient, admin, db_session):
    """The consent import names OWNERS (owner_key / owner_id); joint columns are ignored."""
    owners, _p = _co_owned(db_session, 3)
    owners[0].external_key = "OWN-1"
    _recalc(db_session)
    data = (f"owner_key,intent,joint_agree_count,joint_total_count\nOWN-1,AGREE,1,1\n").encode()
    r = sclient.post("/api/admin/imports", files={"file": ("c.csv", data, "text/csv")},
                     data={"kind": "consents"}, headers={H: admin})
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["ignored_columns"] == ["joint_agree_count", "joint_total_count"]
    r = sclient.post(f"/api/admin/imports/{r.json()['id']}/approve", json={}, headers={H: admin})
    assert r.status_code == 200, r.text
    assert f.owner_consent(db_session, owners[0]).intent == Intent.AGREE
    assert f.owner_consent(db_session, owners[1]).intent == Intent.UNKNOWN
    # 1 of 3 -> the land unit is not AGREE
    (u,) = sclient.get(C, params={"population": "LAND"}).json()["items"]
    assert u["result"] == "UNKNOWN" and u["agree_count"] == 1


def test_consent_import_by_owner_id_and_unknown_owner(sclient, admin, db_session):
    owners, _p = _co_owned(db_session, 2)
    _recalc(db_session)
    data = (f"owner_id,intent\n{owners[1].id},DISAGREE\n"
            "00000000-0000-0000-0000-000000000000,AGREE\nnot-a-uuid,AGREE\n").encode()
    r = sclient.post("/api/admin/imports", files={"file": ("c.csv", data, "text/csv")},
                     data={"kind": "consents"}, headers={H: admin})
    assert r.status_code == 201, r.text
    assert r.json()["summary"]["error_rows"] == 2
    r = sclient.post(f"/api/admin/imports/{r.json()['id']}/approve",
                     json={"skip_error_rows": True}, headers={H: admin})
    assert r.status_code == 200, r.text
    assert f.owner_consent(db_session, owners[1]).intent == Intent.DISAGREE
