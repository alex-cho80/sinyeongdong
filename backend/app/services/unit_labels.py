"""One place that composes 동/호 labels. Real 건축HUB 전유부 values already carry the suffix
('다동', '가동', '2층302호', '302호'); imports and typed values often do not ('가', '302', 'B01').
A suffix is appended only when the trimmed value does not already end with it, so a label never
reads '호호' or '동동'."""
from __future__ import annotations

import re

_FLOOR_PREFIX = re.compile(r"^(지하|b)?\d+층")


def norm_dong(value: str | None) -> str:
    """Comparison key of a 동 value: no spaces, case-folded, without the trailing '동'
    ('가동' == '가' == ' 가 동'). '' when empty."""
    s = "".join((value or "").split()).lower()
    if s.endswith("동"):
        s = s[:-1]
    return str(int(s)) if s.isdigit() else s


def norm_ho(value: str | None) -> str:
    """Comparison key of a 호 value: no spaces, case-folded, without the trailing '호' and without a
    leading floor ('2층302호' == '302호' == '302'); a plain number loses leading zeros ('0302')."""
    s = "".join((value or "").split()).lower()
    if s.endswith("호"):
        s = s[:-1]
    rest = _FLOOR_PREFIX.sub("", s)
    if rest:
        s = rest
    return str(int(s)) if s.isdigit() else s


def with_suffix(value: str | None, suffix: str) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    return v if v.endswith(suffix) else f"{v}{suffix}"


def unit_label(dong: str | None, ho: str | None) -> str:
    """'다동' + '2층302호' -> '다동 2층302호'; '가' + '101' -> '가동 101호'; '' when both are empty."""
    return " ".join(x for x in (with_suffix(dong, "동"), with_suffix(ho, "호")) if x)
