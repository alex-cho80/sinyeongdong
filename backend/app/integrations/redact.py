"""Scrubbing of secrets from text that may be persisted or returned."""

from __future__ import annotations

import base64
import re
from collections.abc import Iterable
from urllib.parse import quote, quote_plus, unquote

_URL_QUERY = re.compile(r"(https?://[^\s?#]+)\?\S*")
_KV = re.compile(
    r"(?i)\b(service_?key|confm_?key|api_?key|apikey|key|token|secret|authorization)\b"
    r"\s*[=:]\s*\S+"
)
_B64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _variants(secret: str) -> set[str]:
    """Raw, decoded, percent-encoded (upper/lower hex, +/%20 spaces) and form-decoded forms."""
    out: set[str] = set()
    for base in {secret, unquote(secret)}:
        if not base:
            continue
        enc = {quote(base), quote(base, safe=""), quote_plus(base), quote_plus(base, safe="")}
        enc |= {re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), e) for e in enc}
        out |= {base, base.replace("+", " ")} | enc
    return {v for v in out if v}


def _b64_hides(token: str, secrets: set[str]) -> bool:
    """True if ``token`` base64-decodes (std or urlsafe, padding optional) to text that
    contains a secret (covers ``Basic base64(user:key)`` too)."""
    core = token.rstrip("=")
    for alt in (core, core.replace("-", "+").replace("_", "/")):
        try:
            raw = base64.b64decode(alt + "=" * (-len(alt) % 4), validate=True)
        except (ValueError, base64.binascii.Error):
            continue
        txt = raw.decode("utf-8", "ignore")
        if any(sec in txt for sec in secrets):
            return True
    return False


def scrub(text: str, secrets: Iterable[str | None] = ()) -> str:
    """Remove each secret (raw, URL-encoded and base64 forms), URL query strings and
    key=value pairs."""
    raw = {s for s in secrets if s}
    plain = set()
    for s in raw:
        plain |= {s, unquote(s)}
    for v in sorted({v for s in raw for v in _variants(s)}, key=len, reverse=True):
        text = text.replace(v, "[redacted]")
    if plain:
        text = _B64_TOKEN.sub(
            lambda m: "[redacted]" if _b64_hides(m.group(0), plain) else m.group(0), text
        )
    text = _URL_QUERY.sub(r"\1?[redacted]", text)
    return _KV.sub(lambda m: f"{m.group(1)}=[redacted]", text)


def describe_error(exc: BaseException, secrets: Iterable[str | None] = ()) -> str:
    """``TypeName: short scrubbed message`` (max 400 chars)."""
    return f"{type(exc).__name__}: {scrub(str(exc), secrets)[:300]}"[:400]
