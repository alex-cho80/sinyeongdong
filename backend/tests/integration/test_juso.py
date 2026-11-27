import httpx
import pytest

from app.integrations.base import (
    AdapterError,
    AddressDTO,
    ConnectionConfig,
    FatalAdapterError,
    TransientAdapterError,
)
from app.integrations.juso import JusoAdapter, match_address
from tests.integration.apifakes import JUSO_URL, PNU_A, Clock, FakeServer, load, public_dns

KEY = "JUSO-SECRET-KEY-abc123=="


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _cfg(key=KEY):
    return ConnectionConfig("juso", JUSO_URL, key, {"timeout_s": 5})


def _adapter(srv, clock=None, **kw):
    clock = clock or Clock()
    return JusoAdapter(
        transport=srv.transport, min_interval_s=kw.pop("min_interval_s", 0),
        sleep=clock.sleep, now=clock.now, **kw,
    )


def test_juso_search_maps_fields_and_handles_empty_result():
    srv = FakeServer()
    srv.route("addrLinkApi.do", load("juso_ok.json"))
    page = _adapter(srv).search(_cfg(), "시험동 12", 1, 10)
    assert page.next_page is None
    assert len(page.items) == 2
    a = page.items[0]
    assert isinstance(a, AddressDTO)
    assert a.road_address == "가상시 모의구 시험로 12 (시험동)"
    assert a.jibun_address == "가상시 모의구 시험동 12"
    assert a.building_name == "시험빌라"
    assert a.building_mgmt_no == "9999910100100120000000001"
    assert a.adm_cd == "9999910100" and a.sigungu_cd == "99999"
    assert a.mountain is False and a.main_no == 12 and a.sub_no == 0
    assert page.items[1].sub_no == 3
    assert page.items[1].building_name is None  # empty string -> None
    p = srv.params()
    assert p["confmKey"] == KEY and p["resultType"] == "json"
    assert p["keyword"] == "시험동 12" and p["currentPage"] == "1" and p["countPerPage"] == "10"
    # key travels as a request param, never as part of the configured endpoint
    assert "?" not in JUSO_URL

    srv.route("addrLinkApi.do", load("juso_empty.json"))
    empty = _adapter(srv).search(_cfg(), "없는주소 999", 1, 10)
    assert empty.items == [] and empty.next_page is None


def test_juso_paginates_by_total_count():
    srv = FakeServer()
    body = load("juso_ok.json")
    body["results"]["common"]["totalCount"] = "5"
    srv.route("addrLinkApi.do", body)
    assert _adapter(srv).search(_cfg(), "시험동", 1, 2).next_page == 2
    assert _adapter(srv).search(_cfg(), "시험동", 3, 2).next_page is None


def test_juso_error_code_surfaces_as_adapter_error():
    srv = FakeServer()
    srv.route("addrLinkApi.do", load("juso_error_e0001.json"))
    with pytest.raises(FatalAdapterError) as ei:
        _adapter(srv).search(_cfg(), "시험동", 1, 10)
    assert "E0001" in str(ei.value) and KEY not in str(ei.value)

    for code, exc in (("E0005", AdapterError), ("E0015", AdapterError), ("E0014", FatalAdapterError)):
        body = load("juso_error_e0001.json")
        body["results"]["common"]["errorCode"] = code
        srv.route("addrLinkApi.do", body)
        with pytest.raises(exc) as ei:
            _adapter(srv).search(_cfg(), "시험동", 1, 10)
        assert not isinstance(ei.value, TransientAdapterError)

    body = load("juso_error_e0001.json")
    body["results"]["common"]["errorCode"] = "-999"
    srv.route("addrLinkApi.do", body)
    with pytest.raises(TransientAdapterError):
        _adapter(srv).search(_cfg(), "시험동", 1, 10)


def test_juso_error_message_echoing_key_is_scrubbed():
    srv = FakeServer()
    body = load("juso_error_e0001.json")
    body["results"]["common"]["errorMessage"] = f"bad key {KEY} confmKey={KEY}"
    srv.route("addrLinkApi.do", body)
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).search(_cfg(), "시험동", 1, 10)
    assert KEY not in str(ei.value)


def test_juso_malformed_and_http_errors():
    srv = FakeServer()
    srv.route("addrLinkApi.do", httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(AdapterError):
        _adapter(srv).search(_cfg(), "시험동", 1, 10)
    srv.route("addrLinkApi.do", httpx.Response(503))
    with pytest.raises(TransientAdapterError):
        _adapter(srv).search(_cfg(), "시험동", 1, 10)


def test_juso_http_401_403_are_fatal():
    srv = FakeServer()
    for status, label in ((401, "auth_failed"), (403, "forbidden")):
        srv.route("addrLinkApi.do", httpx.Response(status, text=f"no {KEY}"))
        with pytest.raises(FatalAdapterError) as ei:
            _adapter(srv).search(_cfg(), "시험동", 1, 10)
        assert label in str(ei.value) and KEY not in str(ei.value)


def test_juso_pagination_uses_returned_page_size_and_total():
    srv = FakeServer()
    body = load("juso_ok.json")
    body["results"]["common"].update(totalCount="5", countPerPage="2")
    srv.route("addrLinkApi.do", body)
    res = _adapter(srv).search(_cfg(), "시험동", 1, 100)  # provider answered 2 per page
    assert res.total == 5 and res.next_page == 2
    body = load("juso_empty.json")
    body["results"]["common"]["totalCount"] = "9"
    srv.route("addrLinkApi.do", body)
    assert _adapter(srv).search(_cfg(), "시험동", 2, 10).next_page is None  # empty page stops


def test_juso_rate_interval_enforced_with_injected_clock():
    srv = FakeServer()
    srv.route("addrLinkApi.do", load("juso_empty.json"))
    clock = Clock()
    ad = _adapter(srv, clock, min_interval_s=0.5)
    ad.search(_cfg(), "시험동", 1, 10)
    ad.search(_cfg(), "시험동", 1, 10)
    clock.t += 2.0
    ad.search(_cfg(), "시험동", 1, 10)
    assert clock.sleeps == [0.5]
    assert len(srv.requests) == 3


def test_juso_default_interval_is_conservative():
    assert JusoAdapter().min_interval_s >= 0.5


def test_juso_test_connection_and_district_only():
    srv = FakeServer()
    srv.route("addrLinkApi.do", load("juso_ok.json"))
    r = _adapter(srv).test_connection(_cfg())
    assert r.ok is True and KEY not in r.message
    with pytest.raises(AdapterError):
        _adapter(srv).fetch_parcels(_cfg(), 1, 10)


def test_match_address_requires_exactly_one_pnu_match():
    items = _adapter_items()
    m = match_address(items, PNU_A)
    assert m is not None and m.jibun_address == "가상시 모의구 시험동 12"
    assert match_address(items, "9999910100100120003").jibun_address.endswith("12-3")
    assert match_address(items, "9999910100200120000") is None  # mountain lot: no match
    assert match_address(items + items[:1], PNU_A) is None  # ambiguous
    assert match_address([], PNU_A) is None


def _adapter_items():
    srv = FakeServer()
    srv.route("addrLinkApi.do", load("juso_ok.json"))
    return _adapter(srv).search(_cfg(), "시험동", 1, 10).items


# ---- follow-up: unreadable shapes give a safe diagnostic --------------------------------------
@pytest.mark.parametrize(
    ("body", "expect"),
    [
        ({"results": {"common": {"errorMessage": f"bad {KEY}"}}},
         ["unrecognized_error", "common=[errorMessage]", "errorMessage="]),
        ({"error": {"msg": "x"}}, ["malformed_response:no_results_common", "keys=[error]"]),
    ],
)
def test_juso_unreadable_shapes_surface_a_safe_diagnostic(body, expect):
    srv = FakeServer()
    srv.route("addrLinkApi.do", body)
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).search(_cfg(), "시험동", 1, 10)
    msg = str(ei.value)
    for e in expect:
        assert e in msg, (e, msg)
    assert KEY not in msg


# ---- real-shaped results (coordinator probes 2026-11-27): the building name FOLLOWS the lot ----
def _real(jibun, bd_nm, bd_mgt, mt="0", mnnm=None, slno=None, adm=None):
    it = {"roadAddr": "서울특별시 종로구 시험로 1", "jibunAddr": jibun, "bdNm": bd_nm, "bdMgtSn": bd_mgt,
          "admCd": adm or (bd_mgt[:10] if len(bd_mgt) >= 10 else "1111018600"), "mtYn": mt, "detBdNmList": "", "bdKdcd": "0"}
    if mnnm is not None:
        it["lnbrMnnm"] = mnnm
    if slno is not None:
        it["lnbrSlno"] = slno
    return it


def _search(items):
    srv = FakeServer()
    srv.route("addrLinkApi.do", {"results": {"common": {"totalCount": str(len(items)), "currentPage": "1",
                                                        "countPerPage": "20", "errorCode": "0",
                                                        "errorMessage": "정상"}, "juso": items}})
    return _adapter(srv).search(_cfg(), "종로구 신영동 214-15", 1, 20).items


def test_lot_fields_come_from_lnbr_fields_even_when_a_name_follows_the_lot():
    (a,) = _search([_real("서울특별시 종로구 신영동 214-15 부영빌라", "부영빌라",
                          "1111018600102140015024264", mnnm="214", slno="15")])
    assert (a.main_no, a.sub_no, a.mountain) == (214, 15, False)
    assert a.pnu == "1111018600102140015"  # bdMgtSn[:19]
    assert match_address([a], "1111018600102140015") is a


def test_without_lnbr_slno_the_jibun_regex_stops_at_the_name():
    (a,) = _search([_real("서울특별시 종로구 구기동 27-10 오성빌라", "오성빌라",
                          "1111018200100270010023373", mnnm=27)])
    assert (a.main_no, a.sub_no) == (27, 10)
    (b,) = _search([_real("서울특별시 종로구 구기동 27 오성빌라", "오성빌라", "1111018200100270000023373")])
    assert (b.main_no, b.sub_no) == (27, 0)  # no lnbr fields at all: both from the jibun text
    (c,) = _search([_real("서울특별시 종로구 구기동 산 3-1 산장", "", "1111018200200030001000001", mt="1")])
    assert (c.mountain, c.main_no, c.sub_no, c.pnu) == (True, 3, 1, "1111018200200030001")


def test_bdmgtsn_lot_is_used_only_when_consistent_with_the_mountain_flag():
    (a,) = _search([_real("서울특별시 종로구 구기동 3-1", "", "1111018200200030001000001", mt="0")])
    assert a.pnu is None  # bdMgtSn says 산 but mtYn says not: do not trust it
    (b,) = _search([_real("??", "이름", "1111018600102140015024264", mnnm="x")])
    assert b.pnu == "1111018600102140015" and match_address([b], "1111018600102140015") is b
    (c,) = _search([_real("서울특별시 종로구 신영동 214-15", "", "123")])
    assert c.pnu is None and match_address([c], "1111018600102140015") is c  # adm from admCd
