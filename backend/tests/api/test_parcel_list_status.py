"""편입 필지 목록 source + confirmation status (feature: list built by the operator from a
cadastral map + the land register API, not issued by the 구청).

- Every district's list has ``parcel_list_status`` UNCONFIRMED (default) or CONFIRMED.
- While ANY listed district is unconfirmed, blocker OFFICIAL_LIST_UNCONFIRMED keeps the
  result provisional (official rate null, no target verdict).
- Approving a list import sets the source and resets the status to UNCONFIRMED; rolling it
  back restores the previous state when nothing changed since.
- Only SUPER_ADMIN confirms / unconfirms (note 1-500 required), audited, recalculated.
"""
import io

import pytest
from sqlalchemy import select

from app.models import AuditLog, CalculationSnapshot, District, DistrictParcel, Parcel
from app.services import consent_service as svc
from app.services.data_checks import OFFICIAL_LIST_UNCONFIRMED
from tests import factories as f

H = "X-CSRF-Token"
D = "/api/admin/districts"
IMP = "/api/admin/imports"
ROLES = ("SUPER_ADMIN", "ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY")


@pytest.fixture
def as_role(sclient, make_user, full_login):
    made = {}

    def _go(role="SUPER_ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-pl@example.com", role=role)
        return full_login(made[role])

    return _go


def _official_world(db, confirmed):
    """Everything verified, policy approved, all units AGREE + verified: only the list
    status can keep the result provisional."""
    o = f.owner(db, "갑")
    p = f.parcel(db, "1" * 19, o)
    d = f.official_list(db, p, confirmed=confirmed)
    f.approve_policy(db, target=(1, 2))
    svc.rebuild_voter_units(db)
    f.agree_all_verified(db)
    return d, svc.recalculate(db)


# ---- model / calculation ----------------------------------------------------------------------
def test_new_district_is_unconfirmed_without_source(sclient, as_role):
    csrf = as_role()
    r = sclient.post(D, json={"name": "신영동 구역"}, headers={H: csrf})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["parcel_list_status"] == "UNCONFIRMED"
    assert d["parcel_list_source"] is None and d["parcel_list_confirmed_at"] is None
    assert d["parcel_list_confirmed_by"] is None and d["parcel_list_confirm_note"] is None
    assert d["parcel_count"] == 0


def test_unconfirmed_list_blocks_the_official_rate(db_session):
    _d, snap = _official_world(db_session, confirmed=False)
    r = snap.result
    assert OFFICIAL_LIST_UNCONFIRMED in r["blockers"] and OFFICIAL_LIST_UNCONFIRMED in r["reasons"]
    assert r["provisional"] is True
    assert r["official_rate"] is None and r["target_reached"] is None
    assert r["intent_rate"] is not None  # the intent rate is not withheld by this blocker
    info = r["data_source"]["official_list"]
    assert info["present"] is True and info["status"] == "UNCONFIRMED"
    assert info["confirmed_at"] is None


def test_confirmed_list_allows_official(db_session):
    _d, snap = _official_world(db_session, confirmed=True)
    r = snap.result
    assert OFFICIAL_LIST_UNCONFIRMED not in r["blockers"], r["blockers"]
    assert r["provisional"] is False and r["official_rate"] == {"num": 1, "den": 1}
    info = r["data_source"]["official_list"]
    assert info["status"] == "CONFIRMED" and info["confirmed_at"] is not None


def test_no_list_is_missing_not_unconfirmed(db_session):
    f.parcel(db_session, "2" * 19, f.owner(db_session, "을"))
    snap = f.rebuild_and_recalc(db_session)
    assert "OFFICIAL_LIST_MISSING" in snap.result["blockers"]
    assert OFFICIAL_LIST_UNCONFIRMED not in snap.result["blockers"]
    assert snap.result["data_source"]["official_list"]["present"] is False


def test_any_unconfirmed_district_with_parcels_blocks(db_session):
    _d, _snap = _official_world(db_session, confirmed=True)
    d2 = District(name="둘째 구역")
    db_session.add(d2)
    db_session.flush()
    db_session.add(DistrictParcel(district_id=d2.id, parcel_id=f.parcel(db_session, "3" * 19).id))
    db_session.flush()
    assert OFFICIAL_LIST_UNCONFIRMED in svc.recalculate(db_session).result["blockers"]


def test_public_and_dashboard_say_the_list_is_unconfirmed(client, sclient, as_role, db_session):
    from app.api.public import reset_public_cache

    _official_world(db_session, confirmed=False)
    reset_public_cache()
    pub = client.get("/api/public/summary").json()
    assert pub["official_status"] == "PROVISIONAL" and pub["official_rate"] is None
    assert "편입 필지 목록 미확인 (잠정)" in pub["provisional_reasons"]
    reset_public_cache()
    as_role("READ_ONLY")
    snap = sclient.get("/api/admin/dashboard").json()["latest_snapshot"]
    assert OFFICIAL_LIST_UNCONFIRMED in snap["blockers"]
    assert snap["official_list"]["status"] == "UNCONFIRMED"


def test_public_has_no_unconfirmed_reason_once_confirmed(client, db_session):
    from app.api.public import reset_public_cache

    _official_world(db_session, confirmed=True)
    reset_public_cache()
    pub = client.get("/api/public/summary").json()
    assert "편입 필지 목록 미확인 (잠정)" not in pub["provisional_reasons"]
    reset_public_cache()


def test_validation_lists_the_unconfirmed_list_as_a_blocker(sclient, as_role, db_session):
    d, _ = _official_world(db_session, confirmed=False)
    d.parcel_list_source = "네이버 지적도 + 토지대장 API (자체 작성)"
    db_session.flush()
    as_role("READ_ONLY")
    summ = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}
    assert summ["official_list_unconfirmed"]["severity"] == "blocker"
    assert summ["official_list_unconfirmed"]["count"] == 1
    (item,) = sclient.get("/api/admin/validation/official_list_unconfirmed").json()["items"]
    assert item["district_name"] and item["parcel_list_source"].startswith("네이버")
    assert item["parcel_count"] == 1


def test_calculation_export_includes_list_source_and_status(sclient, as_role, db_session):
    d, _ = _official_world(db_session, confirmed=False)
    d.parcel_list_source = "자체 작성 초안"
    db_session.flush()
    svc.recalculate(db_session)
    as_role("ADMIN")
    csv = sclient.get("/api/admin/exports/calculation?format=csv").text
    assert "official_list.status,UNCONFIRMED" in csv
    assert "official_list.source,자체 작성 초안" in csv
    assert OFFICIAL_LIST_UNCONFIRMED in csv


# ---- confirmation endpoint ------------------------------------------------------------------------
def _listed_district(db, confirmed=False):
    o = f.owner(db, "병")
    p = f.parcel(db, "4" * 19, o)
    d = f.official_list(db, p, confirmed=confirmed)
    f.rebuild_and_recalc(db)
    db.commit()  # an API error path (rollback) must not wipe the fixture
    return d


@pytest.mark.parametrize("role", ROLES)
def test_only_super_admin_can_confirm_or_unconfirm(sclient, as_role, db_session, role):
    d = _listed_district(db_session)
    csrf = as_role(role)
    url = f"{D}/{d.id}/parcel-list"
    r = sclient.put(f"{url}/confirm", json={"note": "구청 공문 2026-123 (2026-11-27)"},
                    headers={H: csrf})
    assert r.status_code == (200 if role == "SUPER_ADMIN" else 403), r.text
    r = sclient.put(f"{url}/unconfirm", json={}, headers={H: csrf})
    assert r.status_code == (200 if role == "SUPER_ADMIN" else 403), r.text


def test_confirm_requires_csrf(sclient, as_role, db_session):
    d = _listed_district(db_session)
    as_role()
    r = sclient.put(f"{D}/{d.id}/parcel-list/confirm", json={"note": "x"})
    assert r.status_code == 403


@pytest.mark.parametrize("body", [{}, {"note": ""}, {"note": "   "}, {"note": "x" * 501},
                                  {"note": None}, {"note": "ok", "extra": 1}])
def test_confirm_needs_a_note_of_1_to_500(sclient, as_role, db_session, body):
    d = _listed_district(db_session)
    r = sclient.put(f"{D}/{d.id}/parcel-list/confirm", json=body, headers={H: as_role()})
    assert r.status_code == 422, r.text
    db_session.expire_all()
    assert db_session.get(District, d.id).parcel_list_status == "UNCONFIRMED"


def test_confirm_records_who_when_note_audits_and_recalculates(sclient, as_role, db_session):
    d = _listed_district(db_session)
    n0 = len(db_session.scalars(select(CalculationSnapshot)).all())
    csrf = as_role()
    r = sclient.put(f"{D}/{d.id}/parcel-list/confirm", json={"note": "  구청 공문 2026-123  "},
                    headers={H: csrf})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["parcel_list_status"] == "CONFIRMED"
    assert out["parcel_list_confirm_note"] == "구청 공문 2026-123"
    assert out["parcel_list_confirmed_at"] and out["parcel_list_confirmed_by"]
    assert out["parcel_list_confirmed_by_email"] == "super_admin-pl@example.com"
    snaps = db_session.scalars(select(CalculationSnapshot).order_by(
        CalculationSnapshot.created_at)).all()
    assert len(snaps) == n0 + 1
    assert OFFICIAL_LIST_UNCONFIRMED not in snaps[-1].result["blockers"]
    (a,) = db_session.scalars(select(AuditLog).where(
        AuditLog.action == "district.parcel_list.confirm")).all()
    assert a.target == f"district:{d.id}" and a.detail["note"] == "구청 공문 2026-123"
    assert a.detail["parcel_count"] == 1

    r = sclient.put(f"{D}/{d.id}/parcel-list/unconfirm", json={"note": "재확인 필요"},
                    headers={H: csrf})
    assert r.status_code == 200 and r.json()["parcel_list_status"] == "UNCONFIRMED"
    assert r.json()["parcel_list_confirmed_at"] is None
    assert r.json()["parcel_list_confirm_note"] is None
    latest = svc.latest_snapshot(db_session)
    assert OFFICIAL_LIST_UNCONFIRMED in latest.result["blockers"]
    assert db_session.scalars(select(AuditLog).where(
        AuditLog.action == "district.parcel_list.unconfirm")).one().detail["note"] == "재확인 필요"


def test_confirm_refused_for_an_empty_list_and_unknown_district(sclient, as_role, db_session):
    d = District(name="빈 구역")
    db_session.add(d)
    db_session.commit()
    csrf = as_role()
    r = sclient.put(f"{D}/{d.id}/parcel-list/confirm", json={"note": "x"}, headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "parcel_list_empty"
    r = sclient.put(f"{D}/00000000-0000-0000-0000-000000000000/parcel-list/confirm",
                    json={"note": "x"}, headers={H: csrf})
    assert r.status_code == 404


def test_confirm_twice_is_409(sclient, as_role, db_session):
    d = _listed_district(db_session, confirmed=True)
    r = sclient.put(f"{D}/{d.id}/parcel-list/confirm", json={"note": "x"}, headers={H: as_role()})
    assert r.status_code == 409 and r.json()["detail"] == "parcel_list_already_confirmed"
