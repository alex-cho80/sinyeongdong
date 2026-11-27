"""(D') 공유지연명정보 V-World ``cnrdlnList`` adapter — COUNTS ONLY.

Hand-built bodies from the official output table (apiNum=77 / AL_D005): pnu, cnrsPsnSn,
liCode/liCodeNm, mnnmSlno, regstrSeCode/Nm, posesnSeCode/Nm, lastUpdtDt, numOfRows, pageNo,
totalCount. The success envelope is UNVERIFIED live (``cnrdlnVOList`` by analogy with
``ladfrlVOList``); the "no record" ``response`` envelope is the one verified for ladfrlList."""
import httpx
import pytest

from app.integrations.base import AdapterError, ConnectionConfig, FatalAdapterError, TransientAdapterError
from app.integrations.co_owner import CoOwnerAdapter, class_of, co_owner_endpoint
from tests.integration.apifakes import LAND_URL, PNU_A, Clock, FakeServer, public_dns

KEY = "VWORLD-SECRET-KEY-cnrdln-0123"
PATH = "/ned/data/cnrdlnList"


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _cfg(**params):
    return ConnectionConfig("vworld", LAND_URL, KEY, {"timeout_s": 5, **params})


def _adapter(srv):
    clock = Clock()
    return CoOwnerAdapter(transport=srv.transport, min_interval_s=0, sleep=clock.sleep, now=clock.now)


def rec(sn, code="1", name="개인", pnu=PNU_A):
    return {"pnu": pnu, "cnrsPsnSn": sn, "liCode": "9999910100", "liCodeNm": "가상시 모의구 시험동",
            "mnnmSlno": "12", "regstrSeCode": "1", "regstrSeCodeNm": "토지대장",
            "posesnSeCode": code, "posesnSeCodeNm": name, "lastUpdtDt": "2026-11-01"}


def ok(records, total=None, page=1, rows=1000):
    return {"cnrdlnVOList": {"cnrdlnVOList": records, "numOfRows": str(rows), "pageNo": str(page),
                             "totalCount": str(len(records) if total is None else total)}}


NO_RECORD = {"response": {"error": "", "message": "", "numOfRows": "1000", "pageNo": "1", "totalCount": 0}}


def test_endpoint_is_cnrdln_on_the_land_register_host():
    assert co_owner_endpoint("https://api.vworld.kr/ned/data/ladfrlList") == "https://api.vworld.kr/ned/data/cnrdlnList"


def test_counts_distinct_serials_and_one_class_sending_documented_params():
    srv = FakeServer()
    srv.route(PATH, ok([rec("000001"), rec("000002"), rec("000003"), rec("000003")]))
    r = _adapter(srv).fetch_co_owners(_cfg(domain="localhost"), PNU_A)
    assert (r.co_owner_count, r.ownership_class, r.raw_codes) == (3, "INDIVIDUAL", ("1",))
    p = srv.params()
    assert {k: p[k] for k in ("pnu", "format", "numOfRows", "pageNo", "domain")} == {
        "pnu": PNU_A, "format": "json", "numOfRows": "1000", "pageNo": "1", "domain": "localhost"}
    assert p["key"] == KEY
    # nothing per co-owner leaves the adapter (no serials, no 법정동/지번/기준일)
    assert set(vars(r)) == {"co_owner_count", "ownership_class", "raw_codes"}


def test_reads_all_pages():
    srv = FakeServer()

    def h(q):
        page = int(q["pageNo"])
        base = (page - 1) * 1000
        n = 1000 if page < 3 else 5
        return ok([rec(f"{base + k:06d}") for k in range(n)], total=2005, page=page)

    srv.route(PATH, h)
    r = _adapter(srv).fetch_co_owners(_cfg(), PNU_A)
    assert r.co_owner_count == 2005 and len(srv.requests) == 3


def test_mixed_classes_and_records_of_another_pnu_are_ignored():
    srv = FakeServer()
    srv.route(PATH, ok([rec("000001"), rec("000002", "06", "법인"), rec("000009", pnu="9" * 19)]))
    r = _adapter(srv).fetch_co_owners(_cfg(), PNU_A)
    assert (r.co_owner_count, r.ownership_class, r.raw_codes) == (2, "MIXED", ("06", "1"))


@pytest.mark.parametrize("body", [NO_RECORD, ok([], total=0),
                                  {"response": {"error": "", "message": "", "totalCount": "0"}}])
def test_no_data_is_none_not_an_error(body):
    srv = FakeServer()
    srv.route(PATH, body)
    assert _adapter(srv).fetch_co_owners(_cfg(), PNU_A) is None


@pytest.mark.parametrize(("name", "code", "cls"), [
    ("개인", "1", "INDIVIDUAL"), ("법인", "06", "CORPORATION"), ("국유지", "2", "STATE"),
    ("시,도유지", "4", "LOCAL_GOV"), ("시·도유지", None, "LOCAL_GOV"), ("군유지", "5", "LOCAL_GOV"),
    ("공유지", None, "LOCAL_GOV"), ("외국인,외국공공기관", "3", "FOREIGN"), ("종중", "7", "CLAN"),
    ("종교단체", "8", "RELIGIOUS"), ("기타단체", "9", "OTHER_GROUP"), ("일본인,창씨명등", "0", "OTHER"),
    (None, "2", "STATE"), (None, "06", "CORPORATION"), ("새로운구분", "42", "UNKNOWN"), (None, None, "UNKNOWN"),
])
def test_class_mapping_by_name_then_documented_code(name, code, cls):
    assert class_of(name, code) == cls


@pytest.mark.parametrize(("code", "exc", "label"), [
    ("INVALID_KEY", FatalAdapterError, "auth_failed"),
    ("OVER_REQUEST_LIMIT", FatalAdapterError, "quota_exceeded"),
    ("SYSTEM_ERROR", TransientAdapterError, "service_error"),
    ("INVALID_RANGE", AdapterError, "request_rejected"),
])
def test_error_envelope_is_mapped(code, exc, label):
    srv = FakeServer()
    srv.route(PATH, {"cnrdlnVOList": {"error": code, "message": f"x {KEY}"}})
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_co_owners(_cfg(), PNU_A)
    assert type(ei.value) is exc and str(ei.value).startswith(f"{label}:{code}")
    assert KEY not in str(ei.value)


def test_non_json_and_5xx_are_transient_unknown_shape_is_diagnosed():
    srv = FakeServer()
    srv.route(PATH, httpx.Response(200, text="<html>maintenance</html>"))
    with pytest.raises(TransientAdapterError):
        _adapter(srv).fetch_co_owners(_cfg(), PNU_A)
    srv.route(PATH, httpx.Response(503, text="busy"))
    with pytest.raises(TransientAdapterError):
        _adapter(srv).fetch_co_owners(_cfg(), PNU_A)
    srv.route(PATH, {"somethingElse": {"rows": [], "msg": f"x {KEY}"}})
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_co_owners(_cfg(), PNU_A)
    assert "keys=[somethingElse]" in str(ei.value) and KEY not in str(ei.value)


def test_http_401_is_fatal_and_invalid_pnu_never_calls():
    srv = FakeServer()
    srv.route(PATH, httpx.Response(401, text="denied"))
    with pytest.raises(FatalAdapterError):
        _adapter(srv).fetch_co_owners(_cfg(), PNU_A)
    srv2 = FakeServer()
    with pytest.raises(ValueError):
        _adapter(srv2).fetch_co_owners(_cfg(), "123")
    assert srv2.requests == []
