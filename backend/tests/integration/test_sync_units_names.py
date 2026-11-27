"""District sync: (B) 호 list of 집합 buildings from 건축HUB 전유공용면적 and (A) blank building
names from the 주소 API, matched ONLY on an exact building management number.

All bodies are hand-built (no real keys here; docs/04 marks the real data as unverified)."""
import pytest
import copy

import httpx
from sqlalchemy import func, select

from app.models import AuditLog, Building, BuildingUnit, Parcel
from tests.integration.apifakes import PNU_A, PNU_C, load
from tests.integration.test_sync_service import (  # noqa: F401 - fixtures
    _conns,
    _district,
    _dns,
    _server,
    _sync,
    actor,
)

COLLECTIVE_RID = "99999-100000001"  # first title of bld_title_two_buildings.json
NAMELESS_RID = "99999-100000002"  # second title: bldNm ""


def _titles(collective=(COLLECTIVE_RID,), dong=None):
    body = load("bld_title_two_buildings.json")
    for it in body["response"]["body"]["items"]["item"]:
        if it["mgmBldrgstPk"] in collective:
            it.update(regstrGbCd="2", regstrGbCdNm="집합")
        else:
            it.update(regstrGbCd="1", regstrGbCdNm="일반")
        if dong and it["mgmBldrgstPk"] in dong:
            it["dongNm"] = dong[it["mgmBldrgstPk"]]
    return body


def _title_route(body):
    def h(q):
        return copy.deepcopy(body) if q["bun"] == "0012" else load("bld_empty.json")
    return h


def _units(db, rid=COLLECTIVE_RID):
    b = db.scalar(select(Building).where(Building.register_id == rid))
    return sorted((u.dong, u.ho, u.register_unit_id) for u in
                  db.scalars(select(BuildingUnit).where(BuildingUnit.building_id == b.id)))


# ---- (B) units ---------------------------------------------------------------------------------
def test_collective_building_gets_its_exclusive_ho_rows_idempotently(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    srv.route("/getBrTitleInfo", _title_route(_titles()))
    srv.route("/getBrExposPubuseAreaInfo", load("bld_expos_pubuse_area.json"))
    rep = _sync(db_session, d, actor, srv)
    assert _units(db_session) == [(None, "101호", "99999-200000101"), (None, "201호", "99999-200000201")]
    assert rep.units == {"created": 2, "updated": 0, "unchanged": 0, "unmatched": 0,
                         "lots_queried": 1}
    # 세대수 is NOT changed from the unit count: the difference is reported
    b = db_session.scalar(select(Building).where(Building.register_id == COLLECTIVE_RID))
    assert b.household_count == 8
    assert rep.unit_count_mismatch == [{"register_id": COLLECTIVE_RID, "household_count": 8, "units": 2}]
    assert all(u.source.value == "API" for u in db_session.scalars(select(BuildingUnit)))

    rep2 = _sync(db_session, d, actor, srv)
    assert rep2.units["created"] == 0 and rep2.units["unchanged"] == 2
    assert db_session.scalar(select(func.count()).select_from(BuildingUnit)) == 2


def test_non_collective_lots_are_not_queried_and_no_units_is_not_an_error(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_C])
    srv = _server()
    srv.route("/getBrTitleInfo", _title_route(_titles(collective=())))
    rep = _sync(db_session, d, actor, srv)
    assert srv.calls("/getBrExposPubuseAreaInfo") == 0
    assert rep.units["lots_queried"] == 0 and not rep.errors

    srv.route("/getBrTitleInfo", _title_route(_titles()))
    srv.route("/getBrExposPubuseAreaInfo", load("bld_empty.json"))  # empty result envelope
    rep = _sync(db_session, d, actor, srv)
    assert srv.calls("/getBrExposPubuseAreaInfo") == 1
    assert rep.units["created"] == 0 and not [e for e in rep.errors if e["step"] == "UNITS"]
    assert rep.status == "ok"


def test_several_collective_buildings_map_ho_by_dong_name_only(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    both = (COLLECTIVE_RID, NAMELESS_RID)
    srv.route("/getBrTitleInfo", _title_route(_titles(collective=both, dong={
        COLLECTIVE_RID: "가동", NAMELESS_RID: "나동"})))
    body = load("bld_expos_pubuse_area.json")
    items = body["response"]["body"]["items"]["item"]
    items[0]["dongNm"] = "가동"  # 101호 -> 가동
    for it in items[2:4]:
        it["dongNm"] = "다동"  # 201호: no such 동 on this lot -> never guessed
    srv.route("/getBrExposPubuseAreaInfo", body)
    rep = _sync(db_session, d, actor, srv)
    assert _units(db_session) == [("가동", "101호", "99999-200000101")]
    assert _units(db_session, NAMELESS_RID) == []
    assert rep.units["created"] == 1 and rep.units["unmatched"] == 1


def test_units_step_failure_is_counted_but_does_not_abort(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    srv.route("/getBrTitleInfo", _title_route(_titles()))
    srv.route("/getBrExposPubuseAreaInfo", httpx.Response(400, text="bad"))
    rep = _sync(db_session, d, actor, srv)
    assert [e["step"] for e in rep.errors] == ["UNITS"]
    assert db_session.scalar(select(Building).where(Building.register_id == COLLECTIVE_RID))
    assert rep.status == "partial"


# ---- (A) names -------------------------------------------------------------------------------
def _juso_with(mgmt_no, name):
    body = load("juso_ok.json")
    body["results"]["juso"][1].update(bdMgtSn=mgmt_no, bdNm=name)
    return body


def test_blank_name_is_filled_only_from_an_exact_management_number(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    srv.route("addrLinkApi.do", _juso_with(NAMELESS_RID, "새롬빌라"))
    rep = _sync(db_session, d, actor, srv)
    b = db_session.scalar(select(Building).where(Building.register_id == NAMELESS_RID))
    assert (b.name, b.name_source) == ("새롬빌라", "API_ADDRESS")
    named = db_session.scalar(select(Building).where(Building.register_id == COLLECTIVE_RID))
    assert (named.name, named.name_source) == ("시험빌라", "REGISTER")  # never touched
    assert rep.names["filled"] == 1 and rep.names["unmatched"] == 0


def test_no_exact_match_leaves_the_name_blank_and_reports_it(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()  # juso_ok.json: bdMgtSn are 25-digit 건물관리번호, never the register PK
    rep = _sync(db_session, d, actor, srv)
    b = db_session.scalar(select(Building).where(Building.register_id == NAMELESS_RID))
    assert b.name is None and b.name_source is None
    assert rep.names["filled"] == 0 and rep.names["unmatched"] == 1
    # same lot, two buildings: the lot rule never applies (owner-approved rule, 2026-11-27)
    assert rep.names["filled_lot"] == 0


def test_two_different_names_for_the_same_number_is_not_a_match(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    body = _juso_with(NAMELESS_RID, "새롬빌라")
    body["results"]["juso"][0].update(bdMgtSn=NAMELESS_RID, bdNm="다른빌라")
    srv.route("addrLinkApi.do", body)
    rep = _sync(db_session, d, actor, srv)
    assert db_session.scalar(select(Building.name).where(Building.register_id == NAMELESS_RID)) is None
    assert rep.names["unmatched"] == 1


# ---- (A) owner-approved lot-unique rule (2026-11-27) -----------------------------------
def _single_building_titles():
    """Only the nameless title (bldNm "") on PNU_A: the lot's only building."""
    body = load("bld_title_two_buildings.json")
    items = body["response"]["body"]["items"]["item"]
    body["response"]["body"]["items"]["item"] = [it for it in items if it["mgmBldrgstPk"] == NAMELESS_RID]
    body["response"]["body"]["totalCount"] = 1
    return body


def _lot_juso(*names):
    """주소 API results for PNU_A's exact lot (시험동 12) with the given bdNm values, plus the
    neighbour lot 12-3 (never counted) — bdMgtSn are 25-digit numbers (never an exact match)."""
    body = load("juso_ok.json")
    base, neighbour = body["results"]["juso"]
    neighbour["bdNm"] = "이웃빌라"
    rows = []
    for k, n in enumerate(names):
        r = dict(base, bdNm=n, bdMgtSn=f"99999101001001200000000{k:02d}")
        rows.append(r)
    body["results"]["juso"] = rows + [neighbour]
    body["results"]["common"]["totalCount"] = str(len(rows) + 1)
    return body


def _lot_run(db, actor, juso, **kw):
    _conns(db)
    d = _district(db, [PNU_A])
    srv = _server()
    srv.route("/getBrTitleInfo", _title_route(_single_building_titles()))
    srv.route("addrLinkApi.do", juso)
    return d, srv, _sync(db, d, actor, srv, **kw)


def _named(db):
    b = db.scalar(select(Building).where(Building.register_id == NAMELESS_RID))
    return b.name, b.name_source


def test_lot_rule_fills_the_only_building_with_the_lots_single_name(db_session, actor):
    _d, _srv, rep = _lot_run(db_session, actor, _lot_juso("새롬빌라"))
    assert _named(db_session) == ("새롬빌라", "API_ADDRESS_LOT")
    assert (rep.names["filled_exact"], rep.names["filled_lot"], rep.names["ambiguous"],
            rep.names["unmatched"], rep.names["filled"]) == (0, 1, 0, 0, 1)


def test_lot_rule_ignores_blank_names_and_neighbour_lots(db_session, actor):
    _lot_run(db_session, actor, _lot_juso("", "새롬빌라", "  "))
    assert _named(db_session) == ("새롬빌라", "API_ADDRESS_LOT")


def test_two_distinct_names_on_the_lot_leave_it_blank_as_ambiguous(db_session, actor):
    _d, _srv, rep = _lot_run(db_session, actor, _lot_juso("새롬빌라", "다른빌라"))
    assert _named(db_session) == (None, None)
    assert rep.names["ambiguous"] == 1 and rep.names["unmatched"] == 0 and rep.names["filled"] == 0


def test_no_name_on_the_lot_is_unmatched(db_session, actor):
    _d, _srv, rep = _lot_run(db_session, actor, _lot_juso(""))
    assert _named(db_session) == (None, None)
    assert rep.names["unmatched"] == 1 and rep.names["ambiguous"] == 0


def test_two_buildings_on_the_lot_never_use_the_lot_rule(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()  # both titles on PNU_A
    srv.route("addrLinkApi.do", _lot_juso("새롬빌라"))
    rep = _sync(db_session, d, actor, srv)
    assert _named(db_session) == (None, None)
    assert rep.names["filled_lot"] == 0 and rep.names["unmatched"] == 1


def test_exact_number_match_wins_and_keeps_api_address(db_session, actor):
    juso = _lot_juso("새롬빌라")
    juso["results"]["juso"][0]["bdMgtSn"] = NAMELESS_RID  # exact management-number match
    juso["results"]["juso"][0]["bdNm"] = "정확빌라"
    _d, _srv, rep = _lot_run(db_session, actor, juso)
    assert _named(db_session) == ("정확빌라", "API_ADDRESS")
    assert rep.names["filled_exact"] == 1 and rep.names["filled_lot"] == 0


def test_lot_fill_is_idempotent_and_never_touches_manual_names(db_session, actor):
    d, srv, _ = _lot_run(db_session, actor, _lot_juso("새롬빌라"))
    rep = _sync(db_session, d, actor, srv, steps={"names"})
    assert _named(db_session) == ("새롬빌라", "API_ADDRESS_LOT")
    assert rep.names == {"filled": 0, "filled_exact": 0, "filled_lot": 0, "ambiguous": 0, "unmatched": 0,
                         "lots_searched": 0, "lots_with_results": 0, "lots_with_one_name": 0,
                         "lots_with_several_names": 0, "generic_name": 0}
    b = db_session.scalar(select(Building).where(Building.register_id == NAMELESS_RID))
    b.name, b.name_source = None, None  # an admin cleared it, then typed one
    db_session.flush()
    b.name, b.name_source = "관리자 이름", "MANUAL"
    db_session.flush()
    _sync(db_session, d, actor, srv, steps={"names"})
    assert _named(db_session) == ("관리자 이름", "MANUAL")


def test_register_sync_never_overwrites_a_manual_name(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    _sync(db_session, d, actor, srv)
    b = db_session.scalar(select(Building).where(Building.register_id == COLLECTIVE_RID))
    b.name, b.name_source = "관리자 이름", "MANUAL"
    db_session.flush()
    _sync(db_session, d, actor, srv)  # the register still says bldNm "시험빌라"
    db_session.refresh(b)
    assert (b.name, b.name_source) == ("관리자 이름", "MANUAL")


def test_names_only_run_uses_only_the_address_connection(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    _sync(db_session, d, actor, srv)  # full run creates the buildings (name stays blank)
    before = len(srv.requests)
    srv.route("addrLinkApi.do", _juso_with(NAMELESS_RID, "새롬빌라"))
    rep = _sync(db_session, d, actor, srv, steps={"names"})
    paths = {r.url.path.rsplit("/", 1)[-1] for r in srv.requests[before:]}
    assert paths == {"addrLinkApi.do"}
    assert rep.names["filled"] == 1 and rep.status == "ok", rep
    assert db_session.scalar(select(Building.name).where(Building.register_id == NAMELESS_RID)) == "새롬빌라"
    # a manual name is never overwritten, not even by an exact match
    b = db_session.scalar(select(Building).where(Building.register_id == NAMELESS_RID))
    b.name, b.name_source = None, None
    db_session.flush()
    b.name, b.name_source = "관리자 입력", "MANUAL"
    db_session.flush()
    rep = _sync(db_session, d, actor, srv, steps={"names"})
    assert db_session.scalar(select(Building.name).where(Building.register_id == NAMELESS_RID)) == "관리자 입력"
    assert rep.names["filled"] == 0
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == "district.sync")).all()
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == 1


# ---- real-shaped 주소 API results (coordinator probes 2026-11-27) -------------------------------
def _real_juso(*rows):
    """rows: (jibunAddr tail, bdNm, bdMgtSn, lnbrMnnm, lnbrSlno) — the name FOLLOWS the lot in jibunAddr."""
    juso = []
    for tail, name, mgt, mn, sl in rows:
        it = {"roadAddr": "가상시 모의구 시험로 1", "jibunAddr": f"가상시 모의구 시험동 {tail}", "bdNm": name,
              "bdMgtSn": mgt, "admCd": "9999910100", "mtYn": "0", "detBdNmList": ""}
        if mn is not None:
            it["lnbrMnnm"] = mn
        if sl is not None:
            it["lnbrSlno"] = sl
        juso.append(it)
    return {"results": {"common": {"totalCount": str(len(juso)), "currentPage": "1", "countPerPage": "20",
                                   "errorCode": "0", "errorMessage": "정상"}, "juso": juso}}


NEIGHBOURS = (
    ("12-3 이웃빌라", "이웃빌라", "9999910100100120003000001", 12, 3),   # neighbour lot, named: ignored
    ("229-1", "", "9999910100102290001000001", 229, 1),               # other lot, no name: ignored
    ("229-4", "", "9999910100102290004000001", 229, 4),
)


@pytest.mark.parametrize("own", [
    ("12 새롬빌라", "새롬빌라", "9999910100100120000024264", 12, None),   # lnbrSlno absent: regex
    ("12 새롬빌라", "새롬빌라", "9999910100100120000024264", 12, 0),      # lnbrSlno present
    ("새롬빌라", "새롬빌라", "9999910100100120000024264", None, None),    # only bdMgtSn[:19] locates it
], ids=["regex", "lnbr_slno", "bdmgtsn"])
def test_real_shaped_results_with_the_name_after_the_lot_fill_the_lot(db_session, actor, own):
    _d, _srv, rep = _lot_run(db_session, actor, _real_juso(own, *NEIGHBOURS))
    assert _named(db_session) == ("새롬빌라", "API_ADDRESS_LOT")
    assert rep.names["filled_lot"] == 1 and rep.names["unmatched"] == 0
    assert (rep.names["lots_searched"], rep.names["lots_with_results"], rep.names["lots_with_one_name"],
            rep.names["lots_with_several_names"]) == (1, 1, 1, 0)


def test_real_shaped_neighbours_only_leave_the_lot_unmatched(db_session, actor):
    _d, _srv, rep = _lot_run(db_session, actor, _real_juso(*NEIGHBOURS))
    assert _named(db_session) == (None, None)
    assert rep.names["unmatched"] == 1 and rep.names["lots_with_results"] == 0


def test_lot_counts_for_several_names(db_session, actor):
    _d, _srv, rep = _lot_run(db_session, actor, _real_juso(
        ("12 새롬빌라", "새롬빌라", "9999910100100120000024264", 12, 0),
        ("12 다른빌라", "다른빌라", "9999910100100120000024265", 12, 0), *NEIGHBOURS))
    assert rep.names["ambiguous"] == 1 and rep.names["lots_with_several_names"] == 1


# ---- generic building-type words are never written as a name (real run: 221-3 got '다세대') ----
@pytest.mark.parametrize("word", ["다세대", "다세대주택", "단독", "단독주택", "다가구", "다가구주택", "연립",
                                  "연립주택", "아파트", "주택", "빌라", " 다세대 "])
def test_a_generic_type_word_is_never_written_by_the_lot_rule(db_session, actor, word):
    _d, _srv, rep = _lot_run(db_session, actor, _lot_juso(word))
    assert _named(db_session) == (None, None)
    assert rep.names["filled"] == 0 and rep.names["generic_name"] == 1 and rep.names["unmatched"] == 1


def test_a_generic_word_beside_a_real_name_leaves_the_real_name(db_session, actor):
    _lot_run(db_session, actor, _lot_juso("다세대", "새롬빌라"))
    assert _named(db_session) == ("새롬빌라", "API_ADDRESS_LOT")


def test_a_name_that_merely_contains_a_type_word_is_kept(db_session, actor):
    _lot_run(db_session, actor, _lot_juso("신영다세대주택"))
    assert _named(db_session) == ("신영다세대주택", "API_ADDRESS_LOT")


def test_a_generic_word_on_an_exact_number_match_is_not_written(db_session, actor):
    juso = _lot_juso("새롬빌라")
    juso["results"]["juso"][0]["bdMgtSn"] = NAMELESS_RID
    juso["results"]["juso"][0]["bdNm"] = "다세대주택"
    juso["results"]["juso"] = juso["results"]["juso"][:1] + juso["results"]["juso"][2:]  # no other lot name
    _d, _srv, rep = _lot_run(db_session, actor, juso)
    assert _named(db_session) == (None, None)
    assert rep.names["filled_exact"] == 0 and rep.names["generic_name"] == 1
