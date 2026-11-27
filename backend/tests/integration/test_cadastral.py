"""(E) V-World 2D 데이터 API 연속지적도 (LP_PA_CBND_BUBUN) adapter.

Spec: https://www.vworld.kr/dev/v4dv_2ddataguide2_s002.do?svcIde=cadastral (docs/04 §3b). The OK
shape below follows the coordinator's verified real call (2026-11-27): response.status "OK",
result.featureCollection.features[].geometry MultiPolygon in lon,lat (EPSG:4326), no `crs` member,
properties incl. pnu/jibun/addr/jiga. NOT_FOUND / ERROR shapes follow the official tables
(unverified live). Only the geometry is taken; every property (jiga 공시지가 …) is discarded."""
import httpx
import pytest

from app.integrations.base import (
    AdapterError,
    ConnectionConfig,
    FatalAdapterError,
    TransientAdapterError,
)
from app.integrations.cadastral import CadastralAdapter, data_endpoint
from tests.integration.apifakes import LAND_URL, PNU_A, Clock, FakeServer, public_dns

KEY = "VWORLD-SECRET-KEY-0123456789"
RING = [[126.9605, 37.6038], [126.9607, 37.6038], [126.9607, 37.6040], [126.9605, 37.6040], [126.9605, 37.6038]]


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


def _cfg(**params):
    return ConnectionConfig("vworld", LAND_URL, KEY, {"timeout_s": 5, **params})


def _adapter(srv):
    clock = Clock()
    return CadastralAdapter(transport=srv.transport, min_interval_s=0, sleep=clock.sleep, now=clock.now)


def ok(features):
    return {"response": {"service": {"name": "data", "version": "2.0", "operation": "GetFeature"},
                         "status": "OK", "record": {"total": str(len(features)), "current": str(len(features))},
                         "page": {"total": "1", "current": "1", "size": "5"},
                         "result": {"featureCollection": {"type": "FeatureCollection", "features": features}}}}


def feature(pnu=PNU_A, coords=None, gtype="MultiPolygon"):
    c = coords if coords is not None else ([[RING]] if gtype == "MultiPolygon" else [RING])
    return {"type": "Feature", "geometry": {"type": gtype, "coordinates": c},
            "properties": {"gosi_year": "2025", "pnu": pnu, "jibun": "12대", "bonbun": "12", "bubun": "0",
                           "addr": "가상시 모의구 시험동 12", "gosi_month": "01", "jiga": "3026000"}}


def test_endpoint_is_the_data_api_on_the_land_register_host():
    assert data_endpoint("https://api.vworld.kr/ned/data/ladfrlList") == "https://api.vworld.kr/req/data"
    assert data_endpoint(LAND_URL) == "https://land.example/req/data"


def test_ok_feature_collection_returns_only_the_geometry_and_sends_documented_params():
    srv = FakeServer()
    srv.route("/req/data", ok([feature()]))
    g = _adapter(srv).fetch_shape(_cfg(domain="localhost"), PNU_A)
    assert g == {"type": "MultiPolygon", "coordinates": [[RING]]}  # no properties (jiga …) kept
    p = srv.params()
    assert {k: p[k] for k in ("service", "request", "data", "attrFilter", "format", "crs", "domain")} == {
        "service": "data", "request": "GetFeature", "data": "LP_PA_CBND_BUBUN",
        "attrFilter": f"pnu:=:{PNU_A}", "format": "json", "crs": "EPSG:4326", "domain": "localhost"}
    assert p["key"] == KEY


def test_feature_for_another_pnu_is_not_accepted_and_two_for_one_is_ambiguous():
    srv = FakeServer()
    srv.route("/req/data", ok([feature(pnu="9" * 19)]))
    assert _adapter(srv).fetch_shape(_cfg(), PNU_A) is None
    srv.route("/req/data", ok([feature(), feature()]))
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_shape(_cfg(), PNU_A)
    assert "ambiguous_shape" in str(ei.value)


def test_verification_lookup_treats_foreign_features_as_an_error_not_a_not_found():
    """docs/22 §5: only a clean zero-feature answer may count toward a removal."""
    srv = FakeServer()
    srv.route("/req/data", ok([feature(pnu="9" * 19)]))
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_shape_info(_cfg(), PNU_A)
    assert "features_without_matching_pnu" in str(ei.value)
    srv.route("/req/data", ok([]))
    assert _adapter(srv).fetch_shape_info(_cfg(), PNU_A) is None


@pytest.mark.parametrize("body", [
    {"response": {"status": "NOT_FOUND"}},
    {"response": {"status": "NOT_FOUND", "record": {"total": "0", "current": "0"}}},
    ok([]),
])
def test_not_found_is_no_polygon_not_an_error(body):
    srv = FakeServer()
    srv.route("/req/data", body)
    assert _adapter(srv).fetch_shape(_cfg(), PNU_A) is None


@pytest.mark.parametrize(("code", "exc", "label"), [
    ("INVALID_KEY", FatalAdapterError, "auth_failed"),
    ("INCORRECT_KEY", FatalAdapterError, "auth_failed"),
    ("OVER_REQUEST_LIMIT", FatalAdapterError, "quota_exceeded"),
    ("SYSTEM_ERROR", TransientAdapterError, "service_error"),
    ("INVALID_RANGE", AdapterError, "request_rejected"),
])
def test_error_envelope_is_mapped(code, exc, label):
    srv = FakeServer()
    srv.route("/req/data", {"response": {"status": "ERROR",
                                         "error": {"level": "2", "code": code, "text": f"x {KEY}"}}})
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_shape(_cfg(), PNU_A)
    assert type(ei.value) is exc and str(ei.value).startswith(f"{label}:{code}")
    assert KEY not in str(ei.value)


def test_non_json_is_transient_and_unknown_shape_gives_a_safe_diagnostic():
    srv = FakeServer()
    srv.route("/req/data", httpx.Response(200, text="<html>maintenance</html>"))
    with pytest.raises(TransientAdapterError):
        _adapter(srv).fetch_shape(_cfg(), PNU_A)
    srv.route("/req/data", {"something": {"status": "weird", "msg": f"x {KEY}"}})
    with pytest.raises(AdapterError) as ei:
        _adapter(srv).fetch_shape(_cfg(), PNU_A)
    assert "keys=[something]" in str(ei.value) and KEY not in str(ei.value)


def test_http_401_is_fatal():
    srv = FakeServer()
    srv.route("/req/data", httpx.Response(401, text=f"denied {KEY}"))
    with pytest.raises(FatalAdapterError):
        _adapter(srv).fetch_shape(_cfg(), PNU_A)


def test_invalid_pnu_never_calls():
    srv = FakeServer()
    with pytest.raises(ValueError):
        _adapter(srv).fetch_shape(_cfg(), "123")
    assert srv.requests == []
