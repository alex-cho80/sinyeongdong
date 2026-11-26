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
                    "GET", base.copy_with(host=ip), params=params, headers=merged,
                    extensions={"sni_hostname": host},  # SNI + cert check use the hostname
                )
                resp = client.send(req)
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
        raise TransientHttpStatusError(status, _capped_body(resp))
    if 300 <= status < 400:
        raise AdapterError(f"redirect_refused_http_{status}")  # never followed, body ignored
    if status >= 400:
        raise HttpStatusError(status, _capped_body(resp))
    return resp


def _capped_body(resp: httpx.Response) -> str:
    """At most MAX_ERROR_BODY characters of an (already fully received) error body."""
    try:
        return resp.text[:MAX_ERROR_BODY]
    except Exception:  # noqa: BLE001 - undecodable body
        return ""
