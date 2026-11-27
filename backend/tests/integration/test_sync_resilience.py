"""Real-run finding (dev DB, real 건축HUB key): a gateway 503 followed by a 200 HTML/empty page
opened the breaker after a couple of parcels because every RETRY counted. Now:
- a 200 that is not JSON is TRANSIENT (retried), with a safe diagnostic (never the key);
- transient retries use a longer jittered backoff (base 2 s, x2, up to 3 retries) and honour
  Retry-After (capped);
- the breaker counts a failed LOGICAL call (after its retries), not each attempt;
- the report says how many parcels were skipped once a connection stopped (re-run resumes)."""
import httpx
import pytest

from app.integrations.base import TransientAdapterError
from app.integrations.bld_hub import BldHubAdapter
from app.models import ServiceKind
from tests.integration.apifakes import BLD_URL, PNU_A, Clock, FakeServer, load
from tests.integration.test_sync_service import (  # noqa: F401 - fixtures
    _bld,
    _conns,
    _district,
    _dns,
    _many_pnus,
    _server,
    _sync,
    _title_body,
    actor,
)

KEY = "BLD+KEY/cccc2222dddd=="


def _seq(*steps):
    """Route handler answering successive calls with the given steps (last one repeats)."""
    state = {"n": 0}

    def h(q):
        i = min(state["n"], len(steps) - 1)
        state["n"] += 1
        s = steps[i]
        return s(q) if callable(s) else s

    return h


def html(_q=None):
    return httpx.Response(200, text=f"<html><body>Service Unavailable {KEY}</body></html>",
                          headers={"content-type": "text/html"})


# ---- adapter layer ---------------------------------------------------------------------------
@pytest.mark.parametrize("resp", [
    httpx.Response(200, text="<html>gateway</html>", headers={"content-type": "text/html"}),
    httpx.Response(200, text="", headers={"content-type": "application/json"}),
    httpx.Response(200, text="<OpenAPI_ServiceResponse><cmmMsgHeader/></OpenAPI_ServiceResponse>",
                   headers={"content-type": "application/xml"}),
])
def test_a_200_that_is_not_json_is_transient_with_a_safe_diagnostic(resp, monkeypatch):
    from tests.integration.apifakes import public_dns
    from tests.integration.test_bld_hub import _cfg, _title

    public_dns(monkeypatch)
    srv = FakeServer()
    srv.route("/getBrTitleInfo", resp)
    with pytest.raises(TransientAdapterError) as ei:
        _title(BldHubAdapter(transport=srv.transport, min_interval_s=0))
    msg = str(ei.value)
    assert msg.startswith("malformed_response:not_json") and "http=200" in msg and "len=" in msg
    assert "type=" in msg


def test_not_json_diagnostic_never_contains_the_key(monkeypatch):
    from tests.integration.apifakes import public_dns
    from tests.integration.test_bld_hub import RAW_KEY, _cfg, _title

    public_dns(monkeypatch)
    srv = FakeServer()
    srv.route("/getBrTitleInfo", httpx.Response(200, text=f"oops serviceKey={RAW_KEY} {RAW_KEY}"))
    with pytest.raises(TransientAdapterError) as ei:
        _title(BldHubAdapter(transport=srv.transport, min_interval_s=0))
    assert RAW_KEY not in str(ei.value) and "head=" in str(ei.value)


def test_bld_hub_default_min_interval_is_one_second():
    # title + 부속지번 + 전유공용면적 per parcel: three calls per lot against one gateway quota
    assert BldHubAdapter().min_interval_s == 1.0


# ---- sync layer ------------------------------------------------------------------------------
def test_503_then_not_json_then_ok_succeeds_with_jittered_backoff(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    srv.route("/getBrTitleInfo", _seq(httpx.Response(503), html, _title_body))
    clock = Clock()
    rep = _sync(db_session, d, actor, srv, clock, jitter=lambda: 0.5)
    assert rep.errors == [] and rep.status == "ok", rep.errors
    assert _bld(db_session, "99999-100000001") is not None
    # base 2 s x 2^attempt, +25% jitter at most (here 0.5 -> +12.5%)
    assert [s for s in clock.sleeps if s >= 2][:2] == [pytest.approx(2.25), pytest.approx(4.5)]


def test_retry_after_is_honoured_and_capped(db_session, actor):
    _conns(db_session)
    d = _district(db_session, [PNU_A])
    srv = _server()
    srv.route("/getBrTitleInfo", _seq(httpx.Response(503, headers={"Retry-After": "7"}),
                                      httpx.Response(503, headers={"Retry-After": "86400"}),
                                      _title_body))
    clock = Clock()
    rep = _sync(db_session, d, actor, srv, clock)
    assert rep.status == "ok"
    big = [s for s in clock.sleeps if s >= 2]
    assert big[:2] == [7.0, 60.0]  # Retry-After wins over the 2 s/4 s backoff; capped at 60 s


def test_one_not_json_inside_the_retries_never_counts_toward_the_breaker(db_session, actor):
    _conns(db_session, [ServiceKind.BUILDING_REGISTER])
    pnus = _many_pnus(8)
    d = _district(db_session, pnus)
    srv = FakeServer()
    calls = {"n": 0}

    def title(q):
        calls["n"] += 1
        return html() if calls["n"] % 2 == 1 else load("bld_empty.json")  # every first try fails

    srv.route("/getBrTitleInfo", title)
    srv.route("/getBrAtchJibunInfo", load("bld_empty.json"))
    rep = _sync(db_session, d, actor, srv)
    assert rep.disabled_connections == [] and rep.errors == []
    assert calls["n"] == 16 and rep.processed == 8


def test_breaker_opens_after_five_failed_logical_calls_and_reports_the_skipped(db_session, actor):
    _conns(db_session, [ServiceKind.BUILDING_REGISTER])
    d = _district(db_session, _many_pnus(9))
    srv = FakeServer()
    srv.route("/getBrTitleInfo", httpx.Response(503))
    rep = _sync(db_session, d, actor, srv)
    assert len(srv.requests) == 5 * 4  # 5 parcels x (1 try + 3 retries), then open
    assert rep.disabled_connections == ["BUILDING_REGISTER"]
    assert "circuit_open" in rep.connection_errors["BUILDING_REGISTER"]
    assert rep.parcels_skipped == 4  # parcels 6..9 never queried
    assert rep.rerun_resumes is True  # re-running continues (idempotent upserts)
