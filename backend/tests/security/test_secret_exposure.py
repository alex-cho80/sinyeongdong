"""Secret exposure (spec 14: 'Secret 노출 여부 검증').

(a) nothing secret is committed, (b) .env.example is placeholders only and documents every
setting, (c) a saved API key never comes back in any response, log or DB row except
encrypted, (d) the frontend bundle surface carries no secrets.

Repo-level checks need the repository mounted (see tests/security/repo.py).
"""
import base64
import json
import math
import re
from urllib.parse import quote, quote_plus

import pytest
import yaml
from sqlalchemy import select, text

from app.config import Settings
from app.integrations.base import AdapterError, TestResult
from app.models import ApiSyncLog, AuditLog
from tests.security import world as W
from tests.security.repo import require_repo, tracked_files
from tests.security.route_policy import ALL_ROLES
from tests.security.test_pii_exposure import SUPER_EP, _all_rows, _login, endpoints, world  # noqa: F401

H = "X-CSRF-Token"

# ----------------------------------------------------------------------------- (a) repo
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".pdf",
              ".xlsx", ".zip", ".pbf", ".webp", ".svg"}
SKIP_NAMES = {"package-lock.json"}  # integrity hashes are public content digests
PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")
KNOWN_PREFIX = re.compile(
    r"(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9]{32,}|"
    r"sk_live_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}|"
    r"-----BEGIN PGP PRIVATE|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)
FERNET_KEY = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}=(?![A-Za-z0-9])")
TOKEN = re.compile(r"[A-Za-z0-9+/=_-]{32,}")
# e2e-only throwaway values, allowed only in these locations (asserted below)
E2E_THROWAWAY = {"JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "e2e-Throwaway-Passw0rd!"}
E2E_PATH_PREFIXES = ("docker-compose.yml", "frontend/e2e/", "frontend/playwright.config.ts",
                     "frontend/package.json", "backend/tests/", "frontend/tests/")


def is_alphabet_constant(tok: str) -> bool:
    """e.g. the password generator's character set: 8+ consecutive ASCII code points."""
    run = 1
    for a, b in zip(tok, tok[1:]):
        run = run + 1 if ord(b) == ord(a) + 1 else 1
        if run >= 8:
            return True
    return False


SELF = "backend/tests/security/test_secret_exposure.py"


def entropy(s: str) -> float:
    return -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s))


def _text_files(root):
    for p in tracked_files(root):
        if p.suffix.lower() in BINARY_EXT or p.name in SKIP_NAMES:
            continue
        try:
            if p.stat().st_size > 1_000_000:
                continue
            yield p, p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


def secret_findings(rel: str, content: str) -> list[str]:
    """Pure function so the scanner itself can be tested (see test_scanner_detects_*)."""
    out = []
    if PRIVATE_KEY.search(content):
        out.append(f"{rel}: private key header")
    for m in KNOWN_PREFIX.finditer(content):
        out.append(f"{rel}: known secret format {m.group(0)[:8]}...")
    for m in FERNET_KEY.finditer(content):
        out.append(f"{rel}: Fernet-key-shaped value {m.group(0)[:6]}...")
    for m in TOKEN.finditer(content):
        tok = m.group(0)
        if tok in E2E_THROWAWAY or is_alphabet_constant(tok):
            continue
        # identifiers/paths/words are low entropy; random keys/tokens are not
        if (entropy(tok) >= 4.6 and len(set(tok)) >= 20
                and re.search(r"[A-Z]", tok) and re.search(r"[a-z]", tok)
                and re.search(r"\d", tok)):
            out.append(f"{rel}: high-entropy token {tok[:6]}... ({entropy(tok):.2f} bits)")
    return out


def test_scanner_detects_planted_secrets():
    """The scanner is not vacuous: it flags each class of planted (fake) secret."""
    fake_fernet = base64.urlsafe_b64encode(b"0123456789abcdef0123456789abcdef").decode()
    assert secret_findings("x", "-----BEGIN RSA PRIVATE KEY-----\nabc")
    assert secret_findings("x", "key = AKIAABCDEFGHIJKLMNOP")
    assert secret_findings("x", f"CONNECTION_ENC_KEY={fake_fernet}")
    assert secret_findings("x", "token=Zx9Qm2LpV7sT4wYb1HkR8nCjD5fG3aEu6")
    assert not secret_findings("x", "def test_contact_absent_from_every_endpoint_except_owner")
    assert not secret_findings("x", "APP_SECRET_KEY=change-me-long-random-string")


def test_no_secrets_in_git_tracked_files():
    root = require_repo()
    findings, n = [], 0
    for p, content in _text_files(root):
        n += 1
        rel = str(p.relative_to(root))
        if rel == SELF:  # this file plants fake secrets to prove the scanner works
            continue
        findings += secret_findings(rel, content)
    assert n > 100
    assert not findings, findings


def test_env_files_are_not_tracked_and_are_ignored():
    root = require_repo()
    names = [str(p.relative_to(root)) for p in tracked_files(root)]
    env_like = [n for n in names if re.search(r"(^|/)\.env(\..+)?$", n) and not n.endswith(".example")]
    assert not env_like, env_like
    assert ".env.example" in names
    ignore = (root / ".gitignore").read_text().splitlines()
    assert ".env" in ignore
    key_files = [n for n in names if re.search(r"\.(pem|key|p12|pfx|jks)$", n)]
    assert not key_files, key_files


def test_e2e_throwaway_credentials_only_in_e2e_locations():
    root = require_repo()
    offenders = []
    for p, content in _text_files(root):
        rel = str(p.relative_to(root))
        if any(v in content for v in E2E_THROWAWAY) and not rel.startswith(E2E_PATH_PREFIXES):
            offenders.append(rel)
    assert not offenders, offenders


SENSITIVE_ENV = re.compile(r"(PASSWORD|SECRET|KEY|TOKEN|TOTP)", re.IGNORECASE)


def test_compose_has_no_literal_secrets_outside_e2e_profile():
    root = require_repo()
    compose = yaml.safe_load((root / "docker-compose.yml").read_text())
    literal, checked_e2e = [], 0
    for name, svc in compose["services"].items():
        env = svc.get("environment") or {}
        if isinstance(env, list):
            env = dict(e.split("=", 1) for e in env)
        e2e = "e2e" in (svc.get("profiles") or [])
        for k, v in env.items():
            v = "" if v is None else str(v)
            if SENSITIVE_ENV.search(k) and v and "${" not in v:
                literal.append((name, k, e2e, v))
            if k == "DATABASE_URL" and "${" not in v:
                literal.append((name, k, e2e, "literal DATABASE_URL"))
        if e2e:
            db = env.get("DATABASE_URL")
            if db:
                checked_e2e += 1
                assert db.endswith("_e2e"), (name, db)  # e2e services never touch the real DB
        # no committed credentials in command lines either
        assert "password" not in json.dumps(svc.get("command", "")).lower(), name
    assert checked_e2e >= 2
    bad = [(n, k) for n, k, e2e, _ in literal if not e2e]
    assert not bad, f"literal secret outside the e2e profile: {bad}"
    # the e2e literals are the known throwaway values only
    for n, k, e2e, v in literal:
        assert v in E2E_THROWAWAY or k == "E2E_EMAIL", (n, k)
    # db/backend/frontend (non-e2e) read every secret from .env
    for name in ("db", "backend"):
        assert "${" in json.dumps(compose["services"][name]) or compose["services"][name].get("env_file")


def test_compose_does_not_publish_db_and_e2e_services_publish_nothing():
    root = require_repo()
    compose = yaml.safe_load((root / "docker-compose.yml").read_text())
    assert "ports" not in compose["services"]["db"]
    for name, svc in compose["services"].items():
        if "e2e" in (svc.get("profiles") or []):
            assert "ports" not in svc, name


# ----------------------------------------------------------------------------- (b) .env.example
def _parse_env(path):
    out = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _documented(path):
    """Variable names mentioned either as assignments or as commented-out examples."""
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", path.read_text(), flags=re.M))


def test_env_example_has_placeholders_only():
    root = require_repo()
    env = _parse_env(root / ".env.example")
    assert env
    for k, v in env.items():
        if SENSITIVE_ENV.search(k):
            assert v.lower().startswith("change-me") or v == "", (k, v)
        assert not secret_findings(".env.example", f"{k}={v}"), k
    assert env["CONNECTION_ENC_KEY"].lower().startswith("change-me")
    # the placeholder must not be a usable key
    from cryptography.fernet import Fernet

    with pytest.raises(ValueError):
        Fernet(env["CONNECTION_ENC_KEY"].encode())
    # DATABASE_URL carries only the placeholder password
    assert re.search(r":change-me@", env["DATABASE_URL"])


def test_env_example_documents_every_setting_and_compose_variable():
    root = require_repo()
    doc = _documented(root / ".env.example")
    settings = {n.upper() for n in Settings.model_fields}
    assert settings <= doc, f"undocumented settings: {sorted(settings - doc)}"
    compose_vars = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)[^}]*\}", (root / "docker-compose.yml").read_text()))
    assert compose_vars <= doc, f"undocumented compose variables: {sorted(compose_vars - doc)}"
    required = {n.upper() for n, f in Settings.model_fields.items() if f.default is None}
    assert {"APP_SECRET_KEY", "CONNECTION_ENC_KEY"} <= required <= set(_parse_env(root / ".env.example"))


def test_placeholder_secrets_are_refused_at_startup(monkeypatch):
    from app.config import Settings as S

    base = dict(app_env="dev", app_secret_key="x" * 40, connection_enc_key="y" * 43)
    S(**base)
    for field in ("app_secret_key", "connection_enc_key"):
        with pytest.raises(ValueError, match="placeholder"):
            S(**{**base, field: "change-me-something"})
    with pytest.raises(ValueError, match="32"):
        S(**{**base, "app_env": "prod", "app_secret_key": "short"})
    S(**{**base, "app_env": "prod"})
    S(app_env="test")  # tests run without secrets


# ----------------------------------------------------------------------------- (c) API key flow
KEY = "TEST-KEY-a+b/c=d&e f#9Zq8-Xy"
KEY2 = "TEST-KEY-ROTATED-m+n/o=p&q r#7Wt3"


def key_forms(key: str) -> list[str]:
    raw = key.encode()
    forms = {key, quote(key), quote(key, safe=""), quote_plus(key), quote_plus(key, safe=""),
             base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode(),
             base64.b64encode(raw).decode().rstrip("="), raw.hex(), key.lower(), key.upper(),
             key.replace(" ", "+"), key.replace("&", "&amp;"), json.dumps(key)[1:-1]}
    # `Authorization: Basic base64(user:key)` style
    forms.add(base64.b64encode(b"user:" + raw).decode())
    return sorted(f for f in forms if f)


def leaks_of(text_: str, key: str) -> list[str]:
    return [f for f in key_forms(key) if f in text_]


class StubAdapter:
    """Adapter whose failures echo the key, like a careless upstream error message."""

    district_only = False

    def __init__(self, key):
        self.key = key

    def test_connection(self, cfg):
        raise AdapterError(f"upstream said: invalid key {self.key} (url ?serviceKey={self.key})")

    def fetch_parcels(self, cfg, page, size):
        raise AdapterError(f"401 for https://api.example.org/x?serviceKey={quote_plus(self.key)} "
                           f"Authorization: Basic {base64.b64encode(self.key.encode()).decode()}")

    fetch_buildings = fetch_parcels


@pytest.fixture
def key_world(sclient, make_user, full_login, db_session, monkeypatch, world):
    from app.api import admin_connections as ac

    csrf = _login(sclient, make_user, full_login, "SUPER_ADMIN", "key")
    body = {"service_kind": "MOCK", "provider": "mock", "service_name": "키테스트",
            "endpoint": "mock://local", "api_key": KEY, "enabled": True}
    r = sclient.post("/api/admin/connections", headers={H: csrf}, json=body)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    texts = [r.text]
    # normal mock run, then a rotation, then failing runs whose upstream error echoes the key
    for path, method in ((f"/{cid}/test", "post"), (f"/{cid}/sync", "post")):
        resp = getattr(sclient, method)(f"/api/admin/connections{path}", headers={H: csrf})
        texts.append(resp.text)
    r = sclient.put(f"/api/admin/connections/{cid}", headers={H: csrf}, json={"api_key": KEY2})
    assert r.status_code == 200, r.text
    texts.append(r.text)
    monkeypatch.setattr(ac, "_adapter", lambda conn: StubAdapter(KEY2))
    for path in (f"/{cid}/test", f"/{cid}/sync"):
        resp = sclient.post(f"/api/admin/connections{path}", headers={H: csrf})
        assert resp.status_code in (200, 502, 422, 409), resp.text
        texts.append(resp.text)
    return cid, texts


def test_key_is_masked_in_connection_responses(key_world):
    cid, texts = key_world
    for t in texts:
        for k in (KEY, KEY2):
            assert leaks_of(t, k) == [], t[:200]


@pytest.mark.parametrize("role", ALL_ROLES)
def test_key_absent_from_every_endpoint_for_every_role(
    sclient, make_user, full_login, key_world, world, role
):
    cid, _ = key_world
    _login(sclient, make_user, full_login, role, "ks")
    paths = [(l, p, q) for l, p, q in endpoints(world) + SUPER_EP]
    paths += [("conn.logs", f"/api/admin/connections/{cid}/logs", {})]
    bad = []
    for label, path, params in paths:
        r = sclient.get(path, params=params)
        body = W.body_text(r)
        for k in (KEY, KEY2):
            if leaks_of(body, k):
                bad.append((label, leaks_of(body, k)))
    assert not bad, bad
    # the documented mask shows at most the last 4 characters
    masked = [c["key_masked"] for c in sclient.get("/api/admin/connections").json()]
    assert masked == ["****" + KEY2[-4:]], masked


def test_key_absent_from_database_rows_logs_and_audit(db_session, key_world):
    cid, _ = key_world
    stored = db_session.execute(text("select key_encrypted from api_connections")).scalars().all()
    assert stored and all(v.startswith("gAAAA") for v in stored)
    bad = sorted({t for t, row in _all_rows(db_session)
                  if any(leaks_of(row, k) for k in (KEY, KEY2))})
    assert not bad, bad
    # the failed runs really happened (otherwise the scan proves nothing)
    logs = db_session.scalars(select(ApiSyncLog)).all()
    assert any(log.ok is False and log.error for log in logs), "failure path was not exercised"
    audit = db_session.scalars(select(AuditLog).where(AuditLog.action.like("connection.%"))).all()
    assert {a.action for a in audit} >= {"connection.create", "connection.update", "connection.test"}


def test_key_never_logged_by_the_application(
    sclient, make_user, full_login, db_session, monkeypatch, caplog
):
    import logging

    from app.api import admin_connections as ac

    caplog.set_level(logging.DEBUG)
    csrf = _login(sclient, make_user, full_login, "SUPER_ADMIN", "kl")
    r = sclient.post("/api/admin/connections", headers={H: csrf}, json={
        "service_kind": "MOCK", "provider": "mock", "service_name": "m",
        "endpoint": "mock://local", "api_key": KEY, "enabled": True})
    cid = r.json()["id"]
    monkeypatch.setattr(ac, "_adapter", lambda conn: StubAdapter(KEY))
    sclient.post(f"/api/admin/connections/{cid}/test", headers={H: csrf})
    sclient.post(f"/api/admin/connections/{cid}/sync", headers={H: csrf})
    # a 422 from validation must not echo the submitted key either
    r = sclient.post("/api/admin/connections", headers={H: csrf},
                     json={"service_kind": "BOGUS", "service_name": "m", "api_key": KEY})
    assert r.status_code == 422 and leaks_of(r.text, KEY) == []
    log_text = "\n".join(f"{x.getMessage()} {x.exc_text or ''}" for x in caplog.records
                         if not x.name.startswith("sqlalchemy"))
    assert leaks_of(log_text, KEY) == []


def test_failed_test_connection_message_is_scrubbed(sclient, make_user, full_login, db_session,
                                                    monkeypatch):
    from app.api import admin_connections as ac

    csrf = _login(sclient, make_user, full_login, "SUPER_ADMIN", "kt")
    r = sclient.post("/api/admin/connections", headers={H: csrf}, json={
        "service_kind": "MOCK", "provider": "mock", "service_name": "m",
        "endpoint": "mock://local", "api_key": KEY, "enabled": True})
    cid = r.json()["id"]
    monkeypatch.setattr(ac, "_adapter", lambda conn: StubAdapter(KEY))
    r = sclient.post(f"/api/admin/connections/{cid}/test", headers={H: csrf})
    assert r.status_code == 200 and r.json()["ok"] is False
    assert leaks_of(r.text, KEY) == []
    row = db_session.execute(text("select last_test_message from api_connections")).scalar()
    assert row and leaks_of(row, KEY) == []


def test_key_cannot_be_read_back_by_any_api(sclient, make_user, full_login, key_world):
    """There is no endpoint that returns a stored key: the response model has no such field."""
    from app.main import app

    spec = app.openapi()
    fields = {f for s in spec["components"]["schemas"].values() for f in s.get("properties", {})}
    readable = {f for f in fields if re.search(r"api_?key|secret|password|token(?!_)", f, re.I)}
    # request-side only: input models may declare them; response models must not
    responses = set()
    for ops in spec["paths"].values():
        for op in ops.values():
            for resp in op.get("responses", {}).values():
                responses |= W_fields(resp.get("content", {}), spec["components"]["schemas"])
    bad = {f for f in responses if re.search(r"(api_?key|secret|password)", f, re.I)}
    assert not bad, bad
    assert readable  # guard: the request models do carry them (the scan can see such names)


def W_fields(content, defs):
    from tests.security.test_pii_exposure import _schema_fields

    return _schema_fields(content, defs)


# ----------------------------------------------------------------------------- (d) frontend
def test_next_public_variables_are_not_secret_looking():
    root = require_repo()
    names = set()
    for p, content in _text_files(root):
        rel = str(p.relative_to(root))
        if rel.startswith("frontend/") and "node_modules" not in rel:
            names |= set(re.findall(r"NEXT_PUBLIC_[A-Z0-9_]+", content))
    assert names, "expected at least NEXT_PUBLIC_E2E / NEXT_PUBLIC_SITE_TITLE"
    # any new one is reviewed. NEXT_PUBLIC_PAGES_BASE_PATH: the GitHub Pages export's basePath
    # (e.g. "/sinyeongdong", frontend/pages-site, docs/21), a public URL path
    assert names <= {"NEXT_PUBLIC_E2E", "NEXT_PUBLIC_SITE_TITLE", "NEXT_PUBLIC_PAGES_BASE_PATH"}, names
    bad = [n for n in names if SENSITIVE_ENV.search(n) or "DATABASE" in n or "BACKEND" in n]
    assert not bad, bad


def test_frontend_has_no_hardcoded_keys_or_backend_secrets():
    root = require_repo()
    bad = []
    for p, content in _text_files(root):
        rel = str(p.relative_to(root))
        if not rel.startswith("frontend/") or rel.startswith(E2E_PATH_PREFIXES[2:]):
            continue
        if rel.startswith("frontend/tests/"):
            continue
        for m in re.finditer(
            r"""(?i)\b(api[_-]?key|secret|password|token|serviceKey|vworld)\w*["']?\s*[:=]\s*["'][^"'\s]{12,}["']""",
            content):
            if not re.search(r"(?i)fake|test|example|placeholder|dummy", m.group(0)):
                bad.append((rel, m.group(0)[:60]))
        if re.search(r"process\.env\.(?!NODE_ENV|NEXT_PUBLIC_)\w+", content) and rel.startswith(
                ("frontend/app/", "frontend/components/", "frontend/lib/")):
            bad.append((rel, "server env read in client-reachable source"))
    assert not bad, bad
    cfg = (root / "frontend" / "next.config.ts").read_text()
    # BACKEND_URL is read server-side (rewrites) and never inlined via `env:`
    assert "BACKEND_URL" in cfg
    # the only value inlined into the bundle is the non-secret e2e switch
    inlined = re.findall(r"\benv\s*:\s*\{([^}]*)\}", cfg)
    assert len(inlined) == 1 and re.findall(r"[A-Z0-9_]+(?=\s*:)", inlined[0]) == ["NEXT_PUBLIC_E2E"], inlined
