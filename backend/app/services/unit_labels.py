"""One place that composes 동/호 labels. Real 건축HUB 전유부 values already carry the suffix
('다동', '가동', '2층302호', '302호'); imports and typed values often do not ('가', '302', 'B01').
A suffix is appended only when the trimmed value does not already end with it, so a label never
reads '호호' or '동동'."""
from __future__ import annotations


def with_suffix(value: str | None, suffix: str) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    return v if v.endswith(suffix) else f"{v}{suffix}"


def unit_label(dong: str | None, ho: str | None) -> str:
    """'다동' + '2층302호' -> '다동 2층302호'; '가' + '101' -> '가동 101호'; '' when both are empty."""
    return " ".join(x for x in (with_suffix(dong, "동"), with_suffix(ho, "호")) if x)
