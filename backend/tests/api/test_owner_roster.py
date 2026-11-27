"""(item U) 토지등소유자 명부 가져오기 (kind ``owner_roster``).

All names are synthetic test values. The world: lots in 신영동 (listed = in scope) and 구기동
(not listed), a 가빌라 with 호 '2층302호' (가동) and '101', a standalone building, a land-only lot.
"""
import uuid
import json

import pytest
from sqlalchemy import func, select

from app.engine.types import Intent
from app.models import (
    AuditLog,
    ConsentHistory,
    ImportBatch,
    Owner,
    OwnerConsent,
    Ownership,
)
from app.models import AssetType
from app.services import consent_service as svc
from app.services import roster_import as roster
from app.services.unit_labels import norm_dong, norm_ho
from tests import factories as f

H = "X-CSRF-Token"
URL = "/api/admin/imports"
A = "/api/admin/assets"
SY, GG = "1111018300", "1111018400"  # synthetic 법정동 codes: 신영동, 구기동
HEAD = ["소유자명", "소유자 종류", "지번", "건물", "동", "호", "소유 정보 검증", "동의 의사", "동의서 제출"]


def pnu(code, bon, bu=0, san=False):
    return f"{code}{'2' if san else '1'}{bon:04d}{bu:04d}"


def csv_bytes(header, rows) -> bytes:
    lines = [",".join(header)] + [",".join(str(c) for c in r) for r in rows]
    return ("\n".join(lines) + "\n").encode("utf-8")


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-ros@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


@pytest.fixture
def world(db_session):
    db = db_session
    w = {}
    w["lot_villa"] = f.parcel(db, pnu(SY, 214, 23), address="서울특별시 종로구 신영동 214-23")
    w["lot_big"] = f.parcel(db, pnu(SY, 2140, 23), address="서울특별시 종로구 신영동 2140-23")
    w["lot_house"] = f.parcel(db, pnu(SY, 214, 2), address="서울특별시 종로구 신영동 214-2")
    w["lot_land"] = f.parcel(db, pnu(SY, 215), address="서울특별시 종로구 신영동 215")
    w["lot_stub"] = f.parcel(db, pnu(SY, 216, 1))  # a 편입 필지 stub: no address yet
    w["lot_gg"] = f.parcel(db, pnu(GG, 214, 23), address="서울특별시 종로구 구기동 214-23")
    f.official_list(db, w["lot_villa"], w["lot_big"], w["lot_house"], w["lot_land"], w["lot_stub"])
    w["villa"] = f.building(db, "R-VILLA", w["lot_villa"], name="가빌라")
    w["house"] = f.building(db, "R-HOUSE", w["lot_house"], name="단독주택")
    w["u302"] = f.unit(db, w["villa"], "2층302호", dong="가동")
    w["u101"] = f.unit(db, w["villa"], "101", dong="가동")
    f.rebuild_and_recalc(db)
    db.commit()
    return w


@pytest.fixture
def up(sclient):
    def _up(csrf, content, filename="roster.csv", column_map=None, ctype="text/csv"):
        data = {"kind": "owner_roster"}
        if column_map is not None:
            data["column_map"] = json.dumps(column_map)
        return sclient.post(URL, files={"file": (filename, content, ctype)}, data=data,
                            headers={H: csrf})

    return _up


def rows_of(sclient, bid, flt="all"):
    r = sclient.get(f"{URL}/{bid}/roster-rows", params={"filter": flt, "page_size": 200})
    assert r.status_code == 200, r.text
    return {i["row"]: i for i in r.json()["items"]}


def approve(sclient, csrf, bid, skip=False):
    return sclient.post(f"{URL}/{bid}/approve", json={"skip_error_rows": skip}, headers={H: csrf})


def decide(sclient, csrf, bid, rows=None, groups=None):
    return sclient.post(f"{URL}/{bid}/roster-decisions",
                        json={"rows": rows or {}, "groups": groups or {}}, headers={H: csrf})


def provisional(sclient, csrf, unit):
    r = sclient.post(f"{A}/units/{unit.id}/provisional-owner", headers={H: csrf})
    assert r.status_code == 201, r.text
    return r.json()


def put_intent(sclient, csrf, owner_id, intent):
    c = sclient.get(f"/api/admin/consents/owners/{owner_id}").json()["consent"]
    r = sclient.put(f"/api/admin/consents/owners/{owner_id}",
                    json={"intent": intent, "version": c["version"]}, headers={H: csrf})
    assert r.status_code == 200, r.text


def count(db, model, *where):
    stmt = select(func.count()).select_from(model)
    for w in where:
        stmt = stmt.where(w)
    return db.scalar(stmt)


# ---- normalisers and lot parsing ----------------------------------------------------------
def test_unit_label_normalisers():
    assert norm_ho("2층302호") == norm_ho("302") == norm_ho(" 302 호") == norm_ho("0302") == "302"
    assert norm_ho("B01") == "b01" and norm_ho("지하1층01호") == "1"
    assert norm_dong("가동") == norm_dong("가") == norm_dong(" 가 동 ") == "가"
    assert norm_dong("101동") == "101" and norm_dong("") == ""


def test_parse_lot_reads_dong_san_bon_bu_and_pnu():
    assert roster.parse_lot("신영동 214-23") == {"dong": "신영동", "san": False, "bon": 214, "bu": 23}
    assert roster.parse_lot("214-23") == {"dong": None, "san": False, "bon": 214, "bu": 23}
    assert roster.parse_lot("서울특별시 종로구 신영동 산 12") == {"dong": "신영동", "san": True, "bon": 12, "bu": 0}
    assert roster.parse_lot("신영동214번지") == {"dong": "신영동", "san": False, "bon": 214, "bu": 0}
    assert roster.parse_lot(pnu(SY, 214, 23)) == {"pnu": pnu(SY, 214, 23)}
    assert roster.parse_lot("어딘가") is None


# ---- matching ---------------------------------------------------------------------------------
def test_matching_statuses_exact_bon_bubeon_and_dong(sclient, login_as, up, world):
    csrf = login_as()
    rows = [
        ["가상갑", "개인", "신영동 214-23", "", "", "", "", "", ""],    # 2 LAND MATCHED (신영동 only)
        ["가상을", "개인", "214-23", "", "", "", "", "", ""],           # 3 AMBIGUOUS 신영동 / 구기동
        ["가상병", "개인", "구기동 214-23", "", "", "", "", "", ""],    # 4 OUTSIDE_SCOPE (not listed)
        ["가상정", "개인", "신영동 214", "", "", "", "", "", ""],       # 5 NOT_FOUND: 214 != 214-x / 2140
        ["가상무", "개인", "신영동 2140-23", "", "", "", "", "", ""],   # 6 the 2140 lot, not 214
        ["가상기", "개인", "신영동 216-1", "", "", "", "", "", ""],     # 7 stub lot: 동 from the PNU code
        ["가상경", "개인", pnu(SY, 215), "", "", "", "", "", ""],      # 8 PNU 19 digits
        ["가상신", "개인", "", "가빌라", "가", "302", "", "", ""],       # 9 UNIT by name + 동 + 호
        ["가상임", "개인", "신영동 214-2", "단독주택", "", "", "", "", ""],  # 10 BUILDING
        ["가상계", "개인", "", "R-VILLA", "", "999", "", "", ""],        # 11 unit NOT_FOUND
    ]
    r = up(csrf, csv_bytes(HEAD, rows))
    assert r.status_code == 201, r.text
    s = r.json()["summary"]["roster"]["statuses"]
    items = rows_of(sclient, r.json()["id"])
    st = {k: v["status"] for k, v in items.items()}
    assert st == {2: "MATCHED_LAND", 3: "AMBIGUOUS", 4: "OUTSIDE_SCOPE", 5: "NOT_FOUND",
                  6: "MATCHED_LAND", 7: "MATCHED_LAND", 8: "MATCHED_LAND", 9: "MATCHED_UNIT",
                  10: "MATCHED_BUILDING", 11: "NOT_FOUND"}
    assert s["MATCHED_LAND"] == 4 and s["AMBIGUOUS"] == 1
    w = world
    assert items[2]["asset"]["key"] == f"LAND:{w['lot_villa'].id}"
    assert items[6]["asset"]["key"] == f"LAND:{w['lot_big'].id}"
    assert items[7]["asset"]["key"] == f"LAND:{w['lot_stub'].id}"
    assert items[9]["asset"]["key"] == f"UNIT:{w['u302'].id}"
    assert {c["key"] for c in items[3]["candidates"]} == {f"LAND:{w['lot_villa'].id}", f"LAND:{w['lot_gg'].id}"}
    assert {c["label"] for c in items[3]["candidates"]} == {"신영동 214-23", "구기동 214-23"}
    assert {c["in_scope"] for c in items[3]["candidates"]} == {True, False}
    assert items[3]["action"] == "SKIP" and items[3]["review"][0]["code"] == "AMBIGUOUS"


def test_ambiguous_row_is_resolved_by_picking_a_candidate(sclient, login_as, up, world):
    csrf = login_as()
    r = up(csrf, csv_bytes(HEAD, [["가상을", "개인", "214-23", "", "", "", "", "", ""]]))
    bid = r.json()["id"]
    assert r.json()["summary"]["roster"]["review_rows"] == 1
    # a key that is not a candidate is ignored
    bad = decide(sclient, csrf, bid, rows={"2": {"asset": f"LAND:{world['lot_land'].id}"}})
    assert bad.status_code == 200 and bad.json()["summary"]["roster"]["review_rows"] == 1
    ok = decide(sclient, csrf, bid, rows={"2": {"asset": f"LAND:{world['lot_villa'].id}"}})
    assert ok.json()["summary"]["roster"]["review_rows"] == 0
    assert rows_of(sclient, bid)[2]["status"] == "MATCHED_LAND"


# ---- owner identity ---------------------------------------------------------------------------
def test_same_person_on_several_unowned_assets_is_one_new_owner(sclient, login_as, up, world, db_session):
    csrf = login_as()
    rows = [["가상다물", "개인", "신영동 215", "", "", "", "예", "동의", "예"],
            ["가상 다물", "개인", "", "단독주택", "", "", "", "동의", ""]]
    r = up(csrf, csv_bytes(HEAD, rows))
    s = r.json()["summary"]["roster"]
    assert s["new_owners"] == 1 and s["ownerships_new"] == 2 and s["consents_to_apply"] == 1
    a = approve(sclient, csrf, r.json()["id"])
    assert a.status_code == 200, a.text
    owners = db_session.scalars(select(Owner).where(Owner.display_name == "가상다물")).all()
    assert len(owners) == 1
    o = owners[0]
    owns = {(x.asset_type, x.asset_id, x.verified) for x in db_session.scalars(
        select(Ownership).where(Ownership.owner_id == o.id))}
    assert (AssetType.LAND, world["lot_land"].id, True) in owns
    assert (AssetType.BUILDING, world["house"].id, False) in owns
    rec = f.owner_consent(db_session, o)
    assert rec.intent == Intent.AGREE and rec.document_submitted is True
    # one owner in both populations (the land-only lot -> 토지, the building -> 건물)
    pops = {u.population for u in svc.owner_unit_rows(db_session, o.id)}
    assert pops == {"BUILDING", "LAND"}
    snap = svc.summary_of(svc.latest_snapshot(db_session))
    assert snap["building_rate"]["intent_agree"] == 1 and snap["land_rate"]["intent_agree"] == 1


def test_existing_owner_name_needs_an_explicit_choice(sclient, login_as, up, world, db_session):
    csrf = login_as()
    real = f.owner(db_session, "가상기존")
    f.own(db_session, real, AssetType.LAND, world["lot_villa"])
    db_session.commit()
    r = up(csrf, csv_bytes(HEAD, [["가상 기존", "개인", "신영동 215", "", "", "", "", "", ""]]))
    bid = r.json()["id"]
    s = r.json()["summary"]["roster"]
    assert s["decisions_required"] == 1 and s["review_rows"] == 1
    item = rows_of(sclient, bid)[2]
    assert item["review"][0]["code"] == "OWNER_DECISION"
    assert [e["id"] for e in item["existing"]] == [str(real.id)]
    a = approve(sclient, csrf, bid, skip=True)
    assert a.status_code == 409 and a.json()["detail"]["message"] == "roster_decisions_required"
    d = decide(sclient, csrf, bid, groups={item["group"]: str(real.id)})
    assert d.status_code == 200 and d.json()["summary"]["roster"]["decisions_required"] == 0
    assert d.json()["summary"]["roster"]["existing_owners"] == 1
    assert approve(sclient, csrf, bid).status_code == 200
    assert count(db_session, Owner, Owner.display_name.in_(["가상기존", "가상 기존"])) == 1
    assert db_session.scalar(select(Ownership.owner_id).where(
        Ownership.asset_id == world["lot_land"].id)) == real.id


def test_existing_owner_choice_new_creates_a_second_owner(sclient, login_as, up, world, db_session):
    csrf = login_as()
    f.owner(db_session, "가상동명")
    db_session.commit()
    r = up(csrf, csv_bytes(HEAD, [["가상동명", "개인", "신영동 215", "", "", "", "", "", ""]]))
    bid = r.json()["id"]
    g = rows_of(sclient, bid)[2]["group"]
    d = decide(sclient, csrf, bid, groups={g: "new"})
    assert d.json()["summary"]["roster"]["new_owners"] == 1
    assert d.json()["summary"]["roster"]["same_name_owners"] == 2
    assert approve(sclient, csrf, bid).status_code == 200
    assert count(db_session, Owner, Owner.display_name == "가상동명") == 2


def test_owner_ref_column_matches_the_existing_external_key(sclient, login_as, up, world, db_session):
    csrf = login_as()
    o = f.owner(db_session, "가상키", external_key="K-77")
    db_session.commit()
    head = HEAD + ["소유자 식별(내부 번호)"]
    r = up(csrf, csv_bytes(head, [["가상키", "개인", "신영동 215", "", "", "", "", "", "", "K-77"]]))
    s = r.json()["summary"]["roster"]
    assert s["decisions_required"] == 0 and s["existing_owners"] == 1
    assert approve(sclient, csrf, r.json()["id"]).status_code == 200
    assert db_session.scalar(select(Ownership.owner_id).where(
        Ownership.asset_id == world["lot_land"].id)) == o.id


# ---- provisional owners -------------------------------------------------------------------------
def test_provisional_owner_is_renamed_in_place_and_keeps_its_consent(
        sclient, login_as, up, world, db_session):
    csrf = login_as()
    p = provisional(sclient, csrf, world["u302"])
    pid = p["owner_id"]
    put_intent(sclient, csrf, pid, "AGREE")
    db_session.expire_all()
    rec = db_session.scalar(select(OwnerConsent).where(OwnerConsent.owner_id == pid))
    version, hist = rec.version, count(db_session, ConsentHistory, ConsentHistory.owner_id == pid)
    vids = {u.voter_id for u in svc.owner_unit_rows(db_session, pid)}
    r = up(csrf, csv_bytes(HEAD, [["가상확정", "개인", "", "가빌라", "가동", "2층302호", "예", "", ""]]))
    s = r.json()["summary"]["roster"]
    assert s["renamed_provisional"] == 1 and s["new_owners"] == 0
    item = rows_of(sclient, r.json()["id"])[2]
    assert item["action"] == "RENAME" and item["provisional_name"].endswith("소유자(미확인)")
    assert approve(sclient, csrf, r.json()["id"]).status_code == 200
    db_session.expire_all()
    o = db_session.get(Owner, uuid.UUID(pid))
    assert o.display_name == "가상확정" and o.is_provisional is False
    rec = db_session.scalar(select(OwnerConsent).where(OwnerConsent.owner_id == pid))
    assert rec.intent == Intent.AGREE and rec.version == version  # the consent is untouched
    assert count(db_session, ConsentHistory, ConsentHistory.owner_id == pid) == hist
    assert {u.voter_id for u in svc.owner_unit_rows(db_session, pid)} == vids
    unit_own = db_session.scalar(select(Ownership).where(Ownership.owner_id == o.id,
                                                         Ownership.asset_type == AssetType.UNIT))
    assert unit_own.verified is True  # 소유 정보 검증 = 예
    assert count(db_session, Owner, Owner.display_name == "가상확정") == 1  # no new owner


def test_same_person_on_several_provisional_assets_is_not_merged(
        sclient, login_as, up, world, db_session):
    """User decision: no merge here. Each provisional owner is renamed in place; the two owners
    with one name are left to the duplicate-names warning (a later merge feature)."""
    csrf = login_as()
    p1 = provisional(sclient, csrf, world["u302"])["owner_id"]
    p2 = provisional(sclient, csrf, world["u101"])["owner_id"]
    put_intent(sclient, csrf, p1, "AGREE")
    put_intent(sclient, csrf, p2, "DISAGREE")
    rows = [["가상둘", "개인", "", "가빌라", "가", "302", "", "", ""],
            ["가상둘", "개인", "", "가빌라", "가", "101", "", "", ""]]
    r = up(csrf, csv_bytes(HEAD, rows))
    s = r.json()["summary"]["roster"]
    assert s["renamed_provisional"] == 2 and s["new_owners"] == 0
    assert s["same_name_owners"] == 2
    assert "merged" not in json.dumps(s)
    assert approve(sclient, csrf, r.json()["id"]).status_code == 200
    db_session.expire_all()
    owners = db_session.scalars(select(Owner).where(Owner.display_name == "가상둘")).all()
    assert {str(o.id) for o in owners} == {p1, p2}
    intents = {str(c.owner_id): c.intent for c in db_session.scalars(select(OwnerConsent))}
    assert intents[p1] == Intent.AGREE and intents[p2] == Intent.DISAGREE  # never changed
    # the existing '같은 사람인가요?' lookup (and the duplicate_owner_names warning) finds both
    same = sclient.get("/api/admin/people/owners", params={"same_name": "가상둘"}).json()
    assert same["total"] == 2


def test_two_roster_persons_on_one_provisional_asset_need_a_choice(
        sclient, login_as, up, world, db_session):
    csrf = login_as()
    pid = provisional(sclient, csrf, world["u302"])["owner_id"]
    rows = [["가상공유일", "개인", "", "가빌라", "가", "302", "", "", ""],
            ["가상공유이", "개인", "", "가빌라", "가", "302", "", "", ""]]
    r = up(csrf, csv_bytes(HEAD, rows))
    bid = r.json()["id"]
    items = rows_of(sclient, bid)
    assert {i["review"][0]["code"] for i in items.values()} == {"CO_OWNED_PROVISIONAL"}
    d = decide(sclient, csrf, bid, rows={"3": {"stand_in": True}})
    s = d.json()["summary"]["roster"]
    assert s["renamed_provisional"] == 1 and s["new_owners"] == 1 and s["review_rows"] == 0
    assert approve(sclient, csrf, bid).status_code == 200
    db_session.expire_all()
    assert db_session.get(Owner, uuid.UUID(pid)).display_name == "가상공유이"


def test_roster_intent_never_overrides_a_recorded_intent(sclient, login_as, up, world, db_session):
    csrf = login_as()
    pid = provisional(sclient, csrf, world["u302"])["owner_id"]
    put_intent(sclient, csrf, pid, "DISAGREE")
    r = up(csrf, csv_bytes(HEAD, [["가상변경", "개인", "", "가빌라", "가", "302", "", "동의", ""]]))
    s = r.json()["summary"]["roster"]
    assert s["consents_to_apply"] == 0 and s["intent_notes"] == 1
    item = rows_of(sclient, r.json()["id"])[2]
    assert [n["code"] for n in item["notes"]] == ["INTENT_DIFFERS"]
    assert s["note_rows"] == 1  # applied (이름 확정) but listed under 확인 필요 as well
    assert 2 in rows_of(sclient, r.json()["id"], "review") and not rows_of(sclient, r.json()["id"], "ok")
    assert approve(sclient, csrf, r.json()["id"]).status_code == 200
    db_session.expire_all()
    rec = db_session.scalar(select(OwnerConsent).where(OwnerConsent.owner_id == pid))
    assert rec.intent == Intent.DISAGREE


def test_other_real_owner_is_review_unless_applied(sclient, login_as, up, world, db_session):
    csrf = login_as()
    other = f.owner(db_session, "가상선점")
    f.own(db_session, other, AssetType.LAND, world["lot_land"])
    db_session.commit()
    r = up(csrf, csv_bytes(HEAD, [["가상추가", "개인", "신영동 215", "", "", "", "", "", ""]]))
    bid = r.json()["id"]
    assert rows_of(sclient, bid, "review")[2]["review"][0]["code"] == "OTHER_OWNER"
    d = decide(sclient, csrf, bid, rows={"2": {"action": "apply"}})
    assert d.json()["summary"]["roster"]["ownerships_new"] == 1
    assert approve(sclient, csrf, bid).status_code == 200
    assert count(db_session, Ownership, Ownership.asset_id == world["lot_land"].id) == 2


# ---- approve gate, rollback ------------------------------------------------------------------
def test_review_rows_need_skip_and_data_change_is_detected(sclient, login_as, up, world, db_session):
    csrf = login_as()
    rows = [["가상갑", "개인", "신영동 215", "", "", "", "", "", ""],
            ["가상없음", "개인", "신영동 999", "", "", "", "", "", ""]]
    r = up(csrf, csv_bytes(HEAD, rows))
    bid = r.json()["id"]
    a = approve(sclient, csrf, bid)
    assert a.status_code == 409 and a.json()["detail"]["error_rows"] == 1
    # the data changes after the preview: someone assigns the lot by hand
    o = f.owner(db_session, "가상수동")
    f.own(db_session, o, AssetType.LAND, world["lot_land"])
    db_session.commit()
    a = approve(sclient, csrf, bid, skip=True)
    assert a.status_code == 409 and a.json()["detail"]["message"] == "roster_changed"
    d = decide(sclient, csrf, bid)  # refresh: re-plan against the current data
    assert d.json()["summary"]["roster"]["review_rows"] == 2


def test_rollback_restores_renames_owners_ownerships_and_consents(
        sclient, login_as, up, world, db_session):
    csrf = login_as()
    pid = provisional(sclient, csrf, world["u302"])["owner_id"]
    db_session.expire_all()
    p_before = db_session.get(Owner, uuid.UUID(pid))
    old_name = p_before.display_name
    before = {
        "owners": count(db_session, Owner), "ownerships": count(db_session, Ownership),
        "consents": count(db_session, OwnerConsent),
        "units": {u.voter_id for u in f.units_of(db_session)},
    }
    snap_before = svc.summary_of(svc.latest_snapshot(db_session))
    rows = [["가상복원", "개인", "", "가빌라", "가", "302", "예", "동의", ""],   # rename + intent
            ["가상새로", "개인", "신영동 215", "", "", "", "", "동의", ""],     # new owner + intent
            ["가상호주", "개인", "", "가빌라", "가", "101", "", "", ""]]          # new 호 owner + 대지권
    r = up(csrf, csv_bytes(HEAD, rows))
    bid = r.json()["id"]
    a = approve(sclient, csrf, bid)
    assert a.status_code == 200, a.text
    applied = a.json()["summary"]["applied"]
    assert applied["renamed_provisional"] == 1 and applied["new_owners"] == 2
    assert applied["consents_applied"] == 2 and applied["land_shares_added"] == 1
    audit = db_session.scalar(select(AuditLog).where(AuditLog.action == "import.approve"))
    assert "가상" not in json.dumps(audit.detail, ensure_ascii=False)  # counts only
    snap = svc.summary_of(svc.latest_snapshot(db_session))
    assert snap["building_rate"]["intent_agree"] == snap_before["building_rate"]["intent_agree"] + 1
    assert snap["land_rate"]["intent_agree"] == snap_before["land_rate"]["intent_agree"] + 1
    rb = sclient.post(f"{URL}/{bid}/rollback", json={"force_partial": False}, headers={H: csrf})
    assert rb.status_code == 200, rb.text
    db_session.expire_all()
    p = db_session.get(Owner, uuid.UUID(pid))
    assert p.display_name == old_name and p.is_provisional is True
    assert db_session.scalar(select(OwnerConsent.intent).where(OwnerConsent.owner_id == p.id)) == Intent.UNKNOWN
    assert db_session.scalar(select(Ownership.verified).where(
        Ownership.owner_id == p.id, Ownership.asset_type == AssetType.UNIT)) is False
    assert count(db_session, Owner) == before["owners"]
    assert count(db_session, Ownership) == before["ownerships"]
    assert count(db_session, OwnerConsent) == before["consents"]
    assert {u.voter_id for u in f.units_of(db_session)} == before["units"]
    snap_after = svc.summary_of(svc.latest_snapshot(db_session))
    for k in ("building_rate", "land_rate"):
        assert snap_after[k]["intent_agree"] == snap_before[k]["intent_agree"]
        assert snap_after[k]["denominator"] == snap_before[k]["denominator"]
    assert db_session.get(ImportBatch, uuid.UUID(bid)).parsed_rows == []


def test_rollback_is_refused_when_something_changed_since(sclient, login_as, up, world, db_session):
    csrf = login_as()
    pid = provisional(sclient, csrf, world["u302"])["owner_id"]
    r = up(csrf, csv_bytes(HEAD, [["가상변심", "개인", "", "가빌라", "가", "302", "", "", ""]]))
    bid = r.json()["id"]
    assert approve(sclient, csrf, bid).status_code == 200
    put_intent(sclient, csrf, pid, "AGREE")  # 이름 확정 owner gets a new consent afterwards
    sclient.put(f"/api/admin/people/owners/{pid}", json={"display_name": "가상수정"}, headers={H: csrf})
    for force in (False, True):  # never partial for this kind
        rb = sclient.post(f"{URL}/{bid}/rollback", json={"force_partial": force}, headers={H: csrf})
        assert rb.status_code == 409
        d = rb.json()["detail"]
        assert d["message"] == "rollback conflicts" and d["partial_allowed"] is False
        assert {c["table"] for c in d["conflicts"]} == {"owners"}
    db_session.expire_all()
    assert db_session.get(Owner, uuid.UUID(pid)).display_name == "가상수정"


# ---- privacy, forbidden columns, injection, RBAC, limits -----------------------------------------
@pytest.mark.parametrize("header", ["주민등록번호", "주민번호", "생년월일", "birth_date", "RRN"])
def test_personal_id_columns_are_refused_and_never_stored(sclient, login_as, up, world, db_session, header):
    csrf = login_as()
    value = "900101-1234567" if header != "생년월일" else "1990-01-01"
    r = up(csrf, csv_bytes(["소유자명", "지번", header], [["가상식별", "신영동 215", value]]))
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["error_rows"] == 1 and s["errors"][0]["field"] == "personal_id"
    assert value not in r.text
    b = db_session.get(ImportBatch, uuid.UUID(r.json()["id"]))
    assert value not in json.dumps(b.parsed_rows, ensure_ascii=False)
    assert value not in json.dumps(b.summary, ensure_ascii=False)


def test_resident_number_shaped_value_in_a_cell_is_refused(sclient, login_as, up, world, db_session):
    csrf = login_as()
    r = up(csrf, csv_bytes(["소유자명", "지번"], [["가상 9001011234567", "신영동 215"]]))
    s = r.json()["summary"]
    assert s["error_rows"] == 1 and any(e["field"] == "personal_id" for e in s["errors"])
    b = db_session.get(ImportBatch, uuid.UUID(r.json()["id"]))
    assert "9001011234567" not in json.dumps(b.parsed_rows)


def test_review_csv_is_formula_safe_and_has_no_names(sclient, login_as, up, world, db_session):
    csrf = login_as()
    f.building(db_session, "R-EVIL1", world["lot_land"], name="=HYPERLINK(1)")
    f.building(db_session, "R-EVIL2", world["lot_land"], name="+cmd")
    db_session.commit()
    head = HEAD + ["자산 구분"]
    rows = [["=가상수식", "개인", "신영동 215", "", "", "", "", "", "", "토지"],  # 2 LAND, OK
            ["가상건물", "개인", "신영동 215", "", "", "", "", "", "", "건물"]]   # 3 two buildings
    r = up(csrf, csv_bytes(head, rows))
    bid = r.json()["id"]
    assert rows_of(sclient, bid)[3]["status"] == "AMBIGUOUS"
    csv_text = sclient.get(f"{URL}/{bid}/errors.csv").content.decode("utf-8-sig")
    assert "AMBIGUOUS" in csv_text
    for line in csv_text.splitlines():
        for cell in line.split(","):
            assert not cell.lstrip('"').startswith(("=", "+", "@", "-")), line
    assert "가상" not in csv_text


def test_rbac_data_entry_previews_with_masked_names_but_cannot_approve(
        sclient, login_as, up, world, db_session):
    csrf = login_as("DATA_ENTRY")
    head = HEAD + ["연락처"]
    r = up(csrf, csv_bytes(head, [["가상권한", "개인", "신영동 215", "", "", "", "", "", "", "010-1111-2222"]]))
    assert r.status_code == 201
    assert r.json()["summary"]["errors"][0]["message"].startswith("column requires ADMIN")
    r = up(csrf, csv_bytes(HEAD, [["가상권한", "개인", "신영동 215", "", "", "", "", "", ""]]))
    bid = r.json()["id"]
    item = rows_of(sclient, bid)[2]
    assert item["name"] == "가**한"
    assert "가상권한" not in sclient.get(f"{URL}/{bid}/roster-rows").text
    assert decide(sclient, csrf, bid).status_code == 200  # DATA_ENTRY may resolve choices
    assert approve(sclient, csrf, bid).status_code == 403
    # CSRF: no token -> refused
    assert sclient.post(f"{URL}/{bid}/roster-decisions", json={}).status_code == 403
    csrf = login_as("READ_ONLY")
    assert rows_of(sclient, bid)[2]["name"] == "가**한"
    assert decide(sclient, csrf, bid).status_code == 403
    csrf = login_as("ADMIN")
    assert rows_of(sclient, bid)[2]["name"] == "가상권한"
    assert approve(sclient, csrf, bid).status_code == 200


def test_admin_contact_is_encrypted_and_never_returned(sclient, login_as, up, world, db_session):
    csrf = login_as()
    head = HEAD + ["연락처"]
    phone = "010-5555-0123"
    r = up(csrf, csv_bytes(head, [["가상연락", "개인", "신영동 215", "", "", "", "", "", "", phone]]))
    assert phone not in r.text and phone not in sclient.get(f"{URL}/{r.json()['id']}/roster-rows").text
    b = db_session.get(ImportBatch, uuid.UUID(r.json()["id"]))
    assert phone not in json.dumps(b.parsed_rows)
    assert approve(sclient, csrf, r.json()["id"]).status_code == 200
    o = db_session.scalar(select(Owner).where(Owner.display_name == "가상연락"))
    from app.security import crypto
    assert o.contact_encrypted and crypto.decrypt(o.contact_encrypted) == phone


def test_limits_and_file_type(sclient, login_as, up, world):
    csrf = login_as()
    big = b"a" * (5 * 1024 * 1024 + 1)
    assert up(csrf, big).status_code == 413
    assert up(csrf, b"x", filename="roster.txt").status_code == 422
    assert up(csrf, b"PK\x03\x04garbage", filename="roster.xlsx").status_code == 422
    r = up(csrf, csv_bytes(["지번"], [["신영동 215"]]))
    assert r.status_code == 422 and "display_name" in r.text


def test_whereabouts_needs_a_reason_and_admin(sclient, login_as, up, world):
    head = ["소유자명", "지번", "소재불명", "사유"]
    csrf = login_as()
    r = up(csrf, csv_bytes(head, [["가상소재", "신영동 215", "예", ""]]))
    assert r.json()["summary"]["errors"][0]["field"] == "whereabouts_note"
    csrf = login_as("DATA_ENTRY")
    r = up(csrf, csv_bytes(head, [["가상소재", "신영동 215", "예", "반송"]]))
    assert any(e["field"] == "whereabouts_unknown" for e in r.json()["summary"]["errors"])


def test_existing_kinds_still_work(sclient, login_as, world):
    csrf = login_as()
    data = "pnu,address\n1111018300102170000,addr\n".encode()
    r = sclient.post(URL, files={"file": ("p.csv", data, "text/csv")}, data={"kind": "parcels"},
                     headers={H: csrf})
    assert r.status_code == 201 and r.json()["summary"]["valid"] == 1
    assert sclient.get(f"{URL}/{r.json()['id']}/roster-rows").status_code == 422
    assert decide(sclient, csrf, r.json()["id"]).status_code == 409


def test_sample_file_previews_cleanly(sclient, login_as, up, world):
    import os
    from pathlib import Path

    root = Path(os.environ.get("REPO_ROOT") or Path(__file__).resolve().parents[3])
    p = root / "docs" / "samples" / "owner-roster-sample.csv"
    if not p.exists():
        pytest.skip("repository not mounted")
    r = up(login_as(), p.read_bytes())
    assert r.status_code == 201, r.text
    assert r.json()["summary"]["error_rows"] == 0
