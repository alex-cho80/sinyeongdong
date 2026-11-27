"""Pre-merge fixes 3 and 6.

3: an AGREE multi-owner unit whose co-owner consent is not established (counts missing, stale,
   or below the policy threshold) is in neither rate; it is no longer in the public
   ``counts.agree`` either but a separate ``agree_incomplete_joint`` cell (small-cell rules
   apply), and it is listed on the validation screen and the admin dashboard.
6: joint_total_count must equal the number of owners of the active voter unit (persons; D4
   persons-vs-shares is open). A stored total that no longer matches after a rebuild is STALE:
   never counted, treated as incomplete (3), listed in validation.
"""
import pytest
from sqlalchemy import select

from app.engine.types import Intent, OwnerKind
from app.models import AssetType, ConsentRecord, VoterUnitRow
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
    return next(r.voter_id for r in db.scalars(select(VoterUnitRow).where(VoterUnitRow.active.is_(True)))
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


def _rec(db, vid) -> ConsentRecord:
    return db.scalars(select(ConsentRecord).where(ConsentRecord.voter_id == vid)
                      .execution_options(populate_existing=True)).one()


# ---- 6: validation against the unit's owner count ------------------------------------------
def test_joint_total_must_equal_owner_count(sclient, admin, db_session):
    owners, p = _co_owned(db_session, 3)
    f.official_list(db_session, p)
    _recalc(db_session)
    vid = _vid_of(db_session, owners[0])
    url = f"{C}/{vid}"
    r = sclient.put(url, headers={H: admin},
                    json={"intent": "AGREE", "joint_agree_count": 1, "joint_total_count": 1, "version": 1})
    assert r.status_code == 422, r.text
    assert r.json() == {"detail": "joint_total_count_mismatch", "expected_total": 3}
    assert _rec(db_session, vid).intent == Intent.UNKNOWN  # nothing saved
    r = sclient.put(url, headers={H: admin},
                    json={"intent": "AGREE", "joint_agree_count": 3, "joint_total_count": 3, "version": 1})
    assert r.status_code == 200, r.text
    assert r.json()["row"]["owner_count"] == 3
    assert r.json()["summary"]["intent_agree"] == 1
    assert r.json()["summary"]["agree_incomplete_joint"] == 0


def test_rows_carry_owner_count(sclient, admin, db_session):
    owners, p = _co_owned(db_session, 2)
    solo = f.owner(db_session, "단독")
    f.parcel(db_session, "2" * 19, solo)
    _recalc(db_session)
    items = {i["voter_id"]: i for i in sclient.get(C).json()["items"]}
    assert items[_vid_of(db_session, owners[0])]["owner_count"] == 2
    assert items[_vid_of(db_session, solo)]["owner_count"] == 1


def test_owner_set_change_makes_stored_total_stale(sclient, admin, db_session):
    """PUBLIC owners of one agency form one unit whose voter_id does not change when another
    owner of that agency is added: a stored "2/2" then no longer matches 3 owners."""
    db = db_session
    g1 = f.owner(db, "기관1", kind=OwnerKind.PUBLIC, agency="LH")
    g2 = f.owner(db, "기관2", kind=OwnerKind.PUBLIC, agency="LH")
    p = f.parcel(db, "3" * 19, g1)
    f.own(db, g2, AssetType.LAND, p)
    _recalc(db)
    vid = _vid_of(db, g1)
    r = sclient.put(f"{C}/{vid}", headers={H: admin},
                    json={"intent": "AGREE", "joint_agree_count": 2, "joint_total_count": 2, "version": 1})
    assert r.status_code == 200 and r.json()["summary"]["intent_agree"] == 1

    g3 = f.owner(db, "기관3", kind=OwnerKind.PUBLIC, agency="LH")
    f.own(db, g3, AssetType.LAND, p)
    snap = _recalc(db)
    assert _vid_of(db, g3) == vid  # same unit, now 3 owners
    res = snap.result
    assert res["intent_agree"] == 0 and res["counts_by_intent"]["AGREE"] == 1
    assert res["agree_incomplete_joint"] == 1
    assert res["incomplete_joint_by_reason"]["JOINT_COUNT_STALE"] == 1
    assert sclient.get(f"{C}/{vid}/explain").json()["reasons"] == ["JOINT_COUNT_STALE"]
    lst = sclient.get("/api/admin/validation/agree_incomplete_joint").json()
    assert lst["total"] == 1
    (item,) = lst["items"]
    assert item["voter_id"] == vid and item["reason"] == "JOINT_COUNT_STALE"
    assert (item["joint_agree_count"], item["joint_total_count"], item["owner_count"]) == (2, 2, 3)
    # unrelated edits stay possible on a stale record (it simply keeps not counting)
    r = sclient.put(f"{C}/{vid}", headers={H: admin}, json={"note": "재확인 필요", "version": 2})
    assert r.status_code == 200, r.text


# ---- 3: incomplete joint consent is its own number --------------------------------------
def test_agree_without_counts_is_separate_everywhere(sclient, admin, db_session):
    db = db_session
    owners, _p = _co_owned(db, 2)
    _recalc(db)
    vid = _vid_of(db, owners[0])
    r = sclient.put(f"{C}/{vid}", headers={H: admin}, json={"intent": "AGREE", "version": 1})
    s = r.json()["summary"]
    assert s["counts_by_intent"]["AGREE"] == 1 and s["intent_agree"] == 0
    assert s["agree_incomplete_joint"] == 1
    assert s["incomplete_joint_by_reason"]["JOINT_COUNTS_MISSING"] == 1
    dash = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert dash["agree_incomplete_joint"] == 1
    summ = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}
    assert summ["agree_incomplete_joint"]["count"] == 1
    (item,) = sclient.get("/api/admin/validation/agree_incomplete_joint").json()["items"]
    assert item["reason"] == "JOINT_COUNTS_MISSING" and item["owner_count"] == 2
    csv = sclient.get("/api/admin/exports/calculation?format=csv").text
    assert "agree_incomplete_joint,1" in csv


def test_validation_lists_below_threshold_too(sclient, admin, db_session):
    owners, _p = _co_owned(db_session, 3)
    _recalc(db_session)
    vid = _vid_of(db_session, owners[0])
    sclient.put(f"{C}/{vid}", headers={H: admin},
                json={"intent": "AGREE", "joint_agree_count": 1, "joint_total_count": 3, "version": 1})
    (item,) = sclient.get("/api/admin/validation/agree_incomplete_joint").json()["items"]
    assert item["reason"] == "JOINT_BELOW_THRESHOLD"


def _units(db, n_single_agree, n_joint_agree_incomplete, n_unknown):
    """Single-owner AGREE units, 2-owner AGREE units without counts, UNKNOWN units."""
    k = 0
    vids_agree, vids_joint = [], []
    for _ in range(n_single_agree):
        o = f.owner(db, f"s{k}")
        f.parcel(db, f"{k + 1:019d}", o)
        vids_agree.append(o)
        k += 1
    for _ in range(n_joint_agree_incomplete):
        a, b = f.owner(db, f"j{k}a"), f.owner(db, f"j{k}b")
        p = f.parcel(db, f"{k + 1:019d}", a)
        f.own(db, b, AssetType.LAND, p)
        vids_joint.append(a)
        k += 1
    for _ in range(n_unknown):
        o = f.owner(db, f"u{k}")
        f.parcel(db, f"{k + 1:019d}", o)
        k += 1
    svc.rebuild_voter_units(db)
    for o in vids_agree + vids_joint:
        _rec(db, _vid_of(db, o)).intent = Intent.AGREE
    db.flush()
    return svc.recalculate(db)


def test_public_counts_agree_matches_rate_numerator(client, db_session):
    snap = _units(db_session, 6, 5, 7)
    assert snap.result["intent_agree"] == 6 and snap.result["agree_incomplete_joint"] == 5
    d = client.get("/api/public/summary").json()
    assert d["counts"]["agree"] == 6  # == the rate numerator, never the 11 raw AGREE units
    assert d["counts"]["agree_incomplete_joint"] == 5
    assert d["voter_units"] == 18 == sum(d["counts"].values())
    assert d["intent_rate"] == pytest.approx(6 / 18)


def test_public_incomplete_joint_cell_is_small_cell_suppressed(client, db_session):
    _units(db_session, 6, 2, 7)  # 2 < PUBLIC_MIN_CELL (5)
    d = client.get("/api/public/summary").json()
    assert d["counts"]["agree_incomplete_joint"] == {"suppressed": True, "lt": 5}
    assert d["voter_units"] is None and d["intent_rate"] is None  # no recovery by subtraction
    suppressed = [k for k, v in d["counts"].items() if isinstance(v, dict)]
    assert len(suppressed) >= 2  # complementary suppression


def test_public_legacy_snapshot_derives_incomplete_from_raw_counts(client, db_session):
    """Snapshots written before this fix have no agree_incomplete_joint key: the cell is
    derived as AGREE - intent_agree (exactly the AGREE units the rate did not count)."""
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
    assert d["counts"]["agree"] == 10 and d["counts"]["agree_incomplete_joint"] == 5
    assert d["voter_units"] == 30


# ---- 6: import path ------------------------------------------------------------------------
def test_consent_import_cannot_set_joint_counts(sclient, admin, db_session):
    """The consent import spec has no joint columns: they are reported as ignored and never
    stored, so a file cannot put "1/1" on a 3-owner unit."""
    owners, _p = _co_owned(db_session, 3)
    _recalc(db_session)
    vid = _vid_of(db_session, owners[0])
    data = f"voter_id,intent,joint_agree_count,joint_total_count\n{vid},AGREE,1,1\n".encode()
    r = sclient.post("/api/admin/imports", files={"file": ("c.csv", data, "text/csv")},
                     data={"kind": "consents"}, headers={H: admin})
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["ignored_columns"] == ["joint_agree_count", "joint_total_count"]
    assert not {"joint_agree_count", "joint_total_count"} & set(s["columns"])
    r = sclient.post(f"/api/admin/imports/{r.json()['id']}/approve", json={}, headers={H: admin})
    assert r.status_code == 200, r.text
    rec = _rec(db_session, vid)
    assert rec.intent == Intent.AGREE and rec.joint_total_count is None


def test_import_apply_path_enforces_owner_count(admin, db_session, make_user):
    """_apply_consents goes through set_consent: a row whose joint total does not match the
    unit's CURRENT owner count (e.g. the owner set changed after the preview) is skipped."""
    from app.models import BatchStatus, ImportBatch, User
    from app.services import import_service

    db = db_session
    owners, _p = _co_owned(db, 3)
    _recalc(db)
    vid = _vid_of(db, owners[0])
    actor = db.scalars(select(User).where(User.email == "admin@example.com")).one()
    rows = [{"row": 1, "errors": [], "dup": False, "conflict": False, "contact_enc": None,
             "data": {"voter_id": vid, "intent": "AGREE",
                      "joint_agree_count": 2, "joint_total_count": 2}},
            ]
    batch = ImportBatch(kind="consents", filename="c.csv", status=BatchStatus.PREVIEW,
                        summary={"rows": 1}, parsed_rows=rows, created_by=actor.id)
    db.add(batch)
    db.commit()
    out = import_service.approve_batch(db, batch.id, actor, False)
    assert out.summary["applied"]["skipped_unresolved"] == 1
    assert _rec(db, vid).joint_total_count is None
