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
    f.approve_policy_land(db, target=(1, 2), land=(1, 2))  # (0012) the owner holds land only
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
    for rate in (r["land_rate"], r["building_rate"]):  # a data blocker applies to BOTH rates
        assert OFFICIAL_LIST_UNCONFIRMED in rate["reasons"] and rate["provisional"] is True
        assert rate["official_rate"] is None and rate["target_reached"] is None
    assert r["land_rate"]["intent_rate"] is not None  # the intent rate is not withheld by this blocker
    info = r["data_source"]["official_list"]
    assert info["present"] is True and info["status"] == "UNCONFIRMED"
    assert info["confirmed_at"] is None


def test_confirmed_list_allows_official(db_session):
    _d, snap = _official_world(db_session, confirmed=True)
    r = snap.result
    assert OFFICIAL_LIST_UNCONFIRMED not in r["blockers"], r["blockers"]
    land = r["land_rate"]
    assert land["provisional"] is False and land["official_rate"] == {"num": 1, "den": 1}
    assert land["target_reached"] is True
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
    land = pub["land"]
    assert land["status"] == "PROVISIONAL" and land["official_rate"] is None
    assert "편입 필지 목록 미확인 (잠정)" in land["provisional_reasons"]
    assert pub["building"]["status"] == "UNAVAILABLE"  # no building data: zero denominator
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
    for k in ("building", "land"):
        assert "편입 필지 목록 미확인 (잠정)" not in pub[k]["provisional_reasons"]
    assert pub["land"]["status"] == "OFFICIAL"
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


# ---- list import: 출처 + status reset + rollback -----------------------------------------------
# The user's draft file layout (편입필지_목록_초안_구청미확인.csv): pnu,법정동,지번,지목,면적_m2,출처,구청확인.
# The zone spans 신영동 (1111018600) and 구기동 (1111018200).
USER_HEADER = "pnu,법정동,지번,지목,면적_m2,출처,구청확인"
SINYOUNG = "1111018600102140000"
GUGI = "1111018200100150000"
FILE_SOURCE = "네이버 지적도 + 토지대장 API (자체 작성)"


def _user_csv(*pnus, source=FILE_SOURCE) -> bytes:
    rows = [USER_HEADER] + [
        f"{p},{'구기동' if p.startswith('1111018200') else '신영동'},{int(p[11:15])},대,123.4,{source},N"
        for p in pnus]
    return ("\n".join(rows) + "\n").encode("utf-8")


def _district(db, name="신영동 정비구역"):
    d = District(name=name)
    db.add(d)
    db.commit()
    return d


def _upload(sclient, csrf, d, content, source=None):
    data = {"kind": "district_parcels", "district_id": str(d.id)}
    if source is not None:
        data["parcel_list_source"] = source
    return sclient.post(IMP, files={"file": ("편입필지.csv", content, "text/csv")},
                        data=data, headers={H: csrf})


def _approve(sclient, csrf, bid):
    return sclient.post(f"{IMP}/{bid}/approve", json={"skip_error_rows": False}, headers={H: csrf})


def _rollback(sclient, csrf, bid, force=False):
    return sclient.post(f"{IMP}/{bid}/rollback", json={"force_partial": force}, headers={H: csrf})


def test_users_draft_csv_imports_with_form_source_and_stubs(sclient, as_role, db_session):
    d = _district(db_session)
    csrf = as_role()
    r = _upload(sclient, csrf, d, _user_csv(SINYOUNG, GUGI), source="  자체 작성 초안(구청 미확인)  ")
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["valid"] == 2 and s["error_rows"] == 0, s
    # every extra column is reported by name (visible note); 면적_m2 is NOT mapped to 편입면적
    assert s["ignored_columns"] == ["법정동", "지번", "지목", "면적_m2", "출처", "구청확인"]
    assert s["columns"] == ["pnu"]
    assert s["parcel_list_source"] == "자체 작성 초안(구청 미확인)"  # the form value wins
    assert s["parcel_list_source_from"] == "form"
    r = _approve(sclient, csrf, r.json()["id"])
    assert r.status_code == 200, r.text
    db_session.expire_all()
    pnus = set(db_session.scalars(select(Parcel.pnu)))
    assert {SINYOUNG, GUGI} <= pnus  # Parcel stubs created for the FK (구기동 included)
    areas = db_session.scalars(select(DistrictParcel.included_area_m2)).all()
    assert len(areas) == 2 and all(a is None for a in areas)
    dd = db_session.get(District, d.id)
    assert dd.parcel_list_source == "자체 작성 초안(구청 미확인)"
    assert dd.parcel_list_status == "UNCONFIRMED"


def test_source_is_prefilled_from_the_file_when_the_form_is_empty(sclient, as_role, db_session):
    d = _district(db_session)
    csrf = as_role()
    for form in (None, "", "   "):
        r = _upload(sclient, csrf, d, _user_csv(SINYOUNG), source=form)
        assert r.status_code == 201, r.text
        s = r.json()["summary"]
        assert s["parcel_list_source"] == FILE_SOURCE and s["parcel_list_source_from"] == "file"
        sclient.post(f"{IMP}/{r.json()['id']}/discard", headers={H: csrf})


def test_source_is_required(sclient, as_role, db_session):
    d = _district(db_session)
    csrf = as_role()
    r = _upload(sclient, csrf, d, f"pnu\n{SINYOUNG}\n".encode())
    assert r.status_code == 422 and r.json()["detail"] == "parcel_list_source_required"
    r = _upload(sclient, csrf, d, _user_csv(SINYOUNG, source=""), source="")
    assert r.status_code == 422 and r.json()["detail"] == "parcel_list_source_required"
    r = _upload(sclient, csrf, d, _user_csv(SINYOUNG), source="x" * 501)
    assert r.status_code == 422
    # only the list import takes a source
    r = sclient.post(IMP, files={"file": ("p.csv", f"pnu\n{SINYOUNG}\n".encode(), "text/csv")},
                     data={"kind": "parcels", "parcel_list_source": "x"}, headers={H: csrf})
    assert r.status_code == 422


def _confirm(sclient, csrf, d, note="구청 공문 2026-1"):
    r = sclient.put(f"{D}/{d.id}/parcel-list/confirm", json={"note": note}, headers={H: csrf})
    assert r.status_code == 200, r.text


def test_a_new_list_import_resets_the_confirmation(sclient, as_role, db_session):
    d = _district(db_session)
    csrf = as_role()
    _approve(sclient, csrf, _upload(sclient, csrf, d, _user_csv(SINYOUNG), source="A").json()["id"])
    _confirm(sclient, csrf, d)
    bid = _upload(sclient, csrf, d, _user_csv(GUGI), source="B").json()["id"]
    assert _approve(sclient, csrf, bid).status_code == 200
    db_session.expire_all()
    dd = db_session.get(District, d.id)
    assert (dd.parcel_list_status, dd.parcel_list_source) == ("UNCONFIRMED", "B")
    assert dd.parcel_list_confirmed_at is None and dd.parcel_list_confirm_note is None
    assert dd.parcel_list_confirmed_by is None
    assert OFFICIAL_LIST_UNCONFIRMED in svc.latest_snapshot(db_session).result["blockers"]
    approvals = db_session.scalars(select(AuditLog).where(AuditLog.action == "import.approve")).all()
    assert sorted(a.detail["parcel_list_source"] for a in approvals) == ["A", "B"]
    assert all(a.detail["parcel_list_reset"] is True for a in approvals)


def test_rollback_restores_the_previous_source_and_confirmation(sclient, as_role, db_session):
    d = _district(db_session)
    csrf = as_role()
    _approve(sclient, csrf, _upload(sclient, csrf, d, _user_csv(SINYOUNG), source="A").json()["id"])
    _confirm(sclient, csrf, d, note="공문 A")
    db_session.expire_all()
    before = db_session.get(District, d.id).parcel_list_confirmed_at
    bid = _upload(sclient, csrf, d, _user_csv(GUGI), source="B").json()["id"]
    _approve(sclient, csrf, bid)
    assert _rollback(sclient, csrf, bid).status_code == 200
    db_session.expire_all()
    dd = db_session.get(District, d.id)
    assert (dd.parcel_list_source, dd.parcel_list_status) == ("A", "CONFIRMED")
    assert dd.parcel_list_confirm_note == "공문 A" and dd.parcel_list_confirmed_at == before


def test_rollback_after_a_later_confirmation_leaves_the_list_unconfirmed(sclient, as_role, db_session):
    d = _district(db_session)
    csrf = as_role()
    _approve(sclient, csrf, _upload(sclient, csrf, d, _user_csv(SINYOUNG), source="A").json()["id"])
    bid = _upload(sclient, csrf, d, _user_csv(GUGI), source="B").json()["id"]
    _approve(sclient, csrf, bid)
    _confirm(sclient, csrf, d, note="공문 B")  # confirms the list WITH the B rows
    assert _rollback(sclient, csrf, bid).status_code == 200
    db_session.expire_all()
    dd = db_session.get(District, d.id)
    # the list changed again since that confirmation: it must be confirmed anew
    assert dd.parcel_list_status == "UNCONFIRMED" and dd.parcel_list_confirmed_at is None


def test_confirm_twice_is_409(sclient, as_role, db_session):
    d = _listed_district(db_session, confirmed=True)
    r = sclient.put(f"{D}/{d.id}/parcel-list/confirm", json={"note": "x"}, headers={H: as_role()})
    assert r.status_code == 409 and r.json()["detail"] == "parcel_list_already_confirmed"
