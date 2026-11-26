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
    srv = FakeServer()
    srv.route("/getBrTitleInfo", load("gateway_error_30.json"))
    with pytest.raises(FatalAdapterError) as ei:
        _title(_adapter(srv))
    assert "30" in str(ei.value)
    body = load("gateway_error_30.json")
    body["OpenAPI_ServiceResponse"]["cmmMsgHeader"]["returnReasonCode"] = "23"
    srv.route("/getBrTitleInfo", body)
    with pytest.raises(TransientAdapterError):
        _title(_adapter(srv))


def test_http_status_mapping():
    srv = FakeServer()
    for status, exc in ((429, TransientAdapterError), (500, TransientAdapterError),
                        (401, AdapterError), (403, AdapterError)):
        srv.route("/getBrTitleInfo", httpx.Response(status))
        with pytest.raises(exc):
            _title(_adapter(srv))


def test_malformed_body_is_non_retriable():
    srv = FakeServer()
    srv.route("/getBrTitleInfo", httpx.Response(200, text="<response>xml</response>"))
    with pytest.raises(AdapterError) as ei:
        _title(_adapter(srv))
    assert not isinstance(ei.value, TransientAdapterError)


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
    assert BldHubAdapter().min_interval_s >= 0.5
    r = _adapter(srv).test_connection(_cfg())
    assert r.ok is True and RAW_KEY not in r.message
