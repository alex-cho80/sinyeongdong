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
