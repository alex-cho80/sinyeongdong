"""Negative "nothing leaked" checks that cannot be fooled by random IDs.

Serialized bodies carry UUIDs, hashes and timestamps; a bare digit substring ("010", "7777")
appears inside them by chance (a real flake: "010" inside a UUID in ~10% of runs). Check what is
meant instead: the exact synthetic value as a whole token (not part of a longer letter/digit run),
a phone number shape with boundaries, and JSON KEYS (not text) for field names.
"""
from __future__ import annotations

import json
import re

_B = r"(?<![0-9A-Za-z])"
_E = r"(?![0-9A-Za-z])"
# 010-1234-5678 / 02-123-4567 shapes; a hyphenated UUID never yields one (no 2-3 char group,
# and a 4-char group is always followed or preceded by more hex)
PHONE = re.compile(rf"(?<![0-9A-Za-z-])0\d{{1,2}}-\d{{3,4}}-\d{{4}}(?![0-9A-Za-z-])")


def has_token(text: str, value: str) -> bool:
    """``value`` occurs as a whole token, never merely inside a longer id/hash."""
    return re.search(_B + re.escape(value) + _E, text) is not None


def has_phone(text: str) -> bool:
    return PHONE.search(text) is not None


def json_keys(obj) -> set[str]:
    """Every key at any depth of a parsed JSON value."""
    out: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            out |= json_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= json_keys(v)
    return out


def text_of(obj) -> str:
    return obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
