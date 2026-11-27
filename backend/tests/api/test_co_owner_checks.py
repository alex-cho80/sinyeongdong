"""(D') 공유지연명 reference used ONLY for warnings/hints: ``co_owner_count_mismatch`` (a co-owned
voter unit's owner count / joint_total_count differs from its parcel's 공유인 count) and
``public_land_private_owner`` (국·공유지 class but a PRIVATE land owner). Both are warnings, never
blockers, and never change a rate; consent rows carry the parcel counts for the UI hint."""
import pytest
from sqlalchemy import func, select

from app.engine.types import OwnerKind
from app.models import AssetType, Parcel
from app.models.assets import OWNER_REF_SOURCE
from tests import factories as f
from tests.api.test_joint_counts import _co_owned, _recalc, _vid_of

H = "X-CSRF-Token"
V = "/api/admin/validation"


@pytest.fixture(autouse=True)
def _reset():
    from app.api.public import reset_public_cache
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    yield
    reset_public_cache()


@pytest.fixture
def admin(sclient, make_user, full_login):
    return full_login(make_user("admin-co@example.com", role="ADMIN"))


def _ref(db, p, count=None, cls=None):
    p.parcel_co_owner_count, p.parcel_ownership_class = count, cls
    p.parcel_owner_ref_at, p.parcel_owner_ref_source = func.now(), OWNER_REF_SOURCE
    db.flush()


def _summary(sclient):
    return {i["check"]: i for i in sclient.get(f"{V}/summary").json()["items"]}


def test_co_owner_count_mismatch_is_a_warning_and_never_changes_a_rate(sclient, admin, db_session):
    owners, p = _co_owned(db_session, 3)
    f.official_list(db_session, p)
    before = _recalc(db_session).result
    _ref(db_session, p, 2, "INDIVIDUAL")
    after = _recalc(db_session).result
    for k in ("intent_agree", "denominator", "agree_incomplete_joint", "counts_by_intent"):
        assert before.get(k) == after.get(k), k
    s = _summary(sclient)["co_owner_count_mismatch"]
    assert s["severity"] == "warning" and s["count"] == 1
    (row,) = sclient.get(f"{V}/co_owner_count_mismatch").json()["items"]
    vid = _vid_of(db_session, owners[0])
    assert (row["voter_id"], row["pnu"], row["owner_count"], row["co_owner_count"]) == (vid, p.pnu, 3, 2)
    # the consent list carries the reference for the UI hint
    item = next(i for i in sclient.get("/api/admin/consents").json()["items"] if i["voter_id"] == vid)
    assert item["parcel_co_owner_counts"] == [2]


def test_matching_count_but_stale_joint_total_is_listed_and_match_is_not(sclient, admin, db_session):
    owners, p = _co_owned(db_session, 3)
    f.official_list(db_session, p)
    _ref(db_session, p, 3, "INDIVIDUAL")
    _recalc(db_session)
    assert _summary(sclient)["co_owner_count_mismatch"]["count"] == 0
    vid = _vid_of(db_session, owners[0])
    r = sclient.put(f"/api/admin/consents/{vid}", headers={H: admin},
                    json={"intent": "AGREE", "joint_agree_count": 3, "joint_total_count": 3, "version": 1})
    assert r.status_code == 200, r.text
    _ref(db_session, p, 4, "INDIVIDUAL")  # the register now says 4 공유인
    db_session.commit()
    (row,) = sclient.get(f"{V}/co_owner_count_mismatch").json()["items"]
    assert (row["owner_count"], row["joint_total_count"], row["co_owner_count"]) == (3, 3, 4)


def test_no_reference_or_no_data_never_warns(sclient, admin, db_session):
    _owners, p = _co_owned(db_session, 2)
    q = f.parcel(db_session, "2" * 19, f.owner(db_session, "단독"))
    f.official_list(db_session, p, q)
    _ref(db_session, q)  # checked, V-World had no 공유지연명: NULL count
    _recalc(db_session)
    assert _summary(sclient)["co_owner_count_mismatch"]["count"] == 0


def test_public_land_with_a_private_owner_is_listed(sclient, admin, db_session):
    priv = f.parcel(db_session, "3" * 19, f.owner(db_session, "개인갑"))
    pub = f.parcel(db_session, "4" * 19, f.owner(db_session, "구청", kind=OwnerKind.PUBLIC, agency="종로구"))
    corp = f.parcel(db_session, "5" * 19, f.owner(db_session, "개인을"))
    f.official_list(db_session, priv, pub, corp)
    _ref(db_session, priv, 1, "STATE")
    _ref(db_session, pub, 1, "LOCAL_GOV")
    _ref(db_session, corp, 1, "CORPORATION")
    _recalc(db_session)
    s = _summary(sclient)["public_land_private_owner"]
    assert s["severity"] == "warning" and s["count"] == 1
    (row,) = sclient.get(f"{V}/public_land_private_owner").json()["items"]
    assert row["pnu"] == priv.pnu and row["ownership_class"] == "STATE"
    pid = db_session.scalar(select(Parcel.id).where(Parcel.pnu == priv.pnu))
    assert row["parcel_id"] == str(pid)
    assert AssetType.LAND  # (asset type used by the check)
