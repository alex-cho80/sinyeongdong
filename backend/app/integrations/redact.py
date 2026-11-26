"""Scrubbing of secrets from text that may be persisted or returned."""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import quote, quote_plus

_URL_QUERY = re.compile(r"(https?://[^\s?#]+)\?\S*")
_KV = re.compile(
    r"(?i)\b(service_?key|api_?key|apikey|key|token|secret|authorization)\b\s*[=:]\s*\S+"
)


def scrub(text: str, secrets: Iterable[str | None] = ()) -> str:
    """Remove each secret (raw and URL-encoded), URL query strings and key=value pairs."""
    for s in secrets:
        if not s:
            continue
        for variant in {s, quote(s), quote(s, safe=""), quote_plus(s)}:
            text = text.replace(variant, "[redacted]")
    text = _URL_QUERY.sub(r"\1?[redacted]", text)
    return _KV.sub(lambda m: f"{m.group(1)}=[redacted]", text)


def describe_error(exc: BaseException, secrets: Iterable[str | None] = ()) -> str:
    """``TypeName: short scrubbed message`` (max 400 chars)."""
    return f"{type(exc).__name__}: {scrub(str(exc), secrets)[:300]}"[:400]
