"""Shared helpers for the public-data adapters (pacing, lenient value parsing)."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from decimal import Decimal, InvalidOperation

import httpx

from app.integrations import http as http_mod
from app.integrations.base import (
    AdapterError,
    ConnectionConfig,
    FatalAdapterError,
    HttpStatusError,
)
from app.integrations.keys import normalize_key

# Used when the provider documents no per-second limit (see docs/04).
DEFAULT_MIN_INTERVAL_S = 0.5


class MinIntervalLimiter:
    """Enforces a minimum interval between consecutive calls of one adapter instance."""

    def __init__(
        self,
        min_interval_s: float,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.min_interval_s = max(0.0, float(min_interval_s))
        self._sleep = sleep
        self._now = now
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None and self.min_interval_s > 0:
            remaining = self.min_interval_s - (self._now() - self._last)
            if remaining > 0:
                self._sleep(remaining)
        self._last = self._now()


class BaseHttpAdapter:
    """Common plumbing: pacing, timeout, key normalisation, JSON decoding.

    Every request goes through ``app.integrations.http.safe_get`` (looked up at call
    time so tests can spy on it). Adapters are district-only: the generic paginated
    ``fetch_parcels``/``fetch_buildings`` of the runner make no sense for per-PNU APIs.
    """

    provider = ""
    district_only = True

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        min_interval_s: float = DEFAULT_MIN_INTERVAL_S,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._transport = transport
        self._limiter = MinIntervalLimiter(min_interval_s, sleep, now)

    @property
    def min_interval_s(self) -> float:
        return self._limiter.min_interval_s

    def _get_json(self, conn: ConnectionConfig, url: str, params: dict) -> object:
        self._limiter.wait()
        try:
            resp = http_mod.safe_get(
                url, params=params, timeout_s=float(conn.params.get("timeout_s", 10)),
                transport=self._transport,
            )
        except HttpStatusError as e:
            raise map_http_error(e, conn) from None
        try:
            return resp.json()
        except ValueError:
            raise AdapterError("malformed_response:not_json") from None

    @staticmethod
    def _key(conn: ConnectionConfig) -> str:
        key = normalize_key(conn.api_key)
        if not key:
            raise AdapterError("api_key_missing")
        return key

    def fetch_parcels(self, conn, page, page_size):  # noqa: ARG002
        raise AdapterError("use_district_sync")

    def fetch_buildings(self, conn, page, page_size):  # noqa: ARG002
        raise AdapterError("use_district_sync")


_GW_CODE = re.compile(r'returnReasonCode"?\s*[:>]\s*"?(\d+)')
_GW_MSG = re.compile(r'errMsg"?\s*[:>]\s*"?([A-Z_]+)')
_VW_ERR = re.compile(r'(?:"error"\s*:\s*"|<error>)([A-Z_]+)')
_DAILY_QUOTA = ("LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR", "OVER_REQUEST_LIMIT")


def _body_reason(body: str) -> str:
    """Short provider reason from an error body (gateway code/errMsg or V-World error)."""
    parts = []
    for rx in (_GW_CODE, _GW_MSG, _VW_ERR):
        m = rx.search(body or "")
        if m:
            parts.append(m.group(1))
    return " ".join(parts)


def _is_daily_quota(body: str) -> bool:
    b = body or ""
    m = _GW_CODE.search(b)
    return any(q in b for q in _DAILY_QUOTA) or bool(m and m.group(1) == "22")


def map_http_error(e: HttpStatusError, conn: ConnectionConfig) -> AdapterError:
    """401/403 -> Fatal (bad key / access denied); 429 with a daily-quota code -> Fatal;
    anything else keeps its class (429/5xx transient, other 4xx non-retriable)."""
    if e.status == 401:
        return provider_error(FatalAdapterError, "auth_failed", str(e), _body_reason(e.body), conn)
    if e.status == 403:
        return provider_error(FatalAdapterError, "forbidden", str(e), _body_reason(e.body), conn)
    if e.status == 429 and _is_daily_quota(e.body):
        return provider_error(
            FatalAdapterError, "quota_exceeded", str(e), _body_reason(e.body), conn
        )
    return e


def provider_error(
    cls: type[AdapterError], label: str, code: str, message, conn: ConnectionConfig
) -> AdapterError:
    """Build an adapter error carrying the provider's code and a SCRUBBED message."""
    from app.integrations.redact import scrub

    msg = scrub(str(message or ""), [conn.api_key, normalize_key(conn.api_key)])[:200]
    return cls(f"{label}:{code}: {msg}".rstrip(": "))


def s(v) -> str | None:
    """Trimmed string or None for missing/blank values."""
    if v is None:
        return None
    t = str(v).strip()
    return t or None


def i(v) -> int | None:
    t = s(v)
    if t is None:
        return None
    try:
        return int(Decimal(t))
    except (InvalidOperation, ValueError):
        return None


def d(v) -> Decimal | None:
    t = s(v)
    if t is None:
        return None
    try:
        return Decimal(t)
    except (InvalidOperation, ValueError):
        return None


def as_list(v) -> list:
    """data.go.kr returns one item as an object and several as a list."""
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return v
    return [v]


def valid_pnu(pnu: str) -> str:
    if not (isinstance(pnu, str) and len(pnu) == 19 and pnu.isdigit()):
        raise ValueError("pnu must be 19 digits")
    return pnu
