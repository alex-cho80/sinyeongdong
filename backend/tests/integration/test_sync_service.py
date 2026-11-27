import uuid

import httpx
import pytest
from sqlalchemy import func, select, text

from app.integrations import http as http_mod
from app.integrations.bld_hub import BldHubAdapter
from app.integrations.juso import JusoAdapter
from app.integrations.land_register import LandRegisterAdapter
from app.integrations.mock import MockAdapter
from app.integrations.runner import run_sync
from app.models import (
    ApiConnection,
    ApiSyncLog,
    AuditLog,
    Building,
    BuildingParcel,
    District,
    DistrictParcel,
    HousingType,
    Owner,
    Ownership,
    Parcel,
    ServiceKind,
    Source,
    User,
)
from app.security.crypto import encrypt
from app.services.sync_service import district_sync_lock_id, sync_district
from tests.integration.apifakes import (
    BLD_URL,
    JUSO_URL,
    LAND_URL,
    PNU_A,
    PNU_B,
    PNU_C,
    Clock,
    FakeServer,
    load,
    public_dns,
    title_item,
    title_page,
)

# the address-step tests count 주소 API calls: exclude the (separate) building-name step
NO_NAMES = {"land", "buildings", "units", "address"}

KEYS = {
    ServiceKind.ADDRESS: "JUSO-KEY-aaaa1111bbbb",
    ServiceKind.BUILDING_REGISTER: "BLD+KEY/cccc2222dddd==",
    ServiceKind.LAND_REGISTER: "LAND-KEY-eeee3333ffff",
}
URLS = {
    ServiceKind.ADDRESS: JUSO_URL,
    ServiceKind.BUILDING_REGISTER: BLD_URL,
    ServiceKind.LAND_REGISTER: LAND_URL,
}


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    public_dns(monkeypatch)


@pytest.fixture
def actor(db_session):
    u = User(email=f"sync-{uuid.uuid4().hex[:6]}@example.com", password_hash="x", role="ADMIN")
    db_session.add(u)
    db_session.flush()
    return u


def _conns(db, kinds=tuple(KEYS)):
    out = {}
    for k in kinds:
        c = ApiConnection(
            service_kind=k, provider="p", service_name=k.value, endpoint=URLS[k],
            key_encrypted=encrypt(KEYS[k]), enabled=True,
        )
        db.add(c)
        out[k] = c
    db.flush()
    return out


def _district(db, pnus, **parcel_kw):
    d = District(name="시험구역")
    db.add(d)
    db.flush()
    for pnu in pnus:
        p = db.scalar(select(Parcel).where(Parcel.pnu == pnu))
        if p is None:
            p = Parcel(pnu=pnu, source=Source.IMPORT, **parcel_kw)
            db.add(p)
            db.flush()
        db.add(DistrictParcel(district_id=d.id, parcel_id=p.id))
    db.flush()
    return d


def _land_body(q):
    body = load("land_with_owner_fields.json")
    rec = body["ladfrlVOList"]["ladfrlVOList"][0]
    pnu = q["pnu"]
    rec.update(pnu=pnu, mnnmSlno=str(int(pnu[11:15])))
    return body


def _title_body(q):
    if q["bun"] == "0012":
        return load("bld_title_two_buildings.json")
    return load("bld_empty.json")


def _atch_body(q):
    if q["bun"] == "0012":
        return load("bld_atch_jibun.json")
    return load("bld_empty.json")


def _server():
    srv = FakeServer()
    srv.route("ladfrlList", _land_body)
    srv.route("/getBrTitleInfo", _title_body)
    srv.route("/getBrAtchJibunInfo", _atch_body)
    srv.route("addrLinkApi.do", load("juso_ok.json"))
    return srv


def _adapters(srv, clock):
    kw = dict(transport=srv.transport, min_interval_s=0, sleep=clock.sleep, now=clock.now)
    return {
        ServiceKind.ADDRESS: JusoAdapter(**kw),
        ServiceKind.BUILDING_REGISTER: BldHubAdapter(**kw),
        ServiceKind.LAND_REGISTER: LandRegisterAdapter(**kw),
    }


def _sync(db, d, actor, srv=None, clock=None, **kw):
    srv = srv or _server()
    clock = clock or Clock()
    kw.setdefault("adapters", _adapters(srv, clock))
    kw.setdefault("jitter", lambda: 0.0)  # deterministic backoff in tests
    return sync_district(db, d.id, actor.id, sleep=clock.sleep, now=clock.now, **kw)


def _parcel(db, pnu):
    return db.scalar(select(Parcel).where(Parcel.pnu == pnu))


def _bld(db, rid):
    return db.scalar(select(Building).where(Building.register_id == rid))


def _linked_pnus(db, building):
    return set(db.scalars(
        select(Parcel.pnu).join(BuildingParcel, BuildingParcel.parcel_id == Parcel.id)
        .where(BuildingParcel.building_id == building.id)
    ))


# ---- targets ---------------------------------------------------------------------------------
def test_no_target_parcels_makes_zero_http_calls(db_session, actor, monkeypatch):
    calls = []
    monkeypatch.setattr(http_mod, "safe_get", lambda *a, **k: calls.append(a) or 1 / 0)
    _conns(db_session)
    d = _district(db_session, [])
    srv = _server()
    rep = _sync(db_session, d, actor, srv)
    assert rep.status == "no_target_parcels"
    assert calls == [] and srv.requests == []
    assert db_session.scalar(select(func.count()).select_from(ApiSyncLog)) == 0
    # other parcels in the DB are never treated as targets
    db_session.add(Parcel(pnu=PNU_A, source=Source.IMPORT))
    db_session.flush()
    assert _sync(db_session, d, actor, srv).status == "no_target_parcels" and srv.requests == []


def test_unknown_district_raises_lookup_error(db_session, actor):
    with pytest.raises(LookupError):
        sync_district(db_session, uuid.uuid4(), actor.id, adapters={})


# ---- full flow -------------------------------------------------------------------------------
def test_sync_district_full_flow_links_buildings_and_marks_bare_land(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    rep = _sync(db_session, d, actor)
    assert rep.status == "ok" and rep.errors == [] and rep.missing_connection == []
    assert rep.targets == 3
    b1, b2 = _bld(db_session, "99999-100000001"), _bld(db_session, "99999-100000002")
    assert _linked_pnus(db_session, b1) == {PNU_A, PNU_B}  # attached lot links lot 13
    assert _linked_pnus(db_session, b2) == {PNU_A}
    assert b1.housing_type_suggested == HousingType.MULTI_UNIT.value
    assert b1.name_hint_villa is True  # "시험빌라" -> hint only
    assert b2.housing_type_suggested == HousingType.MULTI_HOUSEHOLD.value
    assert b1.housing_type == HousingType.UNCLASSIFIED  # never confirmed by a sync
    a, c = _parcel(db_session, PNU_A), _parcel(db_session, PNU_C)
    assert a.jimok == "대" and a.address == "가상시 모의구 시험동 12"
    # lot 13 has no title of its own but carries building 1 (attached lot): not bare land
    assert rep.no_building == [PNU_C]
    assert c.no_building_at is not None and a.no_building_at is None
    assert _parcel(db_session, PNU_B).no_building_at is None
    assert rep.unmatched == []
    logs = db_session.scalars(select(ApiSyncLog)).all()
    assert {log.connection_id for log in logs} and all(log.ok for log in logs)


def test_sync_rows_have_source_api_and_public_summary_data_source_real(
    db_session, actor, client
):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B])
    _sync(db_session, d, actor)
    assert set(db_session.scalars(select(Building.source))) == {Source.API}
    # district parcels were imported by admins: they stay IMPORT, empty fields are filled
    assert set(db_session.scalars(select(Parcel.source))) == {Source.IMPORT}
    r = client.get("/api/public/summary")
    assert r.status_code == 200, r.text
    assert r.json()["data_source"] == "REAL"


def test_api_creates_parcel_source_api_when_absent_is_never_needed(db_session, actor):
    """Targets come only from DistrictParcel rows, so a sync never creates Parcel rows."""
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    before = db_session.scalar(select(func.count()).select_from(Parcel))
    _sync(db_session, d, actor)
    assert db_session.scalar(select(func.count()).select_from(Parcel)) == before


def test_sync_is_idempotent_second_run_has_no_diff(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    _sync(db_session, d, actor)
    snapshot = lambda: (  # noqa: E731
        db_session.scalar(select(func.count()).select_from(Building)),
        db_session.scalar(select(func.count()).select_from(BuildingParcel)),
        sorted((p.pnu, p.address, p.jimok, str(p.area_m2)) for p in db_session.scalars(select(Parcel))),
    )
    first = snapshot()
    rep2 = _sync(db_session, d, actor)
    assert snapshot() == first
    assert rep2.diff["created"] == 0 and rep2.diff["updated"] == 0
    assert rep2.diff["links_created"] == 0


def test_resync_keeps_confirmed_housing_type(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    _sync(db_session, d, actor)
    b1 = _bld(db_session, "99999-100000001")
    b1.housing_type = HousingType.ROW_HOUSE
    b1.housing_type_confirmed_by = actor.id
    b1.housing_type_confirmed_at = func.now()
    db_session.flush()
    _sync(db_session, d, actor)
    db_session.refresh(b1)
    assert b1.housing_type == HousingType.ROW_HOUSE
    assert b1.housing_type_confirmed_by == actor.id
    assert b1.housing_type_suggested == HousingType.MULTI_UNIT.value


def test_manual_building_not_overwritten_and_conflict_recorded(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    db_session.add(Building(register_id="99999-100000001", name="수기 입력 이름", source=Source.MANUAL))
    db_session.flush()
    rep = _sync(db_session, d, actor)
    b1 = _bld(db_session, "99999-100000001")
    assert b1.name == "수기 입력 이름" and b1.source == Source.MANUAL
    assert b1.etc_use_text == "다세대주택"  # empty field filled
    assert rep.diff["conflicts"] >= 1


# ---- failures ----------------------------------------------------------------------------------
def test_sync_district_marks_unmatched_pnu_and_continues(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_C])
    srv = _server()

    def title(q):
        if q["bun"] == "0012":
            return httpx.Response(500)
        return load("bld_empty.json")

    srv.route("/getBrTitleInfo", title)
    clock = Clock()
    rep = _sync(db_session, d, actor, srv, clock)
    assert rep.status == "partial"
    assert [u["pnu"] for u in rep.unmatched] == [PNU_A]
    assert rep.unmatched[0]["reason"] == "lookup_failed"
    assert rep.no_building == [PNU_C]  # the next PNU was still processed
    assert len(rep.errors) == 1 and "Transient" in rep.errors[0]["error"]
    assert "http_500" in rep.errors[0]["error"]
    assert clock.sleeps.count(2.0) >= 1  # retried with backoff (base 2 s) before giving up
    assert _parcel(db_session, PNU_A).no_building_at is None  # failure is not "no building"


def test_bld_hub_http_429_retries_with_backoff(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    state = {"n": 0}

    def title(q):
        state["n"] += 1
        if state["n"] <= 2:
            return httpx.Response(429)
        return _title_body(q)

    srv.route("/getBrTitleInfo", title)
    clock = Clock()
    rep = _sync(db_session, d, actor, srv, clock)
    assert rep.errors == [] and rep.status == "ok"
    assert clock.sleeps[:2] == [2.0, 4.0]
    assert _bld(db_session, "99999-100000001") is not None


def test_fatal_key_error_stops_using_that_connection(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    srv = _server()
    srv.route("/getBrTitleInfo", httpx.Response(403, json=load("gateway_error_30.json")))
    rep = _sync(db_session, d, actor, srv)
    assert srv.calls("/getBrTitleInfo") == 1
    assert rep.status == "partial"
    assert "BUILDING_REGISTER" in rep.disabled_connections
    assert len(rep.unmatched) == 3
    assert _parcel(db_session, PNU_C).jimok == "대"  # land step still ran for every PNU


def _many_pnus(n):
    return [f"99999101001{k:04d}0000" for k in range(1, n + 1)]


def test_403_with_500_targets_stops_after_few_calls_and_dashboard_shows_error(db_session, actor):
    from app.api.admin_dashboard import _connections

    _conns(db_session, [ServiceKind.BUILDING_REGISTER])
    d = _district(db_session, _many_pnus(500))
    srv = FakeServer()
    srv.route("/getBrTitleInfo", httpx.Response(403, json=load("gateway_error_30.json")))
    rep = _sync(db_session, d, actor, srv)
    assert len(srv.requests) <= 5
    assert rep.stopped_early is True and rep.processed < 500
    assert rep.disabled_connections == ["BUILDING_REGISTER"]
    assert "forbidden" in rep.connection_errors["BUILDING_REGISTER"]
    assert len(rep.unmatched) == 500  # every target is accounted for
    log = db_session.scalars(select(ApiSyncLog)).one()
    assert log.ok is False and log.finished_at is not None and "forbidden" in log.error
    for k in KEYS.values():
        assert k not in (log.error or "") and k not in repr(rep.to_dict())
    kinds = {c["service_kind"]: c for c in _connections(db_session)}
    assert kinds["BUILDING_REGISTER"]["status"] == "ERROR"
    assert "forbidden" in kinds["BUILDING_REGISTER"]["last_error"]


def test_breaker_trips_after_5_consecutive_failed_logical_calls(db_session, actor):
    _conns(db_session, [ServiceKind.BUILDING_REGISTER])
    d = _district(db_session, _many_pnus(40))
    srv = FakeServer()
    srv.route("/getBrTitleInfo", httpx.Response(500))
    clock = Clock()
    rep = _sync(db_session, d, actor, srv, clock)
    # retries no longer count: 5 parcels x (1 try + 3 retries), then open (real-run finding)
    assert len(srv.requests) == 20
    assert rep.disabled_connections == ["BUILDING_REGISTER"]
    assert "circuit_open" in rep.connection_errors["BUILDING_REGISTER"]
    assert rep.stopped_early is True


def test_breaker_counter_resets_on_success(db_session, actor):
    _conns(db_session, [ServiceKind.BUILDING_REGISTER])
    pnus = _many_pnus(6)
    d = _district(db_session, pnus)
    srv = FakeServer()
    state = {"n": 0}

    def title(q):  # every PNU: 3 transient failures then success (never 5 in a row)
        state["n"] += 1
        return httpx.Response(503) if state["n"] % 4 else load("bld_empty.json")

    srv.route("/getBrTitleInfo", title)
    rep = _sync(db_session, d, actor, srv)
    assert rep.disabled_connections == [] and rep.errors == []
    assert sorted(rep.no_building) == pnus


def test_pagination_collects_all_items_when_provider_caps_page_size(db_session, actor):
    _conns(db_session, [ServiceKind.BUILDING_REGISTER])
    d = _district(db_session, [PNU_A])
    srv = FakeServer()
    items = [title_item(n) for n in range(1, 26)]

    def title(q):
        page = int(q["pageNo"])
        assert q["numOfRows"] == "100"
        return title_page(items[(page - 1) * 10: page * 10], 25, page, 10)

    srv.route("/getBrTitleInfo", title)
    srv.route("/getBrAtchJibunInfo", load("bld_empty.json"))
    rep = _sync(db_session, d, actor, srv)
    assert db_session.scalar(select(func.count()).select_from(Building)) == 25
    assert srv.calls("/getBrTitleInfo") == 3
    assert rep.truncated == [] and rep.diff.get("truncated") is False


def test_page_cap_hit_is_reported_as_truncated(db_session, actor, monkeypatch):
    from app.services import sync_service

    monkeypatch.setattr(sync_service, "MAX_PAGES", 2)
    _conns(db_session, [ServiceKind.BUILDING_REGISTER])
    d = _district(db_session, [PNU_A])
    srv = FakeServer()
    items = [title_item(n) for n in range(1, 26)]
    srv.route("/getBrTitleInfo", lambda q: title_page(
        items[(int(q["pageNo"]) - 1) * 10: int(q["pageNo"]) * 10], 25, int(q["pageNo"]), 10))
    srv.route("/getBrAtchJibunInfo", load("bld_empty.json"))
    rep = _sync(db_session, d, actor, srv)
    assert rep.truncated == [{"pnu": PNU_A, "step": "BUILDING_REGISTER"}]
    assert rep.diff["truncated"] is True and rep.status == "partial"
    log = db_session.scalars(select(ApiSyncLog)).one()
    assert log.diff["truncated"] is True


def test_address_step_fills_address_when_land_had_none(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()

    def land(q):
        body = _land_body(q)
        rec = body["ladfrlVOList"]["ladfrlVOList"][0]
        rec.pop("ldCodeNm")
        rec.pop("mnnmSlno")
        return body

    srv.route("ladfrlList", land)
    _sync(db_session, d, actor, srv, steps=NO_NAMES)
    p = _parcel(db_session, PNU_A)
    assert p.jimok == "대" and p.address == "가상시 모의구 시험동 12"
    srv2 = _server()
    srv2.route("ladfrlList", land)
    rep2 = _sync(db_session, d, actor, srv2, steps=NO_NAMES)
    assert srv2.calls("addrLinkApi.do") == 0
    assert rep2.diff["created"] == 0 and rep2.diff["updated"] == 0


def test_extra_params_domain_reaches_land_adapter_on_sync(db_session, actor):
    conns = _conns(db_session, [ServiceKind.LAND_REGISTER])
    conns[ServiceKind.LAND_REGISTER].extra_params = {"domain": "consent.example"}
    db_session.flush()
    d = _district(db_session, [PNU_A])
    srv = _server()
    _sync(db_session, d, actor, srv)
    assert srv.params()["domain"] == "consent.example"


def test_missing_connection_skips_step_without_exception(db_session, actor):
    d = _district(db_session, [PNU_A])
    srv = _server()
    rep = _sync(db_session, d, actor, srv)
    assert sorted(rep.missing_connection) == ["ADDRESS", "BUILDING_REGISTER", "LAND_REGISTER"]
    assert srv.requests == []
    assert rep.status == "partial"  # T9B: nothing could be queried -> never "ok"
    # a disabled or key-less connection counts as missing too
    conns = _conns(db_session, [ServiceKind.LAND_REGISTER, ServiceKind.BUILDING_REGISTER])
    conns[ServiceKind.LAND_REGISTER].enabled = False
    conns[ServiceKind.BUILDING_REGISTER].key_encrypted = None
    db_session.flush()
    rep = _sync(db_session, d, actor, srv)
    assert "LAND_REGISTER" in rep.missing_connection
    assert "BUILDING_REGISTER" in rep.missing_connection
    assert srv.requests == []


def test_address_api_used_only_when_address_missing(db_session, actor):
    _conns(db_session, [ServiceKind.BUILDING_REGISTER, ServiceKind.ADDRESS])
    d = _district(db_session, [PNU_A])
    d2 = _district(db_session, [PNU_B], address="이미 있는 주소")
    srv = _server()
    rep = _sync(db_session, d, actor, srv, steps=NO_NAMES)
    assert rep.missing_connection == ["LAND_REGISTER"]
    assert srv.calls("addrLinkApi.do") == 1
    kw = srv.params([i for i, r in enumerate(srv.requests) if r.url.path.endswith("addrLinkApi.do")][0])
    assert kw["keyword"] == "가상시 모의구 시험동 12번지"  # from the register's 대지위치
    assert _parcel(db_session, PNU_A).address == "가상시 모의구 시험동 12"
    srv2 = _server()
    _sync(db_session, d2, actor, srv2, steps=NO_NAMES)
    assert srv2.calls("addrLinkApi.do") == 0
    assert _parcel(db_session, PNU_B).address == "이미 있는 주소"


def test_owner_fields_never_persisted(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    _sync(db_session, d, actor)
    assert db_session.scalar(select(func.count()).select_from(Owner)) == 0
    assert db_session.scalar(select(func.count()).select_from(Ownership)) == 0
    for table in ("parcels", "buildings", "api_sync_logs", "audit_logs", "calculation_snapshots"):
        dump = db_session.execute(text(f"SELECT CAST(t.* AS text) FROM {table} t")).scalars().all()
        joined = "\n".join(dump)
        for planted in ("홍길순테스트", "비밀로"):
            assert planted not in joined, table


def test_keys_never_in_report_logs_or_audit(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B])
    srv = _server()
    body = load("land_error_invalid_key.json")
    body["ladfrlVOList"]["message"] = f"key {KEYS[ServiceKind.LAND_REGISTER]} rejected"
    srv.route("ladfrlList", body)
    rep = _sync(db_session, d, actor, srv)
    texts = [repr(rep.to_dict())]
    texts += [f"{s.error}{s.diff}" for s in db_session.scalars(select(ApiSyncLog))]
    texts += [str(a.detail) for a in db_session.scalars(select(AuditLog))]
    joined = "\n".join(texts)
    for k in KEYS.values():
        assert k not in joined
    assert "INVALID_KEY" in joined


def test_recalculate_runs_once_at_the_end(db_session, actor, monkeypatch):
    from app.services import consent_service

    calls = []
    orig = consent_service.recalculate
    monkeypatch.setattr(consent_service, "recalculate", lambda db, *a, **k: calls.append(1) or orig(db))
    _conns(db_session)
    d = _district(db_session, [PNU_A, PNU_B, PNU_C])
    rep = _sync(db_session, d, actor)
    assert calls == [1] and rep.recalculated is True


def test_district_lock_id_is_stable():
    assert district_sync_lock_id() == district_sync_lock_id()


# ---- runner fix: any sync gives buildings a suggestion ------------------------------------------
def test_mock_sync_sets_housing_suggestion(db_session):
    c = ApiConnection(
        service_kind=ServiceKind.MOCK, provider="mock", service_name="mock",
        endpoint="mock://local", enabled=True,
    )
    db_session.add(c)
    db_session.flush()
    run_sync(db_session, c.id, MockAdapter(), sleep=lambda s: None)
    rows = db_session.scalars(select(Building)).all()
    assert rows and all(b.housing_type_suggested for b in rows)
    villa = next(b for b in rows if b.name == "새롬빌라")
    assert villa.name_hint_villa is True
    assert villa.housing_type_suggested == HousingType.UNCLASSIFIED.value
    assert all(b.housing_type == HousingType.UNCLASSIFIED for b in rows)


def test_land_no_record_answers_are_not_found_and_never_trip_the_breaker(db_session, actor):
    """Live finding: V-World answers a PNU without a record with a `response` envelope
    (totalCount 0). Six such PNUs in a row (> BREAKER_THRESHOLD) are 'not_found', not errors."""
    _conns(db_session)
    pnus = [f"{9999910100100500000 + k * 10000:019d}" for k in range(6)]
    d = _district(db_session, pnus)
    srv = _server()
    srv.route("ladfrlList", {"response": {"error": "", "message": "", "numOfRows": "10",
                                          "pageNo": "1", "totalCount": 0}})
    rep = _sync(db_session, d, actor, srv)
    land = [u for u in rep.unmatched if u["step"] == "LAND_REGISTER"]
    assert len(land) == 6 and {u["reason"] for u in land} == {"not_found"}
    assert not [e for e in rep.errors if e["step"] == "LAND_REGISTER"]
    assert "LAND_REGISTER" not in rep.disabled_connections
    assert "LAND_REGISTER" not in rep.connection_errors
    assert srv.calls("ladfrlList") == 6  # every PNU was still asked
