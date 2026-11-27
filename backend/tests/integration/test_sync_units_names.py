"""District sync: (B) 호 list of 집합 buildings from 건축HUB 전유공용면적 and (A) blank building
names from the 주소 API, matched ONLY on an exact building management number.

All bodies are hand-built (no real keys here; docs/04 marks the real data as unverified)."""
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
    # same lot, several buildings: the lot alone is never used to pick a name
    assert rep.names["lot_unique_candidates"] == 0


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
