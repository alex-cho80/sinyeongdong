import logging
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select

from app.integrations import net
from app.integrations.base import (
    AdapterError,
    BuildingDTO,
    ConnectionConfig,
    NoAdapterError,
    Page,
    ParcelDTO,
    TestResult,
    TransientAdapterError,
)
from app.integrations.http import safe_get
from app.integrations.mock import MockAdapter
from app.integrations.registry import get_adapter, register_adapter
from app.integrations.runner import run_sync
from app.models import (
    ApiConnection,
    ApiSyncLog,
    Building,
    BuildingParcel,
    Parcel,
    ServiceKind,
    Source,
)
from app.security.crypto import decrypt, encrypt, mask
from app.services import consent_service

KEY = "SECRETKEY-abcdef1234567890"


def _no_sleep(_):
    pass


@pytest.fixture
def conn(db_session):
    c = ApiConnection(
        service_kind=ServiceKind.MOCK, provider="mock", service_name="mock",
        endpoint="mock://local", enabled=True,
    )
    db_session.add(c)
    db_session.flush()
    return c


def _run(db, conn, adapter=None, **kw):
    kw.setdefault("sleep", _no_sleep)
    return run_sync(db, conn.id, adapter or MockAdapter(), **kw)


# ---- crypto ---------------------------------------------------------------------
def test_mask_cases():
    assert mask("abcdefgh") == "****efgh"
    assert mask(KEY) == "****7890"
    assert mask("short") == "****"
    assert mask("1234567") == "****"
    assert mask("") == "****"


def test_encrypt_roundtrip():
    tok = encrypt(KEY)
    assert tok != KEY and KEY not in tok
    assert decrypt(tok) == KEY


# ---- registry / mock adapter --------------------------------------------------------
def test_registry_mock_and_no_adapter():
    from app.integrations.bld_hub import BldHubAdapter
    from app.integrations.juso import JusoAdapter
    from app.integrations.land_register import LandRegisterAdapter

    assert isinstance(get_adapter(ServiceKind.MOCK, "mock"), MockAdapter)
    # Task 9B: the verified services are registered
    assert isinstance(get_adapter(ServiceKind.ADDRESS, "x"), JusoAdapter)
    assert isinstance(get_adapter(ServiceKind.BUILDING_REGISTER, "x"), BldHubAdapter)
    assert isinstance(get_adapter(ServiceKind.LAND_REGISTER, "x"), LandRegisterAdapter)
    with pytest.raises(NoAdapterError):
        get_adapter(ServiceKind.CUSTOM, "whatever")


def test_registry_is_extensible_without_touching_runner():
    sentinel = MockAdapter()
    register_adapter(ServiceKind.CUSTOM, lambda provider: sentinel)
    try:
        assert get_adapter(ServiceKind.CUSTOM, "x") is sentinel
    finally:
        register_adapter(ServiceKind.CUSTOM, None)
    with pytest.raises(NoAdapterError):
        get_adapter(ServiceKind.CUSTOM, "x")


def test_mock_adapter_data_shape_and_flags():
    a = MockAdapter()
    cfg = ConnectionConfig("mock", "mock://local", "", {})
    assert a.test_connection(cfg) == TestResult(True, "mock adapter ok", 0)
    parcels, page = [], 1
    while page:
        p = a.fetch_parcels(cfg, page, 5)
        parcels += p.items
        page = p.next_page
    buildings, page = [], 1
    while page:
        p = a.fetch_buildings(cfg, page, 3)
        buildings += p.items
        page = p.next_page
    assert len(parcels) == 12 and all(len(x.pnu) == 19 and x.pnu.isdigit() for x in parcels)
    assert len(buildings) >= 8
    assert all(x.source == "MOCK" for x in parcels + buildings)
    pnus = {x.pnu for x in parcels}
    assert all(set(b.parcel_pnus) <= pnus for b in buildings)
    per_parcel = {}
    for b in buildings:
        for pn in b.parcel_pnus:
            per_parcel[pn] = per_parcel.get(pn, 0) + 1
    assert max(per_parcel.values()) >= 2  # a parcel with two buildings
    assert any(len(b.parcel_pnus) >= 2 for b in buildings)  # a building over two parcels
    assert any(
        b.name and b.name.endswith("빌라") and not b.etc_use_text and not b.main_use_name
        for b in buildings
    )
    uses = {b.etc_use_text for b in buildings}
    assert {"다가구주택", "다세대주택", "연립주택", "단독주택"} <= uses
    # deterministic
    assert a.fetch_parcels(cfg, 1, 5) == MockAdapter().fetch_parcels(cfg, 1, 5)
    # no owner/contact fields on DTOs
    for dto in (parcels[0], buildings[0]):
        assert not any(w in f for f in vars(dto) for w in ("owner", "phone", "contact", "email"))


# ---- run_sync: happy path ---------------------------------------------------------
def test_mock_rows_flagged_source_mock(db_session, conn):
    log = _run(db_session, conn)
    assert log.ok is True and log.error is None and log.fetched == 12 + 8
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == 12
    assert db_session.scalar(select(func.count()).select_from(Building)) == 8
    assert set(db_session.scalars(select(Parcel.source))) == {Source.MOCK}
    assert set(db_session.scalars(select(Building.source))) == {Source.MOCK}
    assert db_session.scalar(select(func.count()).select_from(BuildingParcel)) == 9
    assert log.started_at and log.finished_at
    assert log.diff["created"] == 20 and log.diff["partial"] is False


def test_sync_logs_change_diff_on_second_run(db_session, conn):
    _run(db_session, conn, page_size=5)
    log2 = _run(db_session, conn, page_size=5)
    d = log2.diff
    assert (d["created"], d["updated"], d["conflicts"]) == (0, 0, 0)
    assert d["unchanged"] == 20
    assert d["links_created"] == 0


def test_second_run_detects_changes(db_session, conn):
    _run(db_session, conn)
    p = db_session.scalars(select(Parcel).order_by(Parcel.pnu)).first()
    p.address = "changed locally by a previous api value"
    db_session.flush()
    log = _run(db_session, conn)
    assert log.diff["updated"] == 1 and log.diff["unchanged"] == 19
    assert log.diff["samples"][0]["change"] == "updated"


class FakeAdapter:
    def __init__(self, parcels=(), buildings=(), fail_parcels=None, fail_buildings=None):
        self.parcels, self.buildings = list(parcels), list(buildings)
        self.fail_parcels = list(fail_parcels or [])
        self.fail_buildings = list(fail_buildings or [])
        self.calls = []
        self.cfgs = []

    def test_connection(self, conn):
        return TestResult(True, "ok", 1)

    def _page(self, items, page, size):
        start = (page - 1) * size
        chunk = items[start:start + size]
        return Page(chunk, page + 1 if start + size < len(items) else None)

    def fetch_parcels(self, conn, page, page_size):
        self.calls.append(("p", page))
        self.cfgs.append(conn)
        if self.fail_parcels:
            exc = self.fail_parcels.pop(0)
            if exc:
                raise exc
        return self._page(self.parcels, page, page_size)

    def fetch_buildings(self, conn, page, page_size):
        self.calls.append(("b", page))
        if self.fail_buildings:
            exc = self.fail_buildings.pop(0)
            if exc:
                raise exc
        return self._page(self.buildings, page, page_size)


def pdto(n, source="MOCK", **kw):
    base = dict(
        pnu=f"{n:019d}", address=f"addr {n}", jimok="대", area_m2=Decimal("100.5"),
        source=source,
    )
    base.update(kw)
    return ParcelDTO(**base)


def bdto(n, pnus=(), source="MOCK", **kw):
    base = dict(
        register_id=f"R{n}", mgmt_bld_no=None, name=f"b{n}", main_use_name="공동주택",
        etc_use_text="다세대주택", floors=4, total_floor_area_m2=Decimal("300.00"),
        household_count=8, dwelling_count=8, parcel_pnus=tuple(pnus), source=source,
    )
    base.update(kw)
    return BuildingDTO(**base)


def test_run_sync_retries_then_succeeds(db_session, conn):
    ad = FakeAdapter(
        [pdto(1)], fail_parcels=[TransientAdapterError("429"), TransientAdapterError("503")]
    )
    sleeps = []
    log = _run(db_session, conn, ad, sleep=sleeps.append)
    assert sleeps == [0.5, 1.0]
    assert log.ok is True and log.diff["created"] == 1


def test_run_sync_gives_up_after_max_retries_and_logs_error(db_session, conn):
    ad = FakeAdapter([pdto(1)], fail_parcels=[TransientAdapterError("timeout")] * 10)
    sleeps = []
    log = _run(db_session, conn, ad, sleep=sleeps.append, max_retries=3)
    assert sleeps == [0.5, 1.0, 2.0]
    assert log.ok is False and "TransientAdapterError" in log.error
    assert log.finished_at is not None
    assert len([c for c in ad.calls if c[0] == "p"]) == 4
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == 0
    assert db_session.scalar(select(func.count()).select_from(ApiSyncLog)) == 1


def test_non_transient_error_aborts_immediately(db_session, conn):
    ad = FakeAdapter([pdto(1)], fail_parcels=[AdapterError("401 bad key")])
    sleeps = []
    log = _run(db_session, conn, ad, sleep=sleeps.append)
    assert sleeps == [] and len(ad.calls) == 1
    assert log.ok is False and "AdapterError" in log.error


def test_overall_deadline_bounds_the_run(db_session, conn):
    t = {"v": 0.0}

    def now():
        t["v"] += 100.0
        return t["v"]

    ad = FakeAdapter([pdto(i) for i in range(1, 30)])
    log = _run(db_session, conn, ad, now=now, max_runtime_s=250, page_size=2)
    assert log.ok is False and "deadline" in log.error
    assert len(ad.calls) < 15


def test_timeout_is_passed_to_adapter_calls(db_session, conn):
    ad = FakeAdapter([pdto(1)])
    _run(db_session, conn, ad, timeout_s=7)
    assert ad.cfgs[0].params["timeout_s"] == 7


def test_partial_run_commits_succeeded_pages_and_marks_partial(db_session, conn):
    ad = FakeAdapter(
        [pdto(i) for i in range(1, 5)],
        fail_parcels=[None, AdapterError("boom")],  # page1 ok, page2 fails
    )
    log = _run(db_session, conn, ad, page_size=2)
    assert log.ok is False
    assert log.diff["partial"] is True and log.diff["created"] == 2
    assert log.fetched == 2
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == 2


def test_failure_before_any_row_is_not_partial(db_session, conn):
    ad = FakeAdapter([pdto(1)], fail_parcels=[AdapterError("boom")])
    log = _run(db_session, conn, ad)
    assert log.ok is False and log.diff["partial"] is False


def test_sync_dedupes_by_pnu_and_register_id(db_session, conn):
    ad = FakeAdapter(
        [pdto(1), pdto(2), pdto(1, address="dup")],
        [bdto(1, [f"{1:019d}"]), bdto(1)],
    )
    log = _run(db_session, conn, ad, page_size=2)
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == 2
    assert db_session.scalar(select(func.count()).select_from(Building)) == 1
    assert log.diff["duplicates"] == 2
    assert db_session.scalar(select(Parcel.address).where(Parcel.pnu == f"{1:019d}")) == "addr 1"


def test_invalid_pnu_is_skipped(db_session, conn):
    ad = FakeAdapter([pdto(1), ParcelDTO("123", "x", None, None, "MOCK")])
    log = _run(db_session, conn, ad)
    assert log.diff["invalid"] == 1 and log.diff["created"] == 1


def test_upsert_never_touches_housing_type(db_session, conn):
    from app.models import HousingType

    b = Building(register_id="R1", source=Source.MOCK, housing_type=HousingType.MULTI_UNIT)
    db_session.add(b)
    db_session.flush()
    _run(db_session, conn, FakeAdapter([], [bdto(1)]))
    db_session.refresh(b)
    assert b.housing_type == HousingType.MULTI_UNIT and b.name == "b1"
    assert b.housing_type_confirmed_by is None


def test_samples_capped_at_50(db_session, conn):
    ad = FakeAdapter([pdto(i) for i in range(1, 71)])
    log = _run(db_session, conn, ad, page_size=25)
    assert log.diff["created"] == 70 and len(log.diff["samples"]) == 50


def test_building_links_only_existing_parcels(db_session, conn):
    ad = FakeAdapter([pdto(1)], [bdto(1, [f"{1:019d}", f"{9:019d}"])])
    log = _run(db_session, conn, ad)
    assert db_session.scalar(select(func.count()).select_from(BuildingParcel)) == 1
    assert log.diff["unlinked"] == 1
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == 1  # no stub


def test_recalculate_called_once_on_success(db_session, conn, monkeypatch):
    calls = []
    monkeypatch.setattr(consent_service, "recalculate", lambda db, *a, **k: calls.append(1))
    _run(db_session, conn, page_size=3)
    assert calls == [1]


def test_recalculate_not_called_when_failing_before_any_row(db_session, conn, monkeypatch):
    calls = []
    monkeypatch.setattr(consent_service, "recalculate", lambda db, *a, **k: calls.append(1))
    _run(db_session, conn, FakeAdapter([pdto(1)], fail_parcels=[AdapterError("x")]))
    assert calls == []


def test_recalculate_called_once_on_partial_run(db_session, conn, monkeypatch):
    calls = []
    monkeypatch.setattr(consent_service, "recalculate", lambda db, *a, **k: calls.append(1))
    ad = FakeAdapter([pdto(i) for i in range(1, 5)], fail_parcels=[None, AdapterError("x")])
    log = _run(db_session, conn, ad, page_size=2)
    assert log.ok is False and log.diff["partial"] is True
    assert calls == [1]


@pytest.fixture
def api_conn(db_session, monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
    c = ApiConnection(
        service_kind=ServiceKind.BUILDING_REGISTER, provider="p", service_name="s",
        endpoint="https://apis.data.go.kr/svc", key_encrypted=encrypt(KEY), enabled=True,
    )
    db_session.add(c)
    db_session.flush()
    return c


def test_api_run_forces_source_api_whatever_dto_says(db_session, api_conn):
    _run(db_session, api_conn, FakeAdapter([pdto(1, source="MANUAL")], [bdto(1, source="MOCK")]))
    assert db_session.scalar(select(Parcel.source)) == Source.API
    assert db_session.scalar(select(Building.source)) == Source.API


def test_mock_run_forces_source_mock(db_session, conn):
    _run(db_session, conn, FakeAdapter([pdto(1, source="API")]))
    assert db_session.scalar(select(Parcel.source)) == Source.MOCK


def test_api_run_does_not_overwrite_manual_but_fills_empty(db_session, api_conn):
    manual = Parcel(pnu=f"{1:019d}", address="manual address", jimok=None, source=Source.MANUAL)
    mb = Building(register_id="R1", name="manual name", main_use_name="단독주택", source=Source.IMPORT)
    db_session.add_all([manual, mb])
    db_session.flush()
    log = _run(db_session, api_conn, FakeAdapter([pdto(1, source="API")], [bdto(1, [f"{1:019d}"], source="API")]))
    db_session.refresh(manual)
    db_session.refresh(mb)
    assert manual.address == "manual address" and manual.source == Source.MANUAL
    assert manual.jimok == "대"
    assert mb.name == "manual name" and mb.source == Source.IMPORT
    assert mb.etc_use_text == "다세대주택"
    assert log.diff["conflicts"] >= 3
    assert "conflict" in {s["change"] for s in log.diff["samples"]}


def test_mock_run_never_overwrites_or_fills_non_mock_rows(db_session, conn):
    manual = Parcel(pnu=f"{1:019d}", address="manual address", jimok=None, source=Source.MANUAL)
    api = Parcel(pnu=f"{2:019d}", address="api address", source=Source.API)
    db_session.add_all([manual, api])
    db_session.flush()
    log = _run(db_session, conn, FakeAdapter([pdto(1), pdto(2)]))
    db_session.refresh(manual)
    db_session.refresh(api)
    assert manual.jimok is None and manual.address == "manual address"
    assert manual.source == Source.MANUAL
    assert api.address == "api address" and api.source == Source.API
    assert log.diff["conflicts"] >= 2


def test_api_run_may_replace_mock_rows(db_session, api_conn):
    p = Parcel(pnu=f"{1:019d}", address="mock addr", source=Source.MOCK)
    db_session.add(p)
    db_session.flush()
    _run(db_session, api_conn, FakeAdapter([pdto(1)]))
    db_session.refresh(p)
    assert p.address == "addr 1" and p.source == Source.API


def test_failed_run_logs_sanitized_error_without_key(db_session, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
    c = ApiConnection(
        service_kind=ServiceKind.BUILDING_REGISTER, provider="p", service_name="s",
        endpoint="https://apis.data.go.kr/svc", key_encrypted=encrypt(KEY), enabled=True,
    )
    db_session.add(c)
    db_session.flush()

    class Leaky(FakeAdapter):
        def fetch_parcels(self, conn, page, page_size):
            raise AdapterError(
                f"GET https://apis.data.go.kr/svc?serviceKey={KEY}&page=1 failed key={KEY}"
            )

    log = run_sync(db_session, c.id, Leaky(), sleep=_no_sleep)
    assert log.ok is False
    assert KEY not in log.error and "serviceKey=" not in log.error
    assert "AdapterError" in log.error and len(log.error) <= 400
    assert KEY not in str(log.diff) and KEY not in caplog.text


def test_unsafe_endpoint_blocks_sync_and_logs(db_session, monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["10.0.0.1"])
    c = ApiConnection(
        service_kind=ServiceKind.BUILDING_REGISTER, provider="p", service_name="s",
        endpoint="https://internal.example.com/svc", key_encrypted=encrypt(KEY), enabled=True,
    )
    db_session.add(c)
    db_session.flush()
    ad = FakeAdapter([pdto(1)])
    log = run_sync(db_session, c.id, ad, sleep=_no_sleep)
    assert log.ok is False and "UnsafeEndpointError" in log.error and ad.calls == []


# ---- http helper: redirects are never followed --------------------------------------
def test_safe_get_does_not_follow_redirects(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://169.254.169.254/latest"})

    with pytest.raises(AdapterError) as ei:
        safe_get(
            "https://apis.data.go.kr/x", params={"serviceKey": KEY},
            transport=httpx.MockTransport(handler),
        )
    assert len(seen) == 1
    assert KEY not in str(ei.value) and "169.254" not in str(ei.value)


def test_safe_get_maps_transient_and_validates(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
    for status in (429, 500, 503):
        t = httpx.MockTransport(lambda r, s=status: httpx.Response(s))
        with pytest.raises(TransientAdapterError):
            safe_get("https://apis.data.go.kr/x", transport=t)
    t = httpx.MockTransport(lambda r: httpx.Response(401))
    with pytest.raises(AdapterError) as ei:
        safe_get("https://apis.data.go.kr/x", transport=t)
    assert not isinstance(ei.value, TransientAdapterError)

    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(TransientAdapterError):
        safe_get("https://apis.data.go.kr/x", transport=httpx.MockTransport(timeout))
    ok = safe_get(
        "https://apis.data.go.kr/x",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"a": 1})),
    )
    assert ok.json() == {"a": 1}
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["10.0.0.1"])
    with pytest.raises(net.UnsafeEndpointError):
        safe_get(
            "https://apis.data.go.kr/x",
            transport=httpx.MockTransport(lambda r: httpx.Response(200)),
        )


# ---- DNS pinning ---------------------------------------------------------------------
def test_safe_get_pins_validated_ip(monkeypatch):
    lookups = []

    def resolver(host, port):
        lookups.append(host)
        return ["93.184.216.34"] if len(lookups) == 1 else ["10.0.0.1"]

    monkeypatch.setattr(net, "_resolve", resolver)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    safe_get("https://apis.data.go.kr/x", params={"a": "1"}, transport=httpx.MockTransport(handler))
    assert len(lookups) == 1
    req = seen[0]
    assert req.url.host == "93.184.216.34" and req.url.path == "/x"
    assert req.headers["host"] == "apis.data.go.kr"
    assert req.extensions["sni_hostname"] == "apis.data.go.kr"


def test_safe_get_rejects_mixed_public_and_private(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34", "10.0.0.1"])
    seen = []
    with pytest.raises(net.UnsafeEndpointError):
        safe_get(
            "https://apis.data.go.kr/x",
            transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200)),
        )
    assert seen == []


def test_safe_get_falls_back_to_next_validated_address(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34", "93.184.216.35"])
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        if len(hosts) == 1:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200)

    safe_get("https://apis.data.go.kr/x", transport=httpx.MockTransport(handler))
    assert hosts == ["93.184.216.34", "93.184.216.35"]


def test_safe_get_rejects_non_443_port_and_ignores_proxy_env(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda h, p: ["93.184.216.34"])
    with pytest.raises(net.UnsafeEndpointError):
        safe_get("https://apis.data.go.kr:8443/x", transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    created = {}
    real = httpx.Client

    def spy(*a, **kw):
        created.update(kw)
        return real(*a, **kw)

    monkeypatch.setattr(httpx, "Client", spy)
    safe_get("https://apis.data.go.kr/x", transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    assert created["trust_env"] is False and created["follow_redirects"] is False
