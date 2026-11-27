import dataclasses
from decimal import Decimal

import pytest

from app.integrations.base import (
    AdapterError,
    ConnectionConfig,
    FatalAdapterError,
    ParcelDTO,
    TransientAdapterError,
)
from app.integrations.land_register import LandRegisterAdapter
from tests.integration.apifakes import LAND_URL, PNU_A, Clock, FakeServer, load, public_dns

KEY = "VWORLD-SECRET-KEY-0123456789"
OWNER_WORDS = ("owner", "posesn", "cnrs", "소유")


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _cfg(**params):
    return ConnectionConfig("vworld", LAND_URL, KEY, {"timeout_s": 5, **params})


def _adapter(srv, clock=None, **kw):
    clock = clock or Clock()
    return LandRegisterAdapter(
        transport=srv.transport, min_interval_s=kw.pop("min_interval_s", 0),
        sleep=clock.sleep, now=clock.now, **kw,
    )


def test_land_adapter_maps_documented_fields_and_params():
    srv = FakeServer()
    srv.route("ladfrlList", load("land_with_owner_fields.json"))
    dto = _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert isinstance(dto, ParcelDTO)
    assert dto.pnu == PNU_A and dto.jimok == "대" and dto.area_m2 == Decimal("220.5")
    assert dto.address == "가상시 모의구 시험동 12"
    p = srv.params()
    assert p == {"key": KEY, "pnu": PNU_A, "format": "json", "numOfRows": "10", "pageNo": "1"}


def test_domain_param_is_sent_only_when_configured():
    srv = FakeServer()
    srv.route("ladfrlList", load("land_with_owner_fields.json"))
    _adapter(srv).fetch_land(_cfg(domain="https://consent.example"), PNU_A)
    assert srv.params()["domain"] == "https://consent.example"


# ---- follow-up: robust error parsing + safe diagnostic (a real key answered "request_rejected:?")
# Verified shapes (live, bogus key, 2026-11-27): {"ladfrlVOList": {"error": "INVALID_KEY",
# "message": "등록되지 않은 인증키입니다."}}. The success envelope is undocumented; the other
# shapes below are defensive (V-World 2.0 `response.status == "ERROR"` envelope, dict errors).
REC = load("land_with_owner_fields.json")["ladfrlVOList"]["ladfrlVOList"][0]


@pytest.mark.parametrize("blank", ["", None, "  "])
def test_blank_error_field_in_a_success_envelope_is_not_an_error(blank):
    srv = FakeServer()
    srv.route("ladfrlList", {"ladfrlVOList": {"ladfrlVOList": [REC], "error": blank,
                                              "message": blank, "totalCount": "1"}})
    dto = _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert dto is not None and dto.pnu == PNU_A
    srv.route("ladfrlList", {"ladfrlVOList": {"ladfrlVOList": [], "error": blank, "totalCount": "0"}})
    assert _adapter(srv).fetch_land(_cfg(), PNU_A) is None


@pytest.mark.parametrize(
    "body",
    [
        {"ladfrlVOList": {"error": "INCORRECT_KEY", "message": f"bad {KEY}"}},  # verified shape
        {"ladfrlVOList": {"error": {"code": "INCORRECT_KEY", "text": f"bad {KEY}"}}},
        {"ladfrlVOList": {"error": {"level": "2", "code": "INCORRECT_KEY", "msg": "x"}}},
        {"response": {"status": "ERROR", "error": {"level": "2", "code": "INCORRECT_KEY",
                                                   "text": f"bad {KEY}"}}},
        {"error": "INCORRECT_KEY", "message": "top level"},
    ],
)
def test_error_shapes_are_recognised_and_key_errors_are_fatal_auth(body):
    srv = FakeServer()
    srv.route("ladfrlList", body)
    with pytest.raises(FatalAdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert str(ei.value).startswith("auth_failed:INCORRECT_KEY")
    assert KEY not in str(ei.value)


@pytest.mark.parametrize("code", ["INVALID_KEY", "UNAVAILABLE_KEY", "EXPIRED_KEY", "KEY_EXPIRED"])
def test_key_codes_are_fatal_auth_failed(code):
    srv = FakeServer()
    srv.route("ladfrlList", {"ladfrlVOList": {"error": {"code": code, "text": "t"}}})
    with pytest.raises(FatalAdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert str(ei.value).startswith(f"auth_failed:{code}")


def test_quota_code_is_fatal_quota_exceeded():
    srv = FakeServer()
    srv.route("ladfrlList", {"response": {"status": "ERROR",
                                          "error": {"code": "OVER_REQUEST_LIMIT", "text": "t"}}})
    with pytest.raises(FatalAdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert str(ei.value).startswith("quota_exceeded:OVER_REQUEST_LIMIT")


@pytest.mark.parametrize(
    "body",
    [
        {"ladfrlVOList": {"error": "INVALID_DOMAIN", "message": "x"}},
        {"ladfrlVOList": {"error": {"code": "E99", "text": "등록된 도메인(domain)과 다릅니다"}}},
    ],
)
def test_domain_mismatch_is_a_non_fatal_domain_error(body):
    srv = FakeServer()
    srv.route("ladfrlList", body)
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(domain="localhost"), PNU_A)
    assert type(ei.value) is AdapterError
    assert str(ei.value).startswith("domain_mismatch:")


@pytest.mark.parametrize(
    ("body", "expect"),
    [
        # error signal present but unparseable
        ({"ladfrlVOList": {"error": ["?"], "detail": {"reason": f"denied {KEY}"}}},
         ["http=200", "keys=[ladfrlVOList]", "ladfrlVOList=[detail,error]", "error=list", "reason="]),
        # blank error, no records, no totalCount: nothing recognisable
        ({"ladfrlVOList": {"error": "", "message": ""}},
         ["http=200", "ladfrlVOList=[error,message]"]),
        # V-World status=ERROR without a code
        ({"response": {"status": "ERROR", "detail": f"x {KEY} y"}},
         ["http=200", "keys=[response]", "response=[detail,status]", "status='ERROR'"]),
        # no known root at all
        ({"result": {"msg": f"something {KEY}", "secretish": 1}},
         ["http=200", "keys=[result]", "result=[msg,secretish]", "msg="]),
    ],
)
def test_unrecognised_shapes_give_a_safe_diagnostic(body, expect):
    srv = FakeServer()
    srv.route("ladfrlList", body)
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    msg = str(ei.value)
    assert type(ei.value) is AdapterError and "?" not in msg.split(":")[1][:2]
    for e in expect:
        assert e in msg, (e, msg)
    assert KEY not in msg and len(msg) <= 400


# ---- follow-up (live finding): a PNU with no record is answered with a `response` envelope ----
# e.g. {"response": {"error": "", "message": "", "numOfRows": .., "pageNo": .., "totalCount": 0}}
@pytest.mark.parametrize("total", [0, "0", " 0 "])
@pytest.mark.parametrize("err", ["", None, "absent"])
def test_response_envelope_with_zero_total_is_no_such_lot(total, err):
    env = {"message": "", "numOfRows": "10", "pageNo": "1", "totalCount": total}
    if err != "absent":
        env["error"] = err
    srv = FakeServer()
    srv.route("ladfrlList", {"response": env})
    assert _adapter(srv).fetch_land(_cfg(), PNU_A) is None


def test_response_envelope_with_an_error_keeps_the_error_mapping():
    srv = FakeServer()
    srv.route("ladfrlList", {"response": {"error": "INVALID_KEY", "message": f"x {KEY}",
                                          "totalCount": 0}})
    with pytest.raises(FatalAdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert str(ei.value).startswith("auth_failed:INVALID_KEY") and KEY not in str(ei.value)


@pytest.mark.parametrize("total", [1, "3", None, "abc"])
def test_response_envelope_without_records_and_nonzero_or_unknown_total_is_unrecognised(total):
    env = {"error": "", "message": ""}
    if total is not None:
        env["totalCount"] = total
    srv = FakeServer()
    srv.route("ladfrlList", {"response": env})
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert type(ei.value) is AdapterError
    assert "keys=[response]" in str(ei.value)


def test_test_connection_succeeds_on_a_no_record_answer():
    srv = FakeServer()
    srv.route("ladfrlList", {"response": {"error": "", "message": "", "totalCount": 0}})
    r = _adapter(srv).test_connection(_cfg())
    assert r.ok is True and "found=False" in r.message


def test_found_path_on_the_real_success_envelope_is_unchanged():
    srv = FakeServer()
    srv.route("ladfrlList", load("land_with_owner_fields.json"))
    dto = _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert dto.pnu == PNU_A and dto.jimok == "대" and dto.area_m2 == Decimal("220.5")


def test_localhost_domain_param_is_sent_unchanged():
    srv = FakeServer()
    srv.route("ladfrlList", load("land_with_owner_fields.json"))
    _adapter(srv).fetch_land(_cfg(domain="localhost"), PNU_A)
    assert srv.params()["domain"] == "localhost"


def test_land_adapter_discards_owner_fields():
    srv = FakeServer()
    srv.route("ladfrlList", load("land_with_owner_fields.json"))
    dto = _adapter(srv).fetch_land(_cfg(), PNU_A)
    names = [f.name for f in dataclasses.fields(dto)]
    assert not any(w in n.lower() for n in names for w in OWNER_WORDS)
    dumped = repr(dataclasses.asdict(dto))
    for planted in ("홍길순테스트", "비밀로", "개인"):
        assert planted not in dumped
    # (DB-level check: tests/integration/test_sync_service.py::test_owner_fields_never_persisted)


def test_mountain_lot_address_gets_san_prefix_and_flat_envelope_is_read():
    srv = FakeServer()
    body = load("land_with_owner_fields.json")
    rec = body["ladfrlVOList"]["ladfrlVOList"][0]
    rec.update(pnu="9999910100200050003", regstrSeCode="2", mnnmSlno="5-3", lndcgrCodeNm="임야")
    # same documented fields, record directly under the observed top-level key
    srv.route("ladfrlList", {"ladfrlVOList": {**rec, "totalCount": "1"}})
    dto = _adapter(srv).fetch_land(_cfg(), "9999910100200050003")
    assert dto.address == "가상시 모의구 시험동 산5-3" and dto.jimok == "임야"


def test_land_not_found_returns_none():
    srv = FakeServer()
    srv.route("ladfrlList", {"ladfrlVOList": {"ladfrlVOList": [], "totalCount": "0"}})
    assert _adapter(srv).fetch_land(_cfg(), PNU_A) is None
    # a record for another PNU is never accepted
    srv.route("ladfrlList", load("land_with_owner_fields.json"))
    assert _adapter(srv).fetch_land(_cfg(), "9999910100100990000") is None


@pytest.mark.parametrize(
    ("code", "exc"),
    [
        ("INVALID_KEY", FatalAdapterError), ("INCORRECT_KEY", FatalAdapterError),
        ("UNAVAILABLE_KEY", FatalAdapterError), ("OVER_REQUEST_LIMIT", FatalAdapterError),
        ("PARAM_REQUIRED", AdapterError), ("INVALID_TYPE", AdapterError),
        ("INVALID_RANGE", AdapterError), ("URL_TYPE", AdapterError),
        ("SYSTEM_ERROR", TransientAdapterError), ("UNKNOWN_ERROR", TransientAdapterError),
        ("SOMETHING_NEW", AdapterError),
    ],
)
def test_land_error_codes(code, exc):
    srv = FakeServer()
    body = load("land_error_invalid_key.json")
    body["ladfrlVOList"]["error"] = code
    body["ladfrlVOList"]["message"] = f"problem with {KEY}"
    srv.route("ladfrlList", body)
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert type(ei.value) is exc
    assert KEY not in str(ei.value) and code in str(ei.value)


def test_land_http_status_mapping():
    import httpx

    srv = FakeServer()
    for status, label in ((401, "auth_failed"), (403, "forbidden")):
        srv.route("ladfrlList", httpx.Response(status, text=f"denied {KEY}"))
        with pytest.raises(FatalAdapterError) as ei:
            _adapter(srv).fetch_land(_cfg(), PNU_A)
        assert label in str(ei.value) and KEY not in str(ei.value)
    srv.route("ladfrlList", httpx.Response(
        429, json={"ladfrlVOList": {"error": "OVER_REQUEST_LIMIT", "message": "x"}}))
    with pytest.raises(FatalAdapterError) as ei:
        _adapter(srv).fetch_land(_cfg(), PNU_A)
    assert "quota_exceeded" in str(ei.value)
    srv.route("ladfrlList", httpx.Response(429))
    with pytest.raises(TransientAdapterError):
        _adapter(srv).fetch_land(_cfg(), PNU_A)


def test_invalid_pnu_rejected_without_http():
    srv = FakeServer()
    with pytest.raises(ValueError):
        _adapter(srv).fetch_land(_cfg(), "12345")
    assert srv.requests == []


def test_land_rate_interval_and_district_only():
    srv = FakeServer()
    srv.route("ladfrlList", load("land_with_owner_fields.json"))
    clock = Clock()
    ad = _adapter(srv, clock, min_interval_s=0.5)
    ad.fetch_land(_cfg(), PNU_A)
    clock.t += 0.2
    ad.fetch_land(_cfg(), PNU_A)
    assert clock.sleeps == [pytest.approx(0.3)]
    assert LandRegisterAdapter().min_interval_s >= 0.5
    with pytest.raises(AdapterError):
        ad.fetch_buildings(_cfg(), 1, 10)
    assert ad.test_connection(_cfg()).ok is True
