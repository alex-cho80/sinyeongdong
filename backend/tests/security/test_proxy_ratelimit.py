"""C3: per-client public rate limit behind the Next proxy, cache-aware limiter,
Retry-After, limiter sweep, minute-floored updated_at, per-account login lockout.

The backend runs under uvicorn with ``--proxy-headers --forwarded-allow-ips
$FORWARDED_ALLOW_IPS`` (only the Next proxy's address). These tests wrap the app in
the SAME uvicorn middleware to prove the composition: a trusted proxy's
X-Forwarded-For selects the bucket, an untrusted peer cannot spoof it.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.config import get_settings
from app.main import app
from app.security.ratelimit import RateLimiter

URL = "/api/public/summary"
PROXY = "10.89.30.10"  # the (only) trusted proxy address in these tests
BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _reset(db_session):
    from app.api.public import reset_public_cache
    from app.db import get_session
    from app.security.ratelimit import public_limiter

    reset_public_cache()
    public_limiter.clear()
    app.dependency_overrides[get_session] = lambda: db_session
    yield
    app.dependency_overrides.clear()
    reset_public_cache()
    public_limiter.clear()


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "public_cache_seconds", 0)  # every request is a cache miss
    monkeypatch.setattr(s, "public_rate_limit", 3)
    return s


def _client(peer: str) -> TestClient:
    return TestClient(ProxyHeadersMiddleware(app, trusted_hosts=PROXY), client=(peer, 5000))


def _get(c: TestClient, xff: str | None = None):
    return c.get(URL, headers={"X-Forwarded-For": xff} if xff else {})


def test_two_forwarded_clients_get_separate_buckets(settings):
    proxy = _client(PROXY)
    assert [_get(proxy, "203.0.113.1").status_code for _ in range(3)] == [200] * 3
    assert _get(proxy, "203.0.113.1").status_code == 429
    # another browser behind the same proxy is NOT affected
    assert _get(proxy, "203.0.113.2").status_code == 200


def test_same_client_over_the_limit_gets_429_with_retry_after(settings):
    proxy = _client(PROXY)
    for _ in range(3):
        _get(proxy, "203.0.113.7")
    r = _get(proxy, "203.0.113.7")
    assert r.status_code == 429
    assert r.headers.get("Retry-After") and 0 < int(r.headers["Retry-After"]) <= 60


def test_untrusted_peer_cannot_spoof_x_forwarded_for(settings):
    attacker = _client("198.51.100.66")
    codes = [_get(attacker, f"203.0.113.{i}").status_code for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]  # bucketed by the real peer, header ignored


def test_rightmost_address_from_the_trusted_proxy_wins(settings):
    """Next appends the real peer: 'client-supplied, real' -> bucket of 'real'."""
    proxy = _client(PROXY)
    codes = [_get(proxy, f"6.6.6.{i}, 203.0.113.9").status_code for i in range(4)]
    assert codes == [200, 200, 200, 429]


def test_cache_hits_do_not_consume_the_limit(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "public_cache_seconds", 60)
    monkeypatch.setattr(s, "public_rate_limit", 2)
    c = _client("198.51.100.5")
    assert {_get(c).status_code for _ in range(20)} == {200}


def test_public_defaults():
    s = get_settings()
    assert s.public_cache_seconds == 60 and s.public_rate_limit == 60


def test_cache_header_follows_setting(monkeypatch):
    monkeypatch.setattr(get_settings(), "public_cache_seconds", 45)
    r = _client("198.51.100.8").get(URL)
    assert r.headers["Cache-Control"] == "public, max-age=45"


def test_updated_at_is_floored_to_the_minute(db_session):
    from tests import factories as f

    f.parcel(db_session, "1" * 19, f.owner(db_session))
    f.rebuild_and_recalc(db_session)
    body = _client("198.51.100.9").get(URL).json()
    assert body["updated_at"] is not None
    from datetime import datetime

    t = datetime.fromisoformat(body["updated_at"].replace("Z", "+00:00"))
    assert t.second == 0 and t.microsecond == 0


def test_limiter_sweep_prunes_expired_keys():
    now = [1000.0]
    rl = RateLimiter(time_fn=lambda: now[0], sweep_at=50)
    for i in range(60):
        rl.hit(f"k{i}", 5, 60)
    now[0] += 61
    rl.hit("fresh", 5, 60)  # > sweep_at keys -> expired ones are dropped
    assert rl.size() == 1


def test_limiter_sweeps_periodically_even_when_small():
    now = [0.0]
    rl = RateLimiter(time_fn=lambda: now[0], sweep_at=10_000, sweep_every_s=300)
    for i in range(5):
        rl.hit(f"k{i}", 5, 60)
    now[0] += 301
    rl.hit("fresh", 5, 60)
    assert rl.size() == 1


# ---- deployment: uvicorn flags, never '*' ------------------------------------------------
def test_dockerfile_runs_uvicorn_with_trusted_proxy_headers():
    lines = (BACKEND / "Dockerfile").read_text().splitlines()
    (cmd,) = [ln for ln in lines if ln.startswith("CMD ")]
    assert "--proxy-headers" in cmd and '--forwarded-allow-ips \\"$FORWARDED_ALLOW_IPS\\"' in cmd
    assert "*" not in cmd


def test_wildcard_forwarded_allow_ips_is_refused(monkeypatch):
    get_settings.cache_clear()
    try:
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("APP_SECRET_KEY", "x" * 40)
        monkeypatch.setenv("CONNECTION_ENC_KEY", "y" * 40)
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
        with pytest.raises(ValueError, match="forwarded_allow_ips"):
            get_settings()
    finally:
        get_settings.cache_clear()


# ---- SEC1: docs exposure fails CLOSED -----------------------------------------------------
def _doc_routes_with_env(env: dict) -> str:
    code = (
        "from app.main import app;from tests.security.route_policy import app_routes;"
        "print(sorted(p for _,p,_i in app_routes(app) if p in "
        "('/docs','/redoc','/openapi.json','/docs/oauth2-redirect')))"
    )
    base = {k: v for k, v in os.environ.items() if k != "APP_ENV"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(BACKEND), env={**base, **env})
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_docs_are_off_when_app_env_is_unset():
    from app.main import docs_kwargs

    assert docs_kwargs(None)["openapi_url"] is None
    assert docs_kwargs("")["docs_url"] is None
    assert _doc_routes_with_env({}) == "[]"


def test_docs_only_for_explicit_dev_or_test():
    from app.main import docs_kwargs

    assert docs_kwargs("dev") == {} and docs_kwargs("test") == {}
    for v in ("DEV", "development", "staging", "prod", "production", " dev"):
        assert docs_kwargs(v)["openapi_url"] is None, v
    assert _doc_routes_with_env({"APP_ENV": "dev"}) != "[]"


def test_config_default_app_env_is_not_dev(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("APP_ENV", raising=False)
    assert Settings.model_fields["app_env"].default == "production"
