"""API key normalisation.

공공데이터포털 shows every key twice: an "Encoding" form (percent-escaped) and a
"Decoding" form (raw). Admins may paste either. We always send the RAW key through
httpx ``params`` so it is percent-encoded exactly once on the wire.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

_PCT = re.compile(r"%[0-9A-Fa-f]{2}")


def normalize_key(key: str) -> str:
    """Return the raw (decoded) key. A key containing ``%XX`` escapes is the portal's
    "Encoding" form and is unquoted once; '+' is left alone (it is a literal key
    character in the decoded form, never a space)."""
    k = (key or "").strip()
    if _PCT.search(k):
        return unquote(k)
    return k
