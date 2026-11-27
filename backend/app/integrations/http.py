"""The only sanctioned way for adapters to make outbound HTTP calls."""

from __future__ import annotations

import httpx

from app.integrations import net
from app.integrations.base import (
    AdapterError,
    HttpStatusError,
    TransientAdapterError,
    TransientHttpStatusError,
)

MAX_ERROR_BODY = 2048  # chars of a 4xx/5xx body exposed to adapters (never in messages)
# Successful bodies are read in chunks and refused beyond this size (after content decoding,
# so a small gzip bomb cannot expand past it either): memory stays bounded per call.
MAX_BODY_BYTES = 20 * 1024 * 1024
_ERROR_READ_BYTES = MAX_ERROR_BODY * 4  # utf-8: enough bytes for MAX_ERROR_BODY characters
_DROP_HEADERS = ("content-encoding", "content-length", "transfer-encoding")


def safe_get(
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    timeout_s: float = 10,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Response:
    """GET with the SSRF guard applied, redirects disabled and errors mapped.

    Error messages never include the URL, query string or headers (they may carry keys).
    """
    return safe_request("GET", url, params=params, headers=headers, timeout_s=timeout_s,
                        transport=transport)


def safe_request(
    method: str,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    json_body: object | None = None,
    timeout_s: float = 10,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Response:
    """``safe_get`` for any method (GitHub Pages publishing needs PUT with a JSON body): same SSRF
    guard (one lookup, DNS pinning), no redirects, capped bodies, mapped errors."""
    host, addrs = net.resolve_validated(url)  # one lookup; every address validated
    base = httpx.URL(url)
    merged = dict(headers or {})
    merged["Host"] = host
    last: Exception | None = None
    # trust_env=False: proxy env vars must not reroute the pinned connection.
    with httpx.Client(
        follow_redirects=False, timeout=timeout_s, transport=transport, trust_env=False
    ) as client:
        for ip in addrs:
            try:
                req = client.build_request(
                    method, base.copy_with(host=ip), params=params, headers=merged,
                    json=json_body,
                    extensions={"sni_hostname": host},  # SNI + cert check use the hostname
                )
                raw = client.send(req, stream=True)
                try:
                    resp = _buffered(raw, req)
                finally:
                    raw.close()
                break
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                last = e  # try the next validated address
            except (httpx.TimeoutException, httpx.TransportError) as e:
                raise TransientAdapterError(f"network_error:{type(e).__name__}") from None
        else:
            name = type(last).__name__ if last else "no_address"
            raise TransientAdapterError(f"network_error:{name}")
    status = resp.status_code
    if status == 429 or status >= 500:
        raise TransientHttpStatusError(status, _capped_body(resp), _retry_after(resp))
    if 300 <= status < 400:
        raise AdapterError(f"redirect_refused_http_{status}")  # never followed, body ignored
    if status >= 400:
        raise HttpStatusError(status, _capped_body(resp))
    return resp


def _buffered(raw: httpx.Response, req: httpx.Request) -> httpx.Response:
    """Read a streamed response with a byte cap and return it as a regular (read) Response.

    2xx: refused beyond MAX_BODY_BYTES (AdapterError, never silently truncated);
    errors / redirects: only the first bytes are kept (the body is diagnostics only)."""
    limit = MAX_BODY_BYTES if raw.status_code < 300 else _ERROR_READ_BYTES
    buf = bytearray()
    for chunk in raw.iter_bytes():  # decoded (gzip/deflate) bytes
        buf += chunk
        if len(buf) > limit:
            if raw.status_code < 300:
                raise AdapterError("response_too_large")
            del buf[limit:]
            break
    headers = [(k, v) for k, v in raw.headers.multi_items() if k.lower() not in _DROP_HEADERS]
    return httpx.Response(raw.status_code, headers=headers, content=bytes(buf), request=req)


def _retry_after(resp: httpx.Response) -> float | None:
    """Retry-After in seconds (delta-seconds form only; an HTTP-date is ignored)."""
    v = (resp.headers.get("retry-after") or "").strip()
    try:
        s = float(v)
    except ValueError:
        return None
    return s if s >= 0 else None


def _capped_body(resp: httpx.Response) -> str:
    """At most MAX_ERROR_BODY characters of an error body (already capped while reading)."""
    try:
        return resp.text[:MAX_ERROR_BODY]
    except Exception:  # noqa: BLE001 - undecodable body
        return ""
