"""편입 필지 교차 검증 (docs/22): 토지대장 / 연속지적도 / 주소 API / 건축물대장 / 가져오기 기록, with the
real adapters behind an httpx MockTransport (synthetic data only). Unknown is never OK; the run
itself writes nothing but its own result row; the apply step is explicit, hash-bound, reversible."""
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select

from app.integrations.bld_hub import BldHubAdapter
from app.integrations.cadastral import CadastralAdapter
from app.integrations.juso import JusoAdapter
from app.integrations.land_register import LandRegisterAdapter
from app.models import (
    ApiConnection,
    AssetType,
    AuditLog,
    BatchStatus,
    Building,
    BuildingParcel,
    District,
    DistrictParcel,
    ImportBatch,
    Owner,
    Ownership,
    Parcel,
    ParcelVerificationRun,
    ServiceKind,
    Source,
)
from app.security.crypto import encrypt
from app.services import parcel_corrections as pc
from app.services import parcel_verification as pv
from tests.integration.apifakes import (
    BLD_URL,
    JUSO_URL,
    LAND_URL,
    PNU_A,
    PNU_B,
    PNU_C,
    Clock,
    FakeServer,
    public_dns,
    title_item,
    title_page,
)
from tests.integration.test_cadastral import RING

KEYS = {ServiceKind.ADDRESS: "JUSO-KEY-aaaa1111bbbb", ServiceKind.BUILDING_REGISTER: "BLD-KEY-cccc2222dddd",
        ServiceKind.LAND_REGISTER: "LAND-KEY-eeee3333ffff"}
URLS = {ServiceKind.ADDRESS: JUSO_URL, ServiceKind.BUILDING_REGISTER: BLD_URL, ServiceKind.LAND_REGISTER: LAND_URL}
PNU_D = "9999910100100150000"  # 시험동 15 (not in any register: the file is wrong)
PNU_OUT = "9999910100100160000"  # 시험동 16: 부속지번 of a building, outside the list
RID1 = "99999-200000001"


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _lot(pnu):
    return int(pnu[11:15]), int(pnu[15:19])


class World:
    """Programmable registers. land/cad: pnu -> value | None (no record) | "error" | callable."""

    def __init__(self):
        self.land = {}
        self.cad = {}
        self.titles = {}
        self.attached = {}
        self.juso = {}
        self.srv = FakeServer()
        self.srv.route("ladfrlList", self._land)
        self.srv.route("/req/data", self._cad)
        self.srv.route("/getBrTitleInfo", lambda q: self._bld(q, self.titles))
        self.srv.route("/getBrAtchJibunInfo", lambda q: self._bld(q, self.attached))
        self.srv.route("addrLinkApi.do", self._juso)

    def _pick(self, table, pnu):
        v = table.get(pnu)
        return v() if callable(v) else v

    def _land(self, q):
        v = self._pick(self.land, q["pnu"])
        if v == "error":
            return httpx.Response(500, text="oops")
        if v is None:
            return {"response": {"error": "", "message": "", "numOfRows": "10", "pageNo": "1", "totalCount": "0"}}
        jimok, area = v
        main, sub = _lot(q["pnu"])
        return {"ladfrlVOList": {"ladfrlVOList": [{
            "pnu": q["pnu"], "ldCodeNm": "가상시 모의구 시험동", "mnnmSlno": f"{main}-{sub}" if sub else str(main),
            "regstrSeCode": "1", "lndcgrCodeNm": jimok, "lndpclAr": area}], "totalCount": "1"}}

    def _cad(self, q):
        pnu = q["attrFilter"].split(":=:")[1]
        v = self._pick(self.cad, pnu)
        if v == "error":
            return httpx.Response(500, text="oops")
        if v is None:
            return {"response": {"status": "NOT_FOUND"}}
        return {"response": {"status": "OK", "result": {"featureCollection": {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [[v.get("ring", RING)]]},
             "properties": {"pnu": pnu, "jibun": v["jibun"], "jiga": "3026000", "addr": "가상시"}}]}}}}

    def _bld(self, q, table):
        pnu = f"{q['sigunguCd']}{q['bjdongCd']}{'2' if q['platGbCd'] == '1' else '1'}{q['bun']}{q['ji']}"
        v = table.get(pnu, [])
        if v == "error":
            return httpx.Response(500, text="oops")
        return title_page(v, len(v), int(q.get("pageNo", 1)), 100)

    def _juso(self, q):
        items = self.juso.get(q["keyword"], [])
        if items == "error":
            return httpx.Response(500, text="oops")
        return {"results": {"common": {"totalCount": str(len(items)), "currentPage": "1",
                                       "countPerPage": "100", "errorCode": "0", "errorMessage": "정상"},
                            "juso": items}}

    def adapters(self, clock):
        kw = dict(transport=self.srv.transport, min_interval_s=0, sleep=clock.sleep, now=clock.now)
        return {"LAND_REGISTER": LandRegisterAdapter(**kw), "CADASTRE": CadastralAdapter(**kw),
                "ADDRESS": JusoAdapter(**kw), "BUILDING_REGISTER": BldHubAdapter(**kw)}


def juso_item(pnu, bd_pnu=None):
    main, sub = _lot(pnu)
    return {"jibunAddr": f"가상시 모의구 시험동 {main}" + (f"-{sub}" if sub else ""), "admCd": pnu[:10],
            "mtYn": "0", "lnbrMnnm": main, "lnbrSlno": sub, "bdMgtSn": (bd_pnu or pnu) + "000001", "bdNm": ""}


def atch_item(rid, main_pnu, att_pnu):
    return {"mgmBldrgstPk": rid, "sigunguCd": main_pnu[:5], "bjdongCd": main_pnu[5:10], "platGbCd": "0",
            "bun": main_pnu[11:15], "ji": main_pnu[15:19], "atchSigunguCd": att_pnu[:5],
            "atchBjdongCd": att_pnu[5:10], "atchPlatGbCd": "0", "atchBun": att_pnu[11:15], "atchJi": att_pnu[15:19]}


def addr(pnu):
    main, sub = _lot(pnu)
    return "가상시 모의구 시험동 " + (f"{main}-{sub}" if sub else str(main))


def _conns(db):
    for k in KEYS:
        db.add(ApiConnection(service_kind=k, provider="p", service_name=k.value, endpoint=URLS[k],
                             key_encrypted=encrypt(KEYS[k]), enabled=True, last_test_ok=True))
    db.flush()


def _district(db, pnus, batch=True):
    d = District(name="검증구역")
    db.add(d)
    db.flush()
    links = {}
    for pnu in pnus:
        p = Parcel(pnu=pnu, source=Source.IMPORT, jimok="대", area_m2=Decimal("390.00"), address=addr(pnu))
        db.add(p)
        db.flush()
        dp = DistrictParcel(district_id=d.id, parcel_id=p.id)
        db.add(dp)
        db.flush()
        links[str(dp.id)] = "fp"
    if batch:
        db.add(ImportBatch(kind="district_parcels", status=BatchStatus.APPROVED,
                           summary={"district_id": str(d.id), "rows": len(pnus), "valid": len(pnus),
                                    "applied": {"applied": len(pnus)}}, undo={"links": links}))
    db.flush()
    return d


def _building(db, rid, pnus):
    b = Building(register_id=rid, mgmt_bld_no=rid, source=Source.API)
    db.add(b)
    db.flush()
    for pnu in pnus:
        db.add(BuildingParcel(building_id=b.id, parcel_id=_parcel(db, pnu).id))
    db.flush()
    return b


def _parcel(db, pnu):
    return db.scalar(select(Parcel).where(Parcel.pnu == pnu))


def _ok_world(pnus):
    w = World()
    for pnu in pnus:
        main, sub = _lot(pnu)
        w.land[pnu] = ("대", "390")
        w.cad[pnu] = {"jibun": (f"{main}-{sub}" if sub else str(main)) + "대"}
    return w


def _run(db, d, w, **kw):
    clock = Clock()
    kw.setdefault("jitter", lambda: 0.0)
    return pv.verify_parcels(db, d.id, None, adapters=w.adapters(clock), sleep=clock.sleep,
                             now=clock.now, **kw)


def _by(out):
    return {r["pnu"]: r for r in out["results"]}


@pytest.fixture
def base(db_session):
    """A: building RID1 (main lot A, 부속지번 B); B: carries RID1; C: bare lot marked 나대지."""
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    _building(db_session, RID1, [PNU_A, PNU_B])
    _parcel(db_session, PNU_C).no_building_at = func.now()
    db_session.flush()
    w = _ok_world([PNU_A, PNU_B, PNU_C])
    w.titles[PNU_A] = [title_item(1)]
    w.attached[PNU_A] = [atch_item(RID1, PNU_A, PNU_B)]
    w.juso[addr(PNU_A)] = [juso_item(PNU_A)]
    return d, w


# ---- statuses --------------------------------------------------------------------------------
def test_all_sources_agree_is_consistent_and_the_run_writes_only_its_own_row(db_session, base):
    d, w = base
    before = (db_session.scalar(select(func.count()).select_from(DistrictParcel)),
              db_session.scalar(select(func.count()).select_from(BuildingParcel)))
    out = _run(db_session, d, w)
    r = _by(out)
    assert {p: x["verdict"] for p, x in r.items()} == {PNU_A: "CONSISTENT", PNU_B: "CONSISTENT", PNU_C: "CONSISTENT"}
    assert r[PNU_A]["checks"]["address"]["status"] == "OK"
    # no building has its main lot on B/C: no road-name address is expected there
    assert r[PNU_C]["checks"]["address"]["status"] == "EXPECTED_NONE"
    assert r[PNU_C]["checks"]["address"]["reason"] == "register_no_building_on_lot"
    assert r[PNU_B]["checks"]["building"]["register_ids"] == [RID1]  # via 부속지번
    assert r[PNU_A]["checks"]["import"]["status"] == "OK"
    s = out["summary"]
    assert s["checks"]["land"] == {"OK": 3} and s["external_calls_total"] > 0
    assert s["external_calls"]["BUILDING_REGISTER"] == 4  # 3 title lookups + 1 부속지번 lookup
    assert (db_session.scalar(select(func.count()).select_from(DistrictParcel)),
            db_session.scalar(select(func.count()).select_from(BuildingParcel))) == before
    run = db_session.get(ParcelVerificationRun, uuid.UUID(out["run_id"]))
    assert run.proposal == {"remove": [], "hold": [], "add_buildings": [], "add_lots": []}
    assert len(run.proposal_hash) == 64
    # nothing of the response properties (공시지가 3026000) and no key is stored
    dump = str(run.results) + str(run.summary) + str(db_session.scalars(select(AuditLog.detail)).all())
    assert "3026000" not in dump and not any(k in dump for k in KEYS.values())


@pytest.mark.parametrize(("ledger", "status"), [("390.04", "OK"), ("389.95", "OK"), ("390.05", "MISMATCH"),
                                                 ("389.94", "MISMATCH")])
def test_land_area_tolerance_is_equal_after_rounding_to_a_tenth(db_session, base, ledger, status):
    d, w = base
    w.land[PNU_A] = ("대", ledger)
    c = _by(_run(db_session, d, w))[PNU_A]["checks"]["land"]
    assert c["status"] == status and c["ledger_area"] == float(ledger) and c["stored_area"] == 390.0


def test_jimok_mismatch_is_reported_with_both_values(db_session, base):
    d, w = base
    w.land[PNU_A] = ("도로", "390")
    r = _by(_run(db_session, d, w))[PNU_A]
    assert r["checks"]["land"]["status"] == "MISMATCH" and r["checks"]["land"]["reason"] == "jimok"
    assert (r["checks"]["land"]["stored_jimok"], r["checks"]["land"]["ledger_jimok"]) == ("대", "도로")
    assert r["verdict"] == "SOURCE_CONFLICT"


def test_api_error_is_not_checked_never_ok_and_never_removable(db_session, base):
    d, w = base
    w.land[PNU_A] = "error"
    w.cad[PNU_A] = None
    out = _run(db_session, d, w)
    r = _by(out)[PNU_A]
    assert r["checks"]["land"]["status"] == "NOT_CHECKED" and "http_500" in r["checks"]["land"]["reason"]
    assert r["verdict"] == "CHECK_FAILED"
    assert out["proposal"]["remove"] == []
    assert out["summary"]["status"] == "partial"


def test_file_only_needs_both_sources_definitive_and_probes_typo_variants(db_session, base):
    d, w = base
    p = Parcel(pnu=PNU_D, source=Source.IMPORT, address=addr(PNU_D))
    db_session.add(p)
    db_session.flush()
    db_session.add(DistrictParcel(district_id=d.id, parcel_id=p.id))  # added outside any batch
    db_session.flush()
    w.land[PNU_D] = None
    w.cad[PNU_D] = None
    mountain = PNU_D[:10] + "2" + PNU_D[11:]
    w.land[mountain] = ("임야", "100")
    out = _run(db_session, d, w)
    r = _by(out)[PNU_D]
    assert r["verdict"] == "FILE_ONLY" and "파일 오류 의심" in r["note"]
    assert r["checks"]["land"]["confirmed"] and r["checks"]["cadastre"]["confirmed"]
    assert r["hints"] == [{"kind": "mountain_flag", "alt_pnu": mountain, "alt_lot": "산15", "alt_in_list": False}]
    assert r["checks"]["import"]["reason"] == "not_from_an_import_batch"
    assert [x["pnu"] for x in out["proposal"]["remove"]] == [PNU_D]


def test_single_source_not_found_is_a_conflict_and_held(db_session, base):
    d, w = base
    w.land[PNU_C] = None  # the cadastre still has the lot
    out = _run(db_session, d, w)
    assert _by(out)[PNU_C]["verdict"] == "SOURCE_CONFLICT"
    assert out["proposal"]["remove"] == []
    assert out["proposal"]["hold"][0]["pnu"] == PNU_C
    assert out["proposal"]["hold"][0]["reasons"] == ["single_source_not_found"]


def test_a_not_found_that_is_not_repeatable_is_not_definitive(db_session, base):
    d, w = base
    answers = iter([None, ("대", "390")])
    w.land[PNU_C] = lambda: next(answers)
    w.cad[PNU_C] = None
    r = _by(_run(db_session, d, w))[PNU_C]
    assert r["checks"]["land"]["status"] == "OK" and r["checks"]["land"]["unstable_not_found"]
    assert r["verdict"] != "FILE_ONLY"


def test_file_only_parcel_with_data_is_held_not_removed(db_session, base):
    d, w = base
    w.land[PNU_C] = None
    w.cad[PNU_C] = None
    o = Owner(display_name="시험 소유자", source=Source.MANUAL)
    db_session.add(o)
    db_session.flush()
    db_session.add(Ownership(owner_id=o.id, asset_type=AssetType.LAND, asset_id=_parcel(db_session, PNU_C).id,
                             share_num=1, share_den=1, source=Source.MANUAL))
    db_session.flush()
    out = _run(db_session, d, w)
    assert _by(out)[PNU_C]["verdict"] == "FILE_ONLY"
    assert out["proposal"]["remove"] == []
    assert out["proposal"]["hold"] == [{"pnu": PNU_C, "jibun": "시험동 14", "hints": [],
                                         "reasons": ["has_ownership"]}]
    assert "시험 소유자" not in str(out)


def test_register_side_extras_are_api_only(db_session, base):
    d, w = base
    w.titles[PNU_C] = [title_item(2, pnu=PNU_C)]  # a register building on the "bare" lot C
    w.attached[PNU_C] = [atch_item("99999-200000002", PNU_C, PNU_OUT)]
    w.juso[addr(PNU_C)] = [juso_item(PNU_C)]
    out = _run(db_session, d, w)
    c = _by(out)[PNU_C]["checks"]["building"]
    assert c["status"] == "MISMATCH" and c["missing_in_db"] == ["99999-200000002"]
    assert c["reason"] == "register_building_missing_in_db"
    kinds = {(a["kind"], a["pnu"]) for a in out["api_only"]}
    assert kinds == {("building", PNU_C), ("lot", PNU_OUT)}
    assert out["proposal"]["add_buildings"][0]["register_id"] == "99999-200000002"
    assert out["proposal"]["add_lots"][0]["pnu"] == PNU_OUT


def test_marked_bare_lot_with_a_register_building_and_db_building_unknown_to_register(db_session, base):
    d, w = base
    w.titles[PNU_A] = []  # the register no longer lists RID1
    w.attached[PNU_A] = []
    w.titles[PNU_C] = [title_item(3, pnu=PNU_C)]
    _building(db_session, "99999-200000003", [PNU_C])  # ours too, but C is still marked bare
    r = _by(_run(db_session, d, w))
    assert r[PNU_A]["checks"]["building"]["not_in_register"] == [RID1]
    assert r[PNU_A]["checks"]["building"]["status"] == "MISMATCH"
    assert r[PNU_C]["checks"]["building"]["reason"] == "marked_bare_but_register_has_building"


def test_building_register_failure_leaves_lot_not_checked(db_session, base):
    d, w = base
    w.titles[PNU_A] = "error"
    r = _by(_run(db_session, d, w))
    assert r[PNU_A]["checks"]["building"]["status"] == "NOT_CHECKED"
    # B's link is explained only by A's (failed) 부속지번 lookup: unknown, not a mismatch
    assert r[PNU_B]["checks"]["building"]["status"] == "NOT_CHECKED"
    assert r[PNU_B]["checks"]["building"]["reason"] == "incomplete_run"


def test_address_api_mismatch_and_unexpected_absence(db_session, base):
    d, w = base
    w.juso[addr(PNU_A)] = [juso_item(PNU_A, bd_pnu=PNU_B)]  # the lot fields say A, bdMgtSn says B
    r = _by(_run(db_session, d, w))[PNU_A]["checks"]["address"]
    assert r["status"] == "MISMATCH" and r["reason"] == "bdmgtsn_pnu_differs"
    w.juso[addr(PNU_A)] = []
    r = _by(_run(db_session, d, w))[PNU_A]["checks"]["address"]
    assert r["status"] == "NOT_FOUND" and r["reason"] == "no_result_but_lot_has_building"


def test_cadastre_jibun_and_area_flags(db_session, base):
    d, w = base
    w.cad[PNU_A] = {"jibun": "13도"}  # a different lot label
    w.land[PNU_B] = ("대", "100")
    r = _by(_run(db_session, d, w))
    assert r[PNU_A]["checks"]["cadastre"]["reason"] == "jibun_differs"
    assert "jimok_code_differs" in r[PNU_A]["checks"]["cadastre"]["flags"]
    b = r[PNU_B]["checks"]["cadastre"]
    assert b["status"] == "OK" and "area_diff_over_10pct" in b["flags"] and b["area_diff_pct"] > 100


def test_csv_lists_file_only_and_api_only_first_and_is_formula_safe(db_session, base):
    d, w = base
    w.land[PNU_C] = None
    w.cad[PNU_C] = None
    w.titles[PNU_B] = [title_item(9, pnu=PNU_B, bldNm="=cmd")]
    out = _run(db_session, d, w)
    rows = pv.csv_rows(out["results"], out["api_only"])
    assert rows[0][3] == "FILE_ONLY" and rows[1][3] == "API_ONLY"
    from app.services.export_service import write_csv

    spool, n = write_csv(pv.CSV_HEADER, rows)
    assert n == len(rows) and "=cmd" not in spool.read().decode("utf-8-sig")


def test_pnu_helpers():
    assert pv.pnu_well_formed("1111018200100270007") is None
    assert pv.pnu_well_formed("111101820010027000") == "pnu_not_19_digits"
    assert pv.pnu_well_formed("1111018200300270007") == "pnu_bad_mountain_digit"
    assert pv.lot_label("1111018200200120003") == "산12-3"
    assert pv.jibun_text("서울특별시 종로구 구기동 27-7", "1111018200100270007") == "구기동 27-7"
    assert dict(pv.alt_pnus("1111018200100270007")) == {
        "1111018200200270007": "mountain_flag", "1111018200100070027": "bun_ji_swapped"}


# ---- apply / rollback ------------------------------------------------------------------------
def _setup_apply(db_session, base):
    d, w = base
    w.land[PNU_C] = None
    w.cad[PNU_C] = None
    w.titles[PNU_A] = [title_item(1), title_item(5)]  # RID 99999-200000005 missing in our DB
    w.attached[PNU_A] = [atch_item(RID1, PNU_A, PNU_B), atch_item("99999-200000005", PNU_A, PNU_OUT)]
    out = _run(db_session, d, w)
    return d, w, out


def _apply(db, out, w, **kw):
    clock = Clock()
    return pc.apply_proposal(db, uuid.UUID(out["run_id"]), kw.pop("h", out["proposal_hash"]), None,
                             adapters=w.adapters(clock), sleep=clock.sleep, now=clock.now, **kw)


def _list(db, d):
    return set(db.scalars(select(Parcel.pnu).join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
                          .where(DistrictParcel.district_id == d.id)))


def test_hash_mismatch_is_refused(db_session, base):
    d, w, out = _setup_apply(db_session, base)
    with pytest.raises(pc.ProposalError) as e:
        _apply(db_session, out, w, h="0" * 64)
    assert e.value.code == "proposal_hash_mismatch"
    with pytest.raises(pc.ProposalError) as e:
        _apply(db_session, out, w, add_lots=["9999910100100990000"])
    assert e.value.code == "lot_not_in_proposal"


def test_apply_removes_file_only_adds_register_building_lots_only_when_ticked_and_rolls_back(db_session, base):
    d, w, out = _setup_apply(db_session, base)
    assert [x["pnu"] for x in out["proposal"]["remove"]] == [PNU_C]
    assert out["proposal"]["add_lots"][0]["pnu"] == PNU_OUT
    before_list = _list(db_session, d)
    before_dp = {(x.id, x.parcel_id, x.included_area_m2) for x in db_session.scalars(select(DistrictParcel))}
    res = _apply(db_session, out, w)
    assert res["removed"] == [PNU_C] and res["added_buildings"] == ["99999-200000005"]
    assert res["added_lots"] == []  # outside lots never without an explicit tick
    assert _list(db_session, d) == {PNU_A, PNU_B}
    assert _parcel(db_session, PNU_C) is not None  # unlinked, never deleted
    b = db_session.scalar(select(Building).where(Building.register_id == "99999-200000005"))
    assert b.source == Source.API and str(b.import_batch_id) == res["batch_id"]
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "parcels.verify.apply")).one()
    assert a.detail["removed_pnus"] == [PNU_C]
    # idempotent: the same proposal again changes nothing
    again = _apply(db_session, out, w)
    assert again == {"already_applied": True, "batch_id": res["batch_id"]}
    # rollback restores exactly
    pc.rollback_apply(db_session, uuid.UUID(res["batch_id"]), None)
    assert _list(db_session, d) == before_list
    assert {(x.id, x.parcel_id, x.included_area_m2) for x in db_session.scalars(select(DistrictParcel))} == before_dp
    assert db_session.scalar(select(Building).where(Building.register_id == "99999-200000005")) is None
    assert db_session.get(ImportBatch, uuid.UUID(res["batch_id"])).status == BatchStatus.ROLLED_BACK


def test_ticked_outside_lot_is_linked_as_stub_and_rolled_back(db_session, base):
    d, w, out = _setup_apply(db_session, base)
    res = _apply(db_session, out, w, add_lots=[PNU_OUT])
    assert res["added_lots"] == [PNU_OUT] and PNU_OUT in _list(db_session, d)
    assert _parcel(db_session, PNU_OUT).source == Source.API
    pc.rollback_apply(db_session, uuid.UUID(res["batch_id"]), None)
    assert _parcel(db_session, PNU_OUT) is None and PNU_OUT not in _list(db_session, d)


def test_apply_rechecks_data_arrived_since_the_run(db_session, base):
    d, w, out = _setup_apply(db_session, base)
    _building(db_session, "99999-200000077", [PNU_C])
    res = _apply(db_session, out, w)
    assert res["removed"] == [] and res["held"] == [{"pnu": PNU_C, "reasons": ["has_building_link"]}]
    assert PNU_C in _list(db_session, d)


def test_apply_aborts_on_a_register_error(db_session, base):
    d, w, out = _setup_apply(db_session, base)
    w.titles[PNU_A] = "error"
    with pytest.raises(pc.ProposalError) as e:
        _apply(db_session, out, w)
    assert e.value.code == "building_register_failed"


def test_generic_import_rollback_refuses_the_verification_batch(db_session, base):
    from app.services.import_service import ImportConflict

    d, w, out = _setup_apply(db_session, base)
    res = _apply(db_session, out, w)
    from app.models import User
    from app.services.import_service import rollback_batch

    u = User(email="rb-v@example.com", password_hash="x", role="ADMIN")
    db_session.add(u)
    db_session.flush()
    with pytest.raises(ImportConflict):
        rollback_batch(db_session, uuid.UUID(res["batch_id"]), u, False)
