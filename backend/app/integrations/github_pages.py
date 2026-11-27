"""GitHub contents API client for publishing the public snapshot (docs/21).

Only ``https://api.github.com`` is ever contacted, through ``http.safe_request`` (SSRF guard,
DNS pinning, no redirects, capped bodies). The token is sent only in the Authorization header;
it is never part of a URL, an exception message, a log line or a return value: every error is
reduced to a short code (``GithubPublishError.code``) and scrubbed.

A small in-process circuit breaker stops calling GitHub after ``BREAKER_THRESHOLD`` consecutive
failed publishes for ``BREAKER_COOLDOWN_S`` seconds (a revoked token or an outage must not be
hammered by repeated button presses).
"""
from __future__ import annotations

import base64
import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import httpx

from app.integrations import http as http_mod
from app.integrations.base import (
    AdapterError,
    HttpStatusError,
    TransientAdapterError,
    UnsafeEndpointError,
)

API_BASE = "https://api.github.com"
API_HOST = "api.github.com"
TIMEOUT_S = 15
BREAKER_THRESHOLD = 3
BREAKER_COOLDOWN_S = 600
# a generic committer: never the admin's name or e-mail (the repository is public)
COMMITTER = {"name": "consent-publisher", "email": "consent-publisher@users.noreply.github.com"}

_REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")
_PATH = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.json")


class GithubPublishError(Exception):
    """``code`` is a fixed, secret-free string (shown to the admin and audited)."""

    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Target:
    repo: str
    branch: str
    path: str

    def validate(self) -> None:
        if not _REPO.fullmatch(self.repo) or ".." in self.repo:
            raise GithubPublishError("invalid_repo")
        if not _BRANCH.fullmatch(self.branch) or ".." in self.branch:
            raise GithubPublishError("invalid_branch")
        if not _PATH.fullmatch(self.path):
            raise GithubPublishError("invalid_path")


@dataclass(frozen=True)
class PublishResult:
    unchanged: bool
    commit_sha: str | None


class _Breaker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.failures = 0
        self.open_until = 0.0

    def check(self) -> None:
        with self._lock:
            if self.open_until > time.monotonic():
                raise GithubPublishError("circuit_open")

    def success(self) -> None:
        with self._lock:
            self.failures = 0
            self.open_until = 0.0

    def failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= BREAKER_THRESHOLD:
                self.open_until = time.monotonic() + BREAKER_COOLDOWN_S

    def state(self) -> dict:
        with self._lock:
            left = max(0, int(self.open_until - time.monotonic()))
            return {"open": left > 0, "retry_after_s": left, "failures": self.failures}

    def reset(self) -> None:
        self.success()


breaker = _Breaker()


def _url(target: Target) -> str:
    path = "/".join(quote(p, safe="") for p in target.path.split("/"))
    url = f"{API_BASE}/repos/{target.repo}/contents/{path}"
    # belt and braces: the only host ever contacted
    if urlsplit(url).hostname != API_HOST:
        raise GithubPublishError("host_not_allowed")
    return url


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "consent-pages-publisher",
    }


def _map(exc: Exception) -> GithubPublishError:
    """Secret-free code for any failure (never the message of the underlying error)."""
    if isinstance(exc, GithubPublishError):
        return exc
    if isinstance(exc, UnsafeEndpointError):
        return GithubPublishError("unsafe_endpoint")
    if isinstance(exc, HttpStatusError):
        s = exc.status
        code = {401: "github_unauthorized", 403: "github_forbidden", 404: "github_not_found",
                409: "github_conflict", 422: "github_rejected", 429: "github_rate_limited"}.get(
            s, "github_unavailable" if s >= 500 else f"github_http_{s}")
        return GithubPublishError(code, s)
    if isinstance(exc, TransientAdapterError):
        return GithubPublishError("network_error")
    if isinstance(exc, AdapterError):
        return GithubPublishError("github_bad_response")
    return GithubPublishError("publish_failed")


def _current(target: Target, token: str, transport) -> tuple[str | None, bytes | None]:
    """(blob sha, decoded content) of the file on the branch; (None, None) when absent."""
    try:
        resp = http_mod.safe_request("GET", _url(target), params={"ref": target.branch},
                                     headers=_headers(token), timeout_s=TIMEOUT_S,
                                     transport=transport)
    except HttpStatusError as e:
        if e.status == 404:
            return None, None
        raise
    try:
        body = resp.json()
        sha = body["sha"]
        raw = base64.b64decode(body.get("content") or "") if body.get("encoding") == "base64" else None
    except (ValueError, KeyError, TypeError):
        raise AdapterError("bad_response") from None
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise AdapterError("bad_response")
    return sha, raw


def publish_file(target: Target, token: str, content: bytes, message: str,
                 transport: httpx.BaseTransport | None = None) -> PublishResult:
    """Create or update ``target.path`` on ``target.branch`` with ``content``. Identical content
    is not committed again (``unchanged``). One retry on a 409 (someone else committed between
    the read and the write). Raises ``GithubPublishError`` with a secret-free code."""
    target.validate()
    if not token:
        raise GithubPublishError("token_not_configured")
    breaker.check()
    try:
        for attempt in (1, 2):
            sha, existing = _current(target, token, transport)
            if existing is not None and existing == content:
                breaker.success()
                return PublishResult(unchanged=True, commit_sha=None)
            body = {
                "message": message,
                "content": base64.b64encode(content).decode(),
                "branch": target.branch,
                "committer": COMMITTER,
                "author": COMMITTER,
            }
            if sha:
                body["sha"] = sha
            try:
                resp = http_mod.safe_request("PUT", _url(target), headers=_headers(token),
                                             json_body=body, timeout_s=TIMEOUT_S,
                                             transport=transport)
            except HttpStatusError as e:
                if e.status == 409 and attempt == 1:
                    continue
                raise
            try:
                commit = resp.json()["commit"]["sha"]
            except (ValueError, KeyError, TypeError):
                raise AdapterError("bad_response") from None
            breaker.success()
            return PublishResult(unchanged=False,
                                 commit_sha=commit if isinstance(commit, str) else None)
        raise GithubPublishError("github_conflict", 409)  # pragma: no cover - loop always returns
    except Exception as e:  # noqa: BLE001 - every failure becomes a fixed code
        err = _map(e)
        if err.code != "circuit_open":
            breaker.failure()
        raise err from None
