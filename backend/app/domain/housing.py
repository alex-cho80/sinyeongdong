"""Housing type suggestion from the building register's use text.

The type is decided ONLY from exact legal terms in the register's use text. The
building name ("빌라" etc.) and numeric limits never decide the type; they only
produce advisory warnings. An admin confirms the final type (see admin_housing).
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from app.models.assets import Building, HousingType

__all__ = [
    "HOUSING_RULES",
    "HousingSuggestion",
    "HousingType",
    "apply_suggestion",
    "classify_from_register",
    "has_villa_hint",
    "suggest_for_building",
]

# 건축법 시행령 별표 1 (현행, 2026-11-10 개정) — verified 2026-11-26
# "주택으로 쓰는 층수" excludes basement floors. "빌라" appears nowhere in the law.
# The register's 연면적 only approximates the law's "1개 동 바닥면적 합계", so the
# area figures below feed WARNINGS only and never decide the type.
HOUSING_RULES: dict[str, dict] = {
    "MULTI_HOUSEHOLD": {  # 단독주택 > 다가구주택
        "term": "다가구주택",
        "max_floors": 4,
        "area_lt_m2": Decimal("1000"),
        "max_households": 19,
    },
    "APARTMENT": {"term": "아파트", "min_floors": 5},  # 공동주택
    "ROW_HOUSE": {  # 공동주택 > 연립주택
        "term": "연립주택",
        "area_ge_m2": Decimal("1000"),
        "max_floors": 4,
    },
    "MULTI_UNIT": {  # 공동주택 > 다세대주택
        "term": "다세대주택",
        "area_lt_m2": Decimal("1000"),
        "max_floors": 4,
    },
    "DETACHED": {"term": "단독주택"},
}

# Order = precedence when several specific terms appear in one field.
_SPECIFIC = (
    HousingType.MULTI_HOUSEHOLD,
    HousingType.MULTI_UNIT,
    HousingType.ROW_HOUSE,
    HousingType.APARTMENT,
)
_TERM = {HousingType(k): v["term"] for k, v in HOUSING_RULES.items()}

NON_RESIDENTIAL_USES = (
    "근린생활시설", "업무시설", "판매시설", "공장", "창고시설", "숙박시설",
    "교육연구시설", "의료시설", "종교시설", "문화및집회시설", "운동시설", "위락시설",
    "자동차관련시설", "노유자시설", "수련시설", "운수시설", "방송통신시설",
    "발전시설", "묘지관련시설", "관광휴게시설", "동물및식물관련시설",
    "교정및군사시설", "장례시설", "위험물저장및처리시설", "자원순환관련시설",
    "야영장시설",
)


@dataclass(frozen=True)
class HousingSuggestion:
    type: HousingType
    basis: str
    warnings: tuple[str, ...] = ()


def _pattern(term: str) -> re.Pattern:
    # whole-term (no adjoining Hangul), tolerant of spaces between letters
    body = r"\s*".join(re.escape(ch) for ch in term)
    return re.compile(rf"(?<![가-힣]){body}(?![가-힣])", re.IGNORECASE)


_PATTERNS = {t: _pattern(term) for t, term in _TERM.items()}
_NAME_TERMS = {
    "다가구": HousingType.MULTI_HOUSEHOLD,
    "다세대": HousingType.MULTI_UNIT,
    "연립": HousingType.ROW_HOUSE,
    "아파트": HousingType.APARTMENT,
}


def _pick(text: str | None) -> tuple[HousingType | None, bool]:
    """(chosen type, multiple distinct specific types present) for one field."""
    if not text:
        return None, False
    found = [t for t in _SPECIFIC if _PATTERNS[t].search(text)]
    if found:
        return found[0], len(found) > 1
    if _PATTERNS[HousingType.DETACHED].search(text):
        return HousingType.DETACHED, False
    return None, False


def has_villa_hint(name: str | None) -> bool:
    if not name:
        return False
    return "빌라" in name or "villa" in name.lower()


def _name_conflict(name: str | None, t: HousingType) -> bool:
    if not name:
        return False
    named = {t2 for term, t2 in _NAME_TERMS.items() if term in name}
    return bool(named) and t not in named


def _limit_warnings(
    t: HousingType, floors: int | None, area: Decimal | None, households: int | None
) -> list[str]:
    w: list[str] = []
    mh, ap = HOUSING_RULES["MULTI_HOUSEHOLD"], HOUSING_RULES["APARTMENT"]
    row, mu = HOUSING_RULES["ROW_HOUSE"], HOUSING_RULES["MULTI_UNIT"]
    if t == HousingType.MULTI_HOUSEHOLD:
        if (
            (floors is not None and floors > mh["max_floors"])
            or (households is not None and households > mh["max_households"])
            or (area is not None and area >= mh["area_lt_m2"])
        ):
            w.append("MULTI_HOUSEHOLD_EXCEEDS_LIMITS")
    elif t == HousingType.ROW_HOUSE:
        if area is not None and area < row["area_ge_m2"]:
            w.append("ROW_VS_MULTI_UNIT_AREA_MISMATCH")
    elif t == HousingType.MULTI_UNIT:
        if area is not None and area >= mu["area_lt_m2"]:
            w.append("ROW_VS_MULTI_UNIT_AREA_MISMATCH")
    if t == HousingType.APARTMENT and floors is not None and floors < ap["min_floors"]:
        w.append("APARTMENT_FLOORS_BELOW_5")
    if (
        t in (HousingType.ROW_HOUSE, HousingType.MULTI_UNIT)
        and floors is not None
        and floors > row["max_floors"]
    ):
        w.append("ROW_OR_MULTI_UNIT_FLOORS_ABOVE_4")
    return w


def classify_from_register(
    main_use_name: str | None,
    etc_use_text: str | None,
    floors: int | None,
    total_floor_area_m2: Decimal | None,
    household_count: int | None,
    *,
    name: str | None = None,
) -> HousingSuggestion:
    main = (main_use_name or "").strip()
    etc = (etc_use_text or "").strip()
    warnings: list[str] = []
    etc_t, etc_multi = _pick(etc)
    main_t, main_multi = _pick(main)
    if etc_multi or main_multi:
        warnings.append("USE_TEXT_CONFLICT")

    t: HousingType
    if etc_t and etc_t != HousingType.DETACHED:
        t, basis = etc_t, f"기타용도: {_TERM[etc_t]}"
        if main_t and main_t not in (HousingType.DETACHED, etc_t):
            warnings.append("USE_TEXT_CONFLICT")
    elif main_t and main_t != HousingType.DETACHED:
        t, basis = main_t, f"주용도: {_TERM[main_t]}"
    elif etc_t:
        t, basis = etc_t, f"기타용도: {_TERM[etc_t]}"
    elif main_t:
        t, basis = main_t, f"주용도: {_TERM[main_t]}"
    elif main and any(u in re.sub(r"\s+", "", main) for u in NON_RESIDENTIAL_USES):
        t, basis = HousingType.NON_RESIDENTIAL, f"주용도: {main}"
    elif main or etc:
        t = HousingType.OTHER
        basis = f"주용도: {main}" if main else f"기타용도: {etc}"
    else:
        t, basis = HousingType.UNCLASSIFIED, "용도 정보 없음"
        warnings.append("NO_USE_TEXT")

    warnings += _limit_warnings(t, floors, total_floor_area_m2, household_count)
    if _name_conflict(name, t):
        warnings.append("NAME_CONFLICT")
    return HousingSuggestion(t, basis[:300], tuple(dict.fromkeys(warnings)))


def suggest_for_building(b: Building) -> tuple[HousingSuggestion, bool]:
    s = classify_from_register(
        b.main_use_name, b.etc_use_text, b.floors, b.total_floor_area_m2,
        b.household_count, name=b.name,
    )
    return s, has_villa_hint(b.name)


def apply_suggestion(b: Building, suggestion: HousingSuggestion, villa_hint: bool) -> None:
    """Write suggestion fields only; the confirmed housing_type is never touched."""
    b.housing_type_suggested = suggestion.type.value
    b.housing_type_basis = suggestion.basis
    b.housing_type_warnings = list(suggestion.warnings)
    b.name_hint_villa = bool(villa_hint)
