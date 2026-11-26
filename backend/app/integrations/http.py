"""The only sanctioned way for adapters to make outbound HTTP calls."""

from __future__ import annotations

import httpx

from app.integrations import net
from app.integrations.base import AdapterError, TransientAdapterError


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
        raise TransientAdapterError(f"http_{status}")
    if 300 <= status < 400:
        raise AdapterError(f"redirect_refused_http_{status}")
    if status >= 400:
        raise AdapterError(f"http_{status}")
    return resp
