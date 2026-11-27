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
    TransientAdapterError,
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
        self._last_status: int | None = None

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
        self._last_status = resp.status_code  # for response_diagnostic only
        try:
            return resp.json()
        except ValueError:
            # Real gateways sometimes answer 200 with an HTML/XML/empty page during an outage
            # (observed on 건축HUB; the same request succeeds a minute later): TRANSIENT, retried.
            raise TransientAdapterError(_not_json_diagnostic(resp, conn)) from None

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


NOT_JSON_HEAD = 80


def _not_json_diagnostic(resp, conn: ConnectionConfig) -> str:
    """Safe description of a non-JSON body: status, content type, length and the first
    NOT_JSON_HEAD characters with the key (raw/encoded forms) and key=value pairs scrubbed."""
    from app.integrations.redact import scrub

    try:
        text = resp.text
    except Exception:  # noqa: BLE001 - undecodable
        text = ""
    ctype = (resp.headers.get("content-type") or "-").split(";")[0].strip()[:40]
    head = scrub(text[:NOT_JSON_HEAD * 4], [conn.api_key, normalize_key(conn.api_key)])
    head = " ".join(head.split())[:NOT_JSON_HEAD]
    return (f"malformed_response:not_json http={resp.status_code} type={ctype} "
            f"len={len(resp.content or b'')} head={head!r}")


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


# ---- provider error shapes ------------------------------------------------------------------
_CODE_KEYS = ("code", "errorCode", "error_code", "errCode", "resultCode")
_TEXT_KEYS = ("text", "message", "msg", "errorMessage", "errMsg", "resultMsg")
_ERRISH = re.compile(r"(?i)err|msg|message|status|code|text|level|result|reason|fault|detail")
DIAG_VALUE_MAX = 120


def _first(node: dict, keys: tuple[str, ...]) -> str | None:
    for k in keys:
        v = node.get(k)
        if isinstance(v, str | int) and not isinstance(v, bool) and s(v):
            return s(v)
    return None


def _error_in(node) -> tuple[bool, str | None, str | None]:
    """(error signal?, code, text) for ONE node. A blank/null ``error`` is no signal (a
    success envelope may carry empty error/message fields)."""
    if not isinstance(node, dict):
        return False, None, None
    env_error = str(node.get("status") or "").strip().upper() == "ERROR"
    e = node.get("error")
    if isinstance(e, str) and e.strip():
        return True, e.strip(), _first(node, _TEXT_KEYS)
    if isinstance(e, dict) and e:
        return True, _first(e, _CODE_KEYS), _first(e, _TEXT_KEYS) or _first(node, _TEXT_KEYS)
    if e not in (None, [], {}) and not isinstance(e, str):
        return True, None, None  # e.g. a list: an error, but not one we can read
    if env_error:
        return True, _first(node, _CODE_KEYS), _first(node, _TEXT_KEYS)
    return False, None, None


def find_provider_error(data, *roots: str) -> tuple[bool, str | None, str | None]:
    """Error signal from a provider JSON body: the V-World ``response.status == "ERROR"``
    envelope, each named root object, then the top level. Codes/texts may be flat strings
    or nested dicts (``code``/``level``/``text``/``message``/``msg``)."""
    if not isinstance(data, dict):
        return False, None, None
    nodes = [data.get("response")] + [data.get(r) for r in roots] + [data]
    for n in nodes:
        found = _error_in(n)
        if found[0]:
            return found
    return False, None, None


def _diag_value(v, secrets: list[str]) -> str:
    from app.integrations.redact import scrub

    if v is None:
        return "null"
    if isinstance(v, bool | int | float):
        return repr(v)
    if isinstance(v, str):
        return repr(scrub(v, secrets)[:DIAG_VALUE_MAX])
    if isinstance(v, dict):
        return "{" + ",".join(sorted(scrub(str(k), secrets)[:40] for k in v)[:12]) + "}"
    return type(v).__name__


def response_diagnostic(data, status: int | None, conn: ConnectionConfig) -> str:
    """SAFE description of an unrecognised response: HTTP status, top-level key names, the
    key names of nested objects and the short scrubbed values of error-ish fields. Never
    the raw body, never the key."""
    from app.integrations.redact import scrub

    secrets = [conn.api_key, normalize_key(conn.api_key)]
    name = lambda k: scrub(str(k), secrets)[:40]  # noqa: E731
    parts = [f"http={status if status is not None else '?'}"]
    if not isinstance(data, dict):
        parts.append(f"type={type(data).__name__}")
        return " ".join(parts)
    parts.append("keys=[" + ",".join(sorted(name(k) for k in data)[:12]) + "]")
    values: list[str] = []

    def errish(node: dict, depth: int) -> None:
        for k, v in node.items():
            if isinstance(v, dict) and depth < 2:
                parts.append(f"{name(k)}=[" + ",".join(sorted(name(x) for x in v)[:12]) + "]")
                errish(v, depth + 1)
            elif _ERRISH.search(str(k)) or isinstance(v, list):
                values.append(f"{name(k)}={_diag_value(v, secrets)}")

    errish(data, 0)
    return " ".join(parts + values[:10])[:300]


def raise_unrecognised(data, status: int | None, conn: ConnectionConfig, label: str) -> None:
    raise AdapterError(f"{label}: {response_diagnostic(data, status, conn)}")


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
