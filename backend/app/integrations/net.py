"""SSRF guard for outbound public-data calls."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

from app.integrations.base import UnsafeEndpointError

__all__ = ["UnsafeEndpointError", "check_url_syntax", "validate_outbound_url"]


def _resolve(host: str, port: int) -> list[str]:
    """Resolve to IP strings (module-level so tests can monkeypatch it)."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def _is_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _parse(url: str):
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError as e:
        raise UnsafeEndpointError("malformed_url") from e
    if parts.scheme != "https":
        raise UnsafeEndpointError("https_required")
    if not host:
        raise UnsafeEndpointError("missing_host")
    if parts.username is not None or parts.password is not None:
        raise UnsafeEndpointError("credentials_in_url")
    if port not in (None, 443):
        raise UnsafeEndpointError("port_not_allowed")
    return host.lower().rstrip("."), 443


def check_url_syntax(url: str) -> str:
    """Checks that need no DNS: https, no userinfo, no localhost, no IP literal that is
    non-public, no obfuscated (decimal/hex/octal/short) IPv4 forms. Returns the host."""
    host, _ = _parse(url)
    if host == "localhost" or host.endswith(".localhost"):
        raise UnsafeEndpointError("localhost_not_allowed")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if _is_blocked(literal):
            raise UnsafeEndpointError("non_public_address")
        return host
    try:
        socket.inet_aton(host)  # accepts decimal/hex/octal/short IPv4 spellings
    except OSError:
        return host
    raise UnsafeEndpointError("obfuscated_ip_not_allowed")


def resolve_validated(url: str) -> tuple[str, list[str]]:
    """Resolve ONCE and validate every address. Returns (hostname, validated IPs in
    resolver order); callers must connect only to these addresses (DNS pinning)."""
    host = check_url_syntax(url)
    _, port = _parse(url)
    try:
        ipaddress.ip_address(host)
        return host, [host]  # literal, already checked
    except ValueError:
        pass
    try:
        addrs = _resolve(host, port)
    except OSError as e:
        raise UnsafeEndpointError("unresolvable_host") from e
    if not addrs:
        raise UnsafeEndpointError("unresolvable_host")
    out: list[str] = []
    for a in addrs:
        try:
            ip = ipaddress.ip_address(a.split("%")[0])
        except ValueError as e:
            raise UnsafeEndpointError("unparseable_address") from e
        if _is_blocked(ip):
            raise UnsafeEndpointError("non_public_address")
        out.append(str(ip))
    return host, list(dict.fromkeys(out))


def validate_outbound_url(url: str) -> None:
    resolve_validated(url)
