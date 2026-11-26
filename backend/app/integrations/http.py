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
    net.validate_outbound_url(url)
    try:
        with httpx.Client(
            follow_redirects=False, timeout=timeout_s, transport=transport
        ) as client:
            resp = client.get(url, params=params, headers=headers)
    except (httpx.TimeoutException, httpx.TransportError) as e:
        raise TransientAdapterError(f"network_error:{type(e).__name__}") from None
    status = resp.status_code
    if status == 429 or status >= 500:
        raise TransientAdapterError(f"http_{status}")
    if 300 <= status < 400:
        raise AdapterError(f"redirect_refused_http_{status}")
    if status >= 400:
        raise AdapterError(f"http_{status}")
    return resp
