import base64
import re
from decimal import Decimal
from urllib.parse import quote

import httpx
import pytest

from app.integrations.base import (
    AdapterError,
    BuildingDTO,
    ConnectionConfig,
    FatalAdapterError,
    TransientAdapterError,
)
from app.integrations.bld_hub import BldHubAdapter, pnu_to_query, query_to_pnu
from app.integrations.keys import normalize_key
from app.integrations.redact import scrub
from tests.integration.apifakes import (
    BLD_URL,
    PNU_A,
    PNU_B,
    Clock,
    FakeServer,
    load,
    public_dns,
    title_item,
    title_page,
)

RAW_KEY = "Ab+cD/eF==SECRETKEY0123456789"
ENC_KEY = quote(RAW_KEY, safe="")


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _cfg(key=RAW_KEY):
    return ConnectionConfig("datagokr", BLD_URL, key, {"timeout_s": 5})


def _adapter(srv, clock=None, **kw):
    clock = clock or Clock()
    return BldHubAdapter(
        transport=srv.transport, min_interval_s=kw.pop("min_interval_s", 0),
        sleep=clock.sleep, now=clock.now, **kw,
    )


def _title(ad, page=1, size=10, pnu=PNU_A):
    q = pnu_to_query(pnu)
    return ad.fetch_title(
        _cfg(), q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"], page, size
    )


# ---- PNU <-> query ------------------------------------------------------------------
def test_pnu_to_query_splits_and_maps_plat_gb_cd():
    assert pnu_to_query("1168010300100120000") == {
        "sigunguCd": "11680", "bjdongCd": "10300", "platGbCd": "0", "bun": "0012", "ji": "0000",
    }
    q = pnu_to_query("1168010300200050003")  # 대장구분 2 = 임야대장 = 산
    assert q["platGbCd"] == "1" and q["bun"] == "0005" and q["ji"] == "0003"
    for bad in ("116801030010012000", "11680103001001200001", "1168010300X00120000",
                "1168010300800120000", "1168010300900120000", "1168010300300120000", ""):
        with pytest.raises(ValueError):
            pnu_to_query(bad)
    for pnu in ("1168010300100120000", "1168010300200050003"):
        assert query_to_pnu(**pnu_to_query(pnu)) == pnu
    assert query_to_pnu("11680", "10300", "0", "12", "3") == "1168010300100120003"
    with pytest.raises(ValueError):
        query_to_pnu("11680", "10300", "2", "0012", "0000")  # 블록: not a PNU


# ---- title ------------------------------------------------------------------------------
def test_bld_hub_title_maps_fields_and_sends_documented_params():
    srv = FakeServer()
    srv.route("/getBrTitleInfo", load("bld_title_two_buildings.json"))
    page = _title(_adapter(srv))
    assert page.next_page is None and len(page.items) == 2
    b1, b2 = page.items
    assert isinstance(b1, BuildingDTO)
    assert b1.register_id == "99999-100000001" and b1.mgmt_bld_no == "99999-100000001"
    assert b1.name == "시험빌라" and b1.main_use_name == "공동주택" and b1.etc_use_text == "다세대주택"
    assert b1.floors == 4 and b1.total_floor_area_m2 == Decimal("412.35")
    assert b1.household_count == 8 and b1.parcel_pnus == (PNU_A,)
    assert b2.name is None and b2.floors == 3 and b2.dwelling_count == 5
    assert b2.total_floor_area_m2 == Decimal("198.4")
    assert b1.plat_plc == "가상시 모의구 시험동 12번지"
    p = srv.params()
    assert srv.requests[-1].url.path.endswith("/1613000/BldRgstHubService/getBrTitleInfo")
    assert p["_type"] == "json" and p["sigunguCd"] == "99999" and p["bjdongCd"] == "10100"
    assert p["platGbCd"] == "0" and p["bun"] == "0012" and p["ji"] == "0000"
    assert p["pageNo"] == "1" and p["numOfRows"] == "10"


def test_bld_hub_title_paginates_until_total_count():
    srv = FakeServer()
    items = [title_item(n) for n in range(1, 6)]

    def handler(q):
        page, rows = int(q["pageNo"]), int(q["numOfRows"])
        return title_page(items[(page - 1) * rows: page * rows], len(items), page, rows)

    srv.route("/getBrTitleInfo", handler)
    ad = _adapter(srv)
    got, page = [], 1
    while page is not None:
        res = _title(ad, page, 2)
        got += res.items
        page = res.next_page
    assert [b.register_id for b in got] == [i["mgmBldrgstPk"] for i in items]
    assert srv.calls("/getBrTitleInfo") == 3


def test_num_of_rows_is_capped_at_100():
    srv = FakeServer()
    srv.route("/getBrTitleInfo", load("bld_empty.json"))
    _title(_adapter(srv), 1, 500)
    assert srv.params()["numOfRows"] == "100"


def test_bld_hub_empty_items_is_empty_page():
    srv = FakeServer()
    srv.route("/getBrTitleInfo", load("bld_empty.json"))
    assert _title(_adapter(srv)).items == []
    body = load("bld_empty.json")
    del body["response"]["body"]["items"]
    srv.route("/getBrTitleInfo", body)
    assert _title(_adapter(srv)).items == []
    body = load("bld_empty.json")
    body["response"]["body"]["items"] = {"item": []}
    srv.route("/getBrTitleInfo", body)
    page = _title(_adapter(srv))
    assert page.items == [] and page.next_page is None


def test_bld_hub_returns_multiple_buildings_for_one_parcel_and_attached_jibun_links_second_parcel():
    srv = FakeServer()
    srv.route("/getBrTitleInfo", load("bld_title_two_buildings.json"))
    srv.route("/getBrAtchJibunInfo", load("bld_atch_jibun.json"))
    ad = _adapter(srv)
    titles = _title(ad).items
    assert {b.register_id for b in titles} == {"99999-100000001", "99999-100000002"}
    assert all(b.parcel_pnus == (PNU_A,) for b in titles)
    q = pnu_to_query(PNU_A)
    att = ad.fetch_attached_jibun(
        _cfg(), q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"], 1, 10
    )
    assert len(att.items) == 1
    a = att.items[0]
    assert a.register_id == "99999-100000001" and a.main_pnu == PNU_A and a.attached_pnu == PNU_B
    assert srv.requests[-1].url.path.endswith("/getBrAtchJibunInfo")


def test_attached_block_lot_is_not_linked():
    srv = FakeServer()
    body = load("bld_atch_jibun.json")
    body["response"]["body"]["items"]["item"]["atchPlatGbCd"] = "2"
    srv.route("/getBrAtchJibunInfo", body)
    q = pnu_to_query(PNU_A)
    att = _adapter(srv).fetch_attached_jibun(
        _cfg(), q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"], 1, 10
    )
    assert att.items[0].attached_pnu is None


# ---- result codes ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("code", "exc"),
    [
        ("30", FatalAdapterError), ("31", FatalAdapterError), ("20", FatalAdapterError),
        ("22", FatalAdapterError), ("29", FatalAdapterError), ("10", AdapterError),
        ("12", AdapterError), ("04", AdapterError), ("99", AdapterError),
        ("01", TransientAdapterError), ("05", TransientAdapterError),
        ("23", TransientAdapterError),
    ],
)
def test_result_code_mapping(code, exc):
    srv = FakeServer()
    body = load("bld_empty.json")
    body["response"]["header"] = {"resultCode": code, "resultMsg": f"msg {RAW_KEY}"}
    srv.route("/getBrTitleInfo", body)
    with pytest.raises(AdapterError) as ei:
        _title(_adapter(srv))
    assert type(ei.value) is exc
    assert RAW_KEY not in str(ei.value) and code in str(ei.value)


def test_gateway_error_body_is_mapped():
    # the real gateway sends code 30 (unregistered key) as HTTP 403 (docs/04 live probe)
    srv = FakeServer()
    body = load("gateway_error_30.json")
    body["OpenAPI_ServiceResponse"]["cmmMsgHeader"]["returnAuthMsg"] = f"bad {RAW_KEY}"
    srv.route("/getBrTitleInfo", httpx.Response(403, json=body))
    with pytest.raises(FatalAdapterError) as ei:
        _title(_adapter(srv))
    assert "forbidden" in str(ei.value) and "30" in str(ei.value)
    assert RAW_KEY not in str(ei.value)
    # null key (code 20) arrives as HTTP 401
    body = load("gateway_error_30.json")
    body["OpenAPI_ServiceResponse"]["cmmMsgHeader"].update(
        errMsg="SERVICE_KEY_IS_NULL", returnReasonCode="20")
    srv.route("/getBrTitleInfo", httpx.Response(401, json=body))
    with pytest.raises(FatalAdapterError) as ei:
        _title(_adapter(srv))
    assert "auth_failed" in str(ei.value)
    # a gateway body on HTTP 200 is still understood
    body = load("gateway_error_30.json")
    body["OpenAPI_ServiceResponse"]["cmmMsgHeader"]["returnReasonCode"] = "23"
    srv.route("/getBrTitleInfo", body)
    with pytest.raises(TransientAdapterError):
        _title(_adapter(srv))


def test_http_status_mapping():
    srv = FakeServer()
    for status, exc in ((429, TransientAdapterError), (500, TransientAdapterError),
                        (401, FatalAdapterError), (403, FatalAdapterError),
                        (404, AdapterError)):
        srv.route("/getBrTitleInfo", httpx.Response(status, text=f"oops {RAW_KEY}"))
        with pytest.raises(exc) as ei:
            _title(_adapter(srv))
        assert isinstance(ei.value, exc)
        assert isinstance(ei.value, TransientAdapterError) == (status in (429, 500))
        assert RAW_KEY not in str(ei.value)


def test_http_429_with_daily_quota_code_is_fatal():
    srv = FakeServer()
    body = load("gateway_error_30.json")
    body["OpenAPI_ServiceResponse"]["cmmMsgHeader"].update(
        errMsg="LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR", returnReasonCode="22")
    srv.route("/getBrTitleInfo", httpx.Response(429, json=body))
    with pytest.raises(FatalAdapterError) as ei:
        _title(_adapter(srv))
    assert "quota_exceeded" in str(ei.value)
    # XML gateway body too
    xml = ("<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>LIMITED_NUMBER_OF_SERVICE_REQUESTS_"
           "EXCEEDS_ERROR</errMsg><returnReasonCode>22</returnReasonCode></cmmMsgHeader>"
           "</OpenAPI_ServiceResponse>")
    srv.route("/getBrTitleInfo", httpx.Response(429, text=xml))
    with pytest.raises(FatalAdapterError):
        _title(_adapter(srv))
    # per-second limit (23) on 429 stays transient
    body["OpenAPI_ServiceResponse"]["cmmMsgHeader"].update(
        errMsg="LIMITED_NUMBER_OF_SERVICE_REQUESTS_PER_SECOND_EXCEEDS_ERROR",
        returnReasonCode="23")
    srv.route("/getBrTitleInfo", httpx.Response(429, json=body))
    with pytest.raises(TransientAdapterError):
        _title(_adapter(srv))


def test_safe_get_exposes_status_and_capped_body_on_4xx():
    from app.integrations.base import HttpStatusError
    from app.integrations.http import MAX_ERROR_BODY, safe_get

    srv = FakeServer()
    srv.route("/x", httpx.Response(403, text="A" * (MAX_ERROR_BODY * 3)))
    with pytest.raises(HttpStatusError) as ei:
        safe_get("https://bld.example/x", transport=srv.transport)
    e = ei.value
    assert e.status == 403 and len(e.body) == MAX_ERROR_BODY
    assert str(e) == "http_403"  # the body never appears in the message
    srv.route("/x", httpx.Response(429, text="slow down"))
    with pytest.raises(TransientAdapterError) as ei:
        safe_get("https://bld.example/x", transport=srv.transport)
    assert isinstance(ei.value, HttpStatusError) and ei.value.status == 429
    assert ei.value.body == "slow down"


def test_safe_get_refuses_an_oversized_success_body_while_reading():
    """E: a 2xx body beyond MAX_BODY_BYTES is refused (never silently truncated), read in chunks."""
    from app.integrations.base import AdapterError
    from app.integrations.http import MAX_BODY_BYTES, safe_get

    srv = FakeServer()
    srv.route("/big", httpx.Response(200, content=b"x" * (MAX_BODY_BYTES + 1)))
    with pytest.raises(AdapterError) as ei:
        safe_get("https://bld.example/big", transport=srv.transport)
    assert str(ei.value) == "response_too_large"
    srv.route("/ok", httpx.Response(200, json={"a": 1}))
    r = safe_get("https://bld.example/ok", transport=srv.transport)
    assert r.status_code == 200 and r.json() == {"a": 1}


def test_safe_get_caps_after_content_decoding():
    """A small gzip body that expands past the cap is refused as well (no zip-bomb bypass)."""
    import gzip

    from app.integrations.base import AdapterError
    from app.integrations.http import MAX_BODY_BYTES, safe_get

    bomb = gzip.compress(b"\x00" * (MAX_BODY_BYTES + 10))
    assert len(bomb) < 100_000
    srv = FakeServer()
    srv.route("/gz", httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"}))
    with pytest.raises(AdapterError):
        safe_get("https://bld.example/gz", transport=srv.transport)
    small = gzip.compress(b'{"ok": true}')
    srv.route("/gz2", httpx.Response(200, content=small, headers={"content-encoding": "gzip"}))
    assert safe_get("https://bld.example/gz2", transport=srv.transport).json() == {"ok": True}


# ---- pagination safety ---------------------------------------------------------------------
def test_pagination_does_not_trust_num_of_rows():
    """Provider caps pages at 10 although numOfRows=100 was requested; totalCount=25."""
    srv = FakeServer()
    items = [title_item(n) for n in range(1, 26)]

    def handler(q):
        page = int(q["pageNo"])
        return title_page(items[(page - 1) * 10: page * 10], len(items), page, 10)

    srv.route("/getBrTitleInfo", handler)
    ad = _adapter(srv)
    got, page = [], 1
    while page is not None:
        res = _title(ad, page, 100)
        assert res.total == 25
        got += res.items
        page = res.next_page
    assert len(got) == 25 and srv.calls("/getBrTitleInfo") == 3


def test_pagination_stops_on_empty_page_even_if_total_says_more():
    srv = FakeServer()
    srv.route("/getBrTitleInfo", title_page([], 40, 1, 10))
    res = _title(_adapter(srv))
    assert res.items == [] and res.next_page is None


def test_malformed_body_is_transient():
    # real-run finding: the gateway answers 200 with an HTML/XML page during an outage and the
    # same request succeeds later -> retried (was: non-retriable)
    srv = FakeServer()
    srv.route("/getBrTitleInfo", httpx.Response(200, text="<response>xml</response>"))
    with pytest.raises(TransientAdapterError):
        _title(_adapter(srv))


# ---- key handling -------------------------------------------------------------------------
def test_key_encoding_handling_never_double_encodes():
    assert normalize_key(RAW_KEY) == RAW_KEY
    assert normalize_key(ENC_KEY) == RAW_KEY
    assert normalize_key("  " + RAW_KEY + "\n") == RAW_KEY
    for key in (RAW_KEY, ENC_KEY):
        srv = FakeServer()
        srv.route("/getBrTitleInfo", load("bld_empty.json"))
        _adapter(srv).fetch_title(_cfg(key), "99999", "10100", "0", "0012", "0000", 1, 10)
        raw_query = srv.requests[-1].url.query.decode()
        assert "%25" not in raw_query  # no double encoding
        assert "%2B" in raw_query  # '+' must be escaped, or the server reads a space
        assert srv.params()["serviceKey"] == RAW_KEY  # one decode gives the original key


def test_scrub_removes_encoded_and_base64_key_forms():
    forms = [
        RAW_KEY, ENC_KEY, quote(RAW_KEY), RAW_KEY.replace("+", " "),
        re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), ENC_KEY),  # lower-case hex
        base64.b64encode(RAW_KEY.encode()).decode(),
        base64.urlsafe_b64encode(RAW_KEY.encode()).decode(),
        base64.b64encode(RAW_KEY.encode()).decode().rstrip("="),
        base64.b64encode(f"user:{RAW_KEY}".encode()).decode(),
    ]
    for f in forms:
        text = f"error near <{f}> end"
        for given in (RAW_KEY, ENC_KEY):
            out = scrub(text, [given])
            assert f not in out, (f, given, out)
            assert "end" in out


def test_title_rate_interval_and_test_connection():
    srv = FakeServer()
    srv.route("/getBrTitleInfo", load("bld_empty.json"))
    clock = Clock()
    ad = _adapter(srv, clock, min_interval_s=0.5)
    _title(ad)
    _title(ad)
    _title(ad)
    assert clock.sleeps == [0.5, 0.5]
    assert BldHubAdapter().min_interval_s == 1.0
    r = _adapter(srv).test_connection(_cfg())
    assert r.ok is True and RAW_KEY not in r.message


# ---- follow-up: unreadable error/response shapes give a safe diagnostic, never "?" ------------
@pytest.mark.parametrize(
    ("body", "expect"),
    [
        ({"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": f"SERVICE ERROR {RAW_KEY}"}}},
         ["unrecognized_error", "http=200", "cmmMsgHeader=[errMsg]", "errMsg="]),
        ({"response": {"header": {"resultMsg": "?"}, "body": {}}},
         ["unrecognized_error", "header=[resultMsg]"]),
        ({"something": {"else": 1}}, ["malformed_response:no_header", "keys=[something]"]),
    ],
)
def test_unreadable_shapes_surface_a_safe_diagnostic(body, expect):
    srv = FakeServer()
    srv.route("/getBrTitleInfo", body)
    with pytest.raises(AdapterError) as ei:
        _title(_adapter(srv))
    msg = str(ei.value)
    for e in expect:
        assert e in msg, (e, msg)
    assert RAW_KEY not in msg and ENC_KEY not in msg and "?: " not in msg


# ---- 전유공용면적 (getBrExposPubuseAreaInfo): the 호 list of 집합 buildings -------------------------
def _expos(ad, page=1, size=10, pnu=PNU_A):
    q = pnu_to_query(pnu)
    return ad.fetch_expos_area(
        _cfg(), q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"], page, size
    )


def test_expos_area_maps_documented_fields_and_params():
    srv = FakeServer()
    srv.route("/getBrExposPubuseAreaInfo", load("bld_expos_pubuse_area.json"))
    page = _expos(_adapter(srv))
    assert srv.requests[0].url.path.endswith("/getBrExposPubuseAreaInfo")
    p = srv.params()
    assert {k: p[k] for k in ("sigunguCd", "bjdongCd", "platGbCd", "bun", "ji", "_type")} == {
        "sigunguCd": "99999", "bjdongCd": "10100", "platGbCd": "0", "bun": "0012", "ji": "0000",
        "_type": "json"}
    assert page.total == 5 and len(page.items) == 5  # ALL rows: the caller filters (paging!)
    first = page.items[0]
    assert first.register_unit_id == "99999-200000101" and first.ho == "101호"
    assert first.dong is None and first.exclusive is True and first.collective is True
    assert first.area_m2 == Decimal("45.12") and first.floor_name == "1층"
    assert [x.exclusive for x in page.items] == [True, False, True, True, False]
    names = {f for f in type(first).__dataclass_fields__}
    assert not any(w in n.lower() for n in names for w in ("owner", "posesn", "소유"))


@pytest.mark.parametrize(
    ("row", "exclusive"),
    [
        ({"exposPubuseGbCdNm": "전유", "exposPubuseGbCd": "1"}, True),
        ({"exposPubuseGbCdNm": " 전유 "}, True),
        ({"exposPubuseGbCd": "1"}, True),  # name absent: code 1 (전유, unverified mapping)
        ({"exposPubuseGbCdNm": "공용", "exposPubuseGbCd": "2"}, False),
        ({"exposPubuseGbCd": "2"}, False),
        ({}, False),  # unknown: never imported as a 호
        ({"exposPubuseGbCdNm": "공용", "exposPubuseGbCd": "1"}, False),  # name wins over code
    ],
)
def test_only_exclusive_rows_are_flagged(row, exclusive):
    srv = FakeServer()
    item = {"mgmBldrgstPk": "99999-200000101", "hoNm": "101호", **row}
    srv.route("/getBrExposPubuseAreaInfo", {"response": {
        "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
        "body": {"items": {"item": item}, "numOfRows": 10, "pageNo": 1, "totalCount": 1}}})
    (x,) = _expos(_adapter(srv)).items
    assert x.exclusive is exclusive


def test_expos_area_empty_result_envelope_is_an_empty_page():
    srv = FakeServer()
    srv.route("/getBrExposPubuseAreaInfo", load("bld_empty.json"))  # items: "" (real gateways)
    page = _expos(_adapter(srv))
    assert page.items == [] and page.total == 0
    srv.route("/getBrExposPubuseAreaInfo", {"response": {
        "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
        "body": {"items": None, "numOfRows": 10, "pageNo": 1, "totalCount": 0}}})
    assert _expos(_adapter(srv)).items == []


def test_title_carries_register_kind_and_dong_name():
    srv = FakeServer()
    body = load("bld_title_two_buildings.json")
    body["response"]["body"]["items"]["item"][0].update(regstrGbCd="2", regstrGbCdNm="집합", dongNm="가동")
    srv.route("/getBrTitleInfo", body)
    a, b = _title(_adapter(srv)).items
    assert a.collective is True and a.dong_name == "가동"
    assert b.collective is False and b.dong_name is None
