"""공개 화면 갱신 (GitHub Pages snapshot, docs/21). GitHub is a fake (httpx.MockTransport): no
real outbound call is ever made (conftest also disables the real network transport)."""
import base64
import json
import logging
import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.engine.types import OwnerKind
from app.integrations import github_pages
from app.integrations import http as http_mod
from app.integrations import net
from app.models import ApiConnection, AuditLog, HousingType, Owner, ServiceKind, Source
from app.security import crypto
from app.services import pages_publish as pp
from tests.api.test_public import bld, snap
from tests.leaks import has_phone, has_token, json_keys

H = "X-CSRF-Token"
BASE = "/api/admin/publish"
TOKEN = "test-only-not-a-real-token-0123456789-zqxj"
OWNER_NAME = "홍길동비밀"
OWNER_CONTACT = "010-5555-4444"
CONTENTS = "/repos/alex-cho80/sinyeongdong/contents/public-data/summary.json"


class FakeGithub:
    """The contents API of one repository branch; records every request."""

    def __init__(self, fail_status: int | None = None):
        self.file: bytes | None = None
        self.sha: str | None = None
        self.requests: list[httpx.Request] = []
        self.puts: list[dict] = []
        self.fail_status = fail_status
        self.n = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["host"] == "api.github.com"
        assert request.url.path == CONTENTS
        if self.fail_status:
            return httpx.Response(self.fail_status, json={"message": f"Bad credentials {TOKEN}"})
        if request.method == "GET":
            assert request.url.params["ref"] == "gh-pages"
            if self.file is None:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"sha": self.sha, "encoding": "base64",
                                              "content": base64.b64encode(self.file).decode()})
        assert request.method == "PUT"
        body = json.loads(request.content)
        assert body.get("sha") == self.sha
        self.puts.append(body)
        self.n += 1
        self.file = base64.b64decode(body["content"])
        self.sha = f"{self.n:040x}"
        return httpx.Response(201, json={"commit": {"sha": f"{self.n:040d}"},
                                         "content": {"sha": self.sha}})


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from app.api.public import reset_public_cache
    from app.config import get_settings
    from app.security.ratelimit import public_limiter

    monkeypatch.setenv("PAGES_MIN_CELL", "0")  # the dev .env may set it; tests start from the default
    get_settings.cache_clear()

    github_pages.breaker.reset()
    reset_public_cache()
    public_limiter.clear()
    yield
    github_pages.breaker.reset()
    reset_public_cache()
    public_limiter.clear()


@pytest.fixture
def gh(monkeypatch):
    fake = FakeGithub()
    real = http_mod.safe_request

    def via_fake(method, url, **kw):
        kw["transport"] = httpx.MockTransport(fake.handler)
        return real(method, url, **kw)

    monkeypatch.setattr(http_mod, "safe_request", via_fake)
    return fake


@pytest.fixture
def login_as(sclient, make_user, full_login):
    def _go(role="ADMIN"):
        u = make_user(f"{role.lower()}-pages@example.com", role=role)
        return full_login(u)

    return _go


@pytest.fixture
def settings_env(monkeypatch):
    """Set env vars for Settings for one test (the settings object is cached)."""
    from app.config import get_settings

    def _set(**kw):
        for k, v in kw.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield _set
    for k in ("PUBLIC_MIN_CELL", "PAGES_MIN_CELL", "GITHUB_PAGES_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    os.environ["PUBLIC_MIN_CELL"] = "5"
    get_settings.cache_clear()


def _real_data(db):
    bld(db, 6, HousingType.DETACHED)
    db.add(Owner(kind=OwnerKind.PRIVATE, display_name=OWNER_NAME,
                 contact_encrypted=crypto.encrypt(OWNER_CONTACT), source=Source.IMPORT))
    db.flush()


def _store_token(sclient, login_as):
    csrf = login_as("SUPER_ADMIN")
    r = sclient.post(f"{BASE}/token", json={"token": TOKEN}, headers={H: csrf})
    assert r.status_code == 200, r.text
    assert TOKEN not in r.text
    return csrf


def _preview(sclient, csrf):
    r = sclient.post(f"{BASE}/preview", headers={H: csrf})
    assert r.status_code == 200, r.text
    return r.json()


def _confirm(sclient, csrf, p):
    return sclient.post(BASE, json={"generated_at": p["generated_at"], "sha256": p["sha256"]},
                        headers={H: csrf})


# ---- the document ----------------------------------------------------------------------------
def test_preview_is_the_public_summary_in_an_envelope(sclient, login_as, db_session):
    _real_data(db_session)
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10, intent_rate=0.25)
    csrf = login_as("ADMIN")
    p = _preview(sclient, csrf)
    doc = json.loads(p["content"])
    assert set(doc) == pp.ENVELOPE_KEYS
    public = sclient.get("/api/public/summary").json()
    assert doc["summary"] == public  # same allow-list, same numbers (PUBLIC_MIN_CELL=5 here)
    assert doc["mock_data"] is False and p["publishable"] is True and p["refusals"] == []
    assert doc["policy"] == {"approved": False, "provisional": True}
    assert doc["schema_version"] == 1
    gen = datetime.fromisoformat(doc["generated_at"])
    assert gen.second == 0 and gen.microsecond == 0 and gen.tzinfo is not None
    assert p["sha256"] == pp.sha256_of(p["content"].encode())
    assert p["content"].endswith("\n")


def test_preview_has_no_personal_data(sclient, login_as, db_session):
    _real_data(db_session)
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    p = _preview(sclient, login_as("ADMIN"))
    text = p["content"]
    assert not has_token(text, OWNER_NAME) and not has_token(text, OWNER_CONTACT)
    assert not has_phone(text)
    keys = json_keys(json.loads(text))
    for bad in ("owner", "name", "display_name", "contact", "phone", "email", "voter_id",
                "document", "unit_id", "owner_id", "address"):
        assert bad not in keys, bad
    assert "@" not in text  # no e-mail (e.g. of the admin who published)


def test_min_cell_floor_is_5_even_when_the_env_says_1(sclient, login_as, db_session, settings_env):
    settings_env(PUBLIC_MIN_CELL="1")
    _real_data(db_session)
    snap(db_session, agree=4, disagree=10, pending=10, unknown=16)
    pub = sclient.get("/api/public/summary").json()
    assert pub["min_cell"] == 1 and pub["building"]["counts"]["agree"] == 4  # operator choice (dev)
    p = _preview(sclient, login_as("ADMIN"))
    s = json.loads(p["content"])["summary"]
    assert s["min_cell"] == 5 and p["min_cell"] == 5
    assert s["building"]["counts"]["agree"] == {"suppressed": True, "lt": 5}
    assert s["building"]["intent_rate"] is None and s["building"]["voter_units"] is None


def test_min_cell_above_the_floor_is_kept(sclient, login_as, db_session, settings_env):
    settings_env(PUBLIC_MIN_CELL="7")
    snap(db_session, agree=6, disagree=10, pending=10, unknown=16)
    s = json.loads(_preview(sclient, login_as("ADMIN"))["content"])["summary"]
    assert s["min_cell"] == 7 and s["building"]["counts"]["agree"] == {"suppressed": True, "lt": 7}


def test_unknown_is_never_zero_and_unavailable_stays_null(sclient, login_as, db_session):
    _real_data(db_session)  # no snapshot: nothing computed
    p = _preview(sclient, login_as("ADMIN"))
    s = json.loads(p["content"])["summary"]
    assert s["building"]["status"] == "UNAVAILABLE" and s["building"]["intent_rate"] is None
    assert s["land"]["intent_rate"] is None
    assert p["publishable"] is False and "no_snapshot" in p["refusals"]


# ---- refusals --------------------------------------------------------------------------------
@pytest.mark.parametrize("sources", [[Source.MOCK], [Source.MOCK, Source.IMPORT]])
def test_mock_or_mixed_data_is_never_published(sclient, login_as, db_session, gh, sources):
    for i, src in enumerate(sources):
        db_session.add(Owner(kind=OwnerKind.PRIVATE, display_name=f"o{i}", source=src))
    db_session.flush()
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    _store_token(sclient, login_as)
    csrf = login_as("ADMIN")
    p = _preview(sclient, csrf)
    doc = json.loads(p["content"])
    assert doc["mock_data"] is True and p["publishable"] is False
    assert p["refusals"] == ["mock_data_present"]
    assert doc["summary"]["data_source"] in ("MOCK", "MIXED")  # MIXED is never collapsed
    r = _confirm(sclient, csrf, p)
    assert r.status_code == 422 and r.json()["detail"] == "mock_data_present"
    assert gh.requests == []  # GitHub never contacted


def test_publish_without_token_is_refused(sclient, login_as, db_session, gh):
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    csrf = login_as("ADMIN")
    st = sclient.get(f"{BASE}/status").json()
    assert st["token_configured"] is False and st["token_source"] is None
    r = _confirm(sclient, csrf, _preview(sclient, csrf))
    assert r.status_code == 409 and r.json()["detail"] == "token_not_configured"
    assert gh.requests == []


def test_stale_preview_is_refused(sclient, login_as, db_session, gh):
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    _store_token(sclient, login_as)
    csrf = login_as("ADMIN")
    p = _preview(sclient, csrf)
    # data changed after the dry run (a later snapshot)
    snap(db_session, agree=20, disagree=10, pending=10, unknown=10,
         when=datetime.now(UTC) + timedelta(seconds=5))
    r = _confirm(sclient, csrf, p)
    assert r.status_code == 409 and r.json()["detail"] == "preview_stale"
    old = (datetime.now(UTC) - timedelta(minutes=30)).replace(second=0, microsecond=0)
    r = sclient.post(BASE, json={"generated_at": old.isoformat(), "sha256": p["sha256"]},
                     headers={H: csrf})
    assert r.status_code == 409 and r.json()["detail"] == "preview_stale"
    assert gh.puts == []


# ---- publish -----------------------------------------------------------------------------------
def test_publish_commits_exactly_the_previewed_bytes(sclient, login_as, db_session, gh):
    _real_data(db_session)
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    _store_token(sclient, login_as)
    csrf = login_as("ADMIN")
    p = _preview(sclient, csrf)
    r = _confirm(sclient, csrf, p)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["ok"] is True and out["unchanged"] is False and out["sha256"] == p["sha256"]
    assert gh.file == p["content"].encode("utf-8")
    put = gh.puts[0]
    assert put["branch"] == "gh-pages"
    assert put["committer"] == github_pages.COMMITTER and put["author"] == github_pages.COMMITTER
    assert "@example.com" not in json.dumps(put)  # the admin's identity is not in the commit
    auth = [q.headers["authorization"] for q in gh.requests]
    assert auth and all(a == f"Bearer {TOKEN}" for a in auth)
    assert all(TOKEN not in str(q.url) for q in gh.requests)
    st = out["status"]
    assert st["last_published"]["sha256"] == p["sha256"]
    assert st["last_published"]["generated_at"] == p["generated_at"]

    # the same bytes again: nothing is committed
    r = _confirm(sclient, csrf, _preview(sclient, csrf))
    assert r.status_code == 200 and r.json()["unchanged"] is True
    assert len(gh.puts) == 1

    rows = db_session.scalars(select(AuditLog).where(AuditLog.action == pp.AUDIT_PUBLISH)).all()
    assert [r.detail["ok"] for r in rows] == [True, True]


def test_github_failure_is_mapped_and_opens_the_breaker(sclient, login_as, db_session, gh, caplog):
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    _store_token(sclient, login_as)
    csrf = login_as("ADMIN")
    gh.fail_status = 401
    caplog.set_level(logging.DEBUG)
    texts = []
    for _ in range(github_pages.BREAKER_THRESHOLD):
        r = _confirm(sclient, csrf, _preview(sclient, csrf))
        assert r.status_code == 502 and r.json()["detail"] == "github_unauthorized"
        texts.append(r.text)
    n = len(gh.requests)
    r = _confirm(sclient, csrf, _preview(sclient, csrf))
    assert r.status_code == 503 and r.json()["detail"] == "circuit_open"
    assert len(gh.requests) == n  # the open breaker makes no call
    st = sclient.get(f"{BASE}/status").json()
    assert st["breaker"]["open"] is True
    texts.append(r.text)
    texts.append(json.dumps(st))
    audits = [f"{a.action}{a.target}{a.detail}" for a in db_session.scalars(select(AuditLog))]
    for t in texts + audits + [caplog.text]:
        assert TOKEN not in t and "Bad credentials" not in t


def test_network_error_is_a_code(sclient, login_as, db_session, monkeypatch):
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    _store_token(sclient, login_as)
    csrf = login_as("ADMIN")  # no fake: conftest refuses the real network
    r = _confirm(sclient, csrf, _preview(sclient, csrf))
    assert r.status_code == 502 and r.json()["detail"] == "network_error"


def test_private_address_is_refused_by_the_ssrf_guard(sclient, login_as, db_session, monkeypatch):
    snap(db_session, agree=10, disagree=10, pending=10, unknown=10)
    _store_token(sclient, login_as)
    csrf = login_as("ADMIN")
    monkeypatch.setattr(net, "_resolve", lambda host, port: ["10.0.0.5"])
    r = _confirm(sclient, csrf, _preview(sclient, csrf))
    assert r.status_code == 502 and r.json()["detail"] == "unsafe_endpoint"


# ---- token handling ----------------------------------------------------------------------------
def test_token_is_encrypted_and_never_returned(sclient, login_as, db_session):
    csrf = _store_token(sclient, login_as)
    row = db_session.scalars(select(ApiConnection).where(
        ApiConnection.service_kind == ServiceKind.GITHUB_PAGES)).one()
    assert row.key_encrypted and TOKEN not in row.key_encrypted
    assert crypto.decrypt(row.key_encrypted) == TOKEN
    for path in (f"{BASE}/status", "/api/admin/connections", "/api/admin/dashboard"):
        r = sclient.get(path)
        assert TOKEN not in r.text and TOKEN[-4:] not in r.text, path
    st = sclient.get(f"{BASE}/status").json()
    assert st["token_configured"] is True and st["token_source"] == "STORED"
    # the generic connections API never shows or edits this row
    assert all(c["service_kind"] != "GITHUB_PAGES" for c in sclient.get("/api/admin/connections").json())
    assert sclient.post(f"/api/admin/connections/{row.id}/test", headers={H: csrf}).status_code == 404
    r = sclient.post("/api/admin/connections", headers={H: csrf}, json={
        "service_kind": "GITHUB_PAGES", "service_name": "x", "endpoint": "https://api.github.com",
        "api_key": TOKEN})
    assert r.status_code == 422 and TOKEN not in r.text
    audits = [f"{a.target}{a.detail}" for a in db_session.scalars(select(AuditLog))]
    assert all(TOKEN not in a for a in audits)
    r = sclient.delete(f"{BASE}/token", headers={H: csrf})
    assert r.status_code == 200 and r.json()["token_configured"] is False


def test_env_token_fallback(sclient, login_as, settings_env):
    settings_env(GITHUB_PAGES_TOKEN=TOKEN)
    login_as("ADMIN")
    r = sclient.get(f"{BASE}/status")
    assert r.json()["token_source"] == "ENV" and TOKEN not in r.text


def test_token_entry_is_super_admin_only(sclient, login_as):
    csrf = login_as("ADMIN")
    r = sclient.post(f"{BASE}/token", json={"token": TOKEN}, headers={H: csrf})
    assert r.status_code == 403 and TOKEN not in r.text


@pytest.mark.parametrize("role", ["DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"])
def test_other_roles_cannot_publish(sclient, login_as, role):
    csrf = login_as(role)
    assert sclient.get(f"{BASE}/status").status_code == 403
    assert sclient.post(f"{BASE}/preview", headers={H: csrf}).status_code == 403
    assert sclient.post(BASE, headers={H: csrf}, json={"generated_at": "x", "sha256": "0" * 64}).status_code == 403


def test_csrf_required(sclient, login_as):
    login_as("ADMIN")
    assert sclient.post(f"{BASE}/preview").status_code == 403


# ---- unit --------------------------------------------------------------------------------------
@pytest.mark.parametrize("repo,branch,path", [
    ("a/../b", "gh-pages", "public-data/summary.json"),
    ("evil.com/x", "gh-pages", "x/../y.json"),
    ("alex-cho80/sinyeongdong", "gh-pages", "../summary.json"),
    ("alex-cho80/sinyeongdong", "..", "public-data/summary.json"),
    ("alex-cho80/sinyeongdong", "gh-pages", "public-data/summary.html"),
])
def test_target_validation(repo, branch, path):
    with pytest.raises(github_pages.GithubPublishError):
        github_pages.publish_file(github_pages.Target(repo, branch, path), TOKEN, b"{}", "m")


def test_only_api_github_com_is_contacted():
    t = github_pages.Target("alex-cho80/sinyeongdong", "gh-pages", "public-data/summary.json")
    assert github_pages._url(t).startswith("https://api.github.com/repos/alex-cho80/sinyeongdong/")


def test_explicit_pages_min_cell_lets_the_operator_publish_every_count(sclient, login_as, db_session, settings_env):
    """PAGES_MIN_CELL is an explicit operator decision (default 0 = the floor rule above)."""
    settings_env(PUBLIC_MIN_CELL="5", PAGES_MIN_CELL="1")
    _real_data(db_session)
    snap(db_session, agree=4, disagree=10, pending=10, unknown=16)
    p = _preview(sclient, login_as("ADMIN"))
    s = json.loads(p["content"])["summary"]
    assert s["min_cell"] == 1 and p["min_cell"] == 1
    assert s["building"]["counts"]["agree"] == 4
    assert s["building"]["voter_units"] == 40 and s["building"]["intent_rate"] is not None
    # still no personal data and no owner-level fields
    assert "display_name" not in p["content"] and "contact" not in p["content"]


def test_pages_min_cell_zero_keeps_the_floor(sclient, login_as, db_session, settings_env):
    settings_env(PUBLIC_MIN_CELL="1", PAGES_MIN_CELL="0")
    _real_data(db_session)
    snap(db_session, agree=4, disagree=10, pending=10, unknown=16)
    assert _preview(sclient, login_as("ADMIN"))["min_cell"] == 5
