from decimal import Decimal

import pytest

from app.domain.housing import (
    HOUSING_RULES,
    HousingSuggestion,
    HousingType,
    apply_suggestion,
    classify_from_register,
    has_villa_hint,
)
from app.models import Building, Source


def c(main=None, etc=None, floors=None, area=None, hh=None, name=None):
    return classify_from_register(
        main, etc, floors, None if area is None else Decimal(str(area)), hh, name=name
    )


def test_villa_in_name_never_decides_type():
    s = c(name="행복빌라")
    assert s.type == HousingType.UNCLASSIFIED
    assert has_villa_hint("행복빌라") is True
    assert "NO_USE_TEXT" in s.warnings


@pytest.mark.parametrize("n", ["Happy VILLA", "happy villa", "빌라"])
def test_villa_hint_variants(n):
    assert has_villa_hint(n)


@pytest.mark.parametrize("n", [None, "", "행복하우스"])
def test_villa_hint_negative(n):
    assert not has_villa_hint(n)


def test_etc_use_text_decides_multi_household():
    s = c(main="단독주택", etc="다가구주택")
    assert s.type == HousingType.MULTI_HOUSEHOLD
    assert "다가구주택" in s.basis and "기타용도" in s.basis


def test_multi_unit_row_house_apartment_from_register_text():
    assert c(main="공동주택", etc="다세대주택").type == HousingType.MULTI_UNIT
    assert c(main="공동주택", etc="연립주택").type == HousingType.ROW_HOUSE
    assert c(main="공동주택", etc="아파트").type == HousingType.APARTMENT
    assert c(main="아파트").type == HousingType.APARTMENT
    assert c(etc="다 세 대 주택").type == HousingType.MULTI_UNIT  # space-insensitive


def test_detached_when_main_use_detached_and_no_etc_text():
    s = c(main="단독주택")
    assert s.type == HousingType.DETACHED and "주용도" in s.basis


def test_detached_not_chosen_when_specific_term_present():
    assert c(main="단독주택(다가구주택)").type == HousingType.MULTI_HOUSEHOLD
    assert c(main="다가구주택", etc="단독주택").type == HousingType.MULTI_HOUSEHOLD


def test_exact_term_whole_match_only():
    assert c(main="아파트형공장").type != HousingType.APARTMENT
    assert c(main="공동주택").type == HousingType.OTHER  # no exact term


def test_name_conflicts_with_register_adds_warning_but_register_wins():
    s = c(etc="다가구주택", name="다세대타운")
    assert s.type == HousingType.MULTI_HOUSEHOLD and "NAME_CONFLICT" in s.warnings


def test_name_same_term_no_conflict_and_villa_no_conflict():
    assert "NAME_CONFLICT" not in c(etc="다가구주택", name="OO다가구").warnings
    assert "NAME_CONFLICT" not in c(etc="다가구주택", name="행복빌라").warnings


def test_use_text_conflict_etc_wins():
    s = c(main="아파트", etc="연립주택")
    assert s.type == HousingType.ROW_HOUSE and "USE_TEXT_CONFLICT" in s.warnings
    assert "USE_TEXT_CONFLICT" not in c(main="단독주택", etc="다가구주택").warnings


@pytest.mark.parametrize("main", ["근린생활시설", "업무시설", "판매시설", "공장", "창고시설"])
def test_non_residential_main_use(main):
    assert c(main=main).type == HousingType.NON_RESIDENTIAL


def test_other_and_unclassified():
    assert c(main="기타시설물").type == HousingType.OTHER
    s = c()
    assert s.type == HousingType.UNCLASSIFIED and s.warnings == ("NO_USE_TEXT",)
    assert c(main="  ", etc="").type == HousingType.UNCLASSIFIED


def test_limit_mismatch_warns_without_changing_type():
    s = c(etc="다가구주택", floors=5, area=500, hh=10)
    assert s.type == HousingType.MULTI_HOUSEHOLD
    assert "MULTI_HOUSEHOLD_EXCEEDS_LIMITS" in s.warnings


@pytest.mark.parametrize(
    "floors,hh,area,warn",
    [(4, 19, "999.99", False), (5, 19, "999.99", True), (4, 20, "999.99", True),
     (4, 19, "1000", True), (None, None, None, False)],
)
def test_multi_household_thresholds(floors, hh, area, warn):
    s = c(etc="다가구주택", floors=floors, hh=hh, area=area)
    assert ("MULTI_HOUSEHOLD_EXCEEDS_LIMITS" in s.warnings) is warn


@pytest.mark.parametrize(
    "etc,area,warn",
    [("연립주택", "999.99", True), ("연립주택", "1000", False),
     ("다세대주택", "999.99", False), ("다세대주택", "1000", True),
     ("연립주택", None, False), ("다세대주택", None, False)],
)
def test_row_vs_multi_unit_area(etc, area, warn):
    s = c(etc=etc, area=area)
    assert ("ROW_VS_MULTI_UNIT_AREA_MISMATCH" in s.warnings) is warn


@pytest.mark.parametrize("floors,warn", [(4, True), (5, False), (None, False)])
def test_apartment_floors(floors, warn):
    assert ("APARTMENT_FLOORS_BELOW_5" in c(etc="아파트", floors=floors).warnings) is warn


@pytest.mark.parametrize("etc", ["연립주택", "다세대주택"])
@pytest.mark.parametrize("floors,warn", [(4, False), (5, True), (None, False)])
def test_row_or_multi_unit_floors(etc, floors, warn):
    assert ("ROW_OR_MULTI_UNIT_FLOORS_ABOVE_4" in c(etc=etc, floors=floors).warnings) is warn


def test_rules_table_values():
    r = HOUSING_RULES
    assert r["MULTI_HOUSEHOLD"]["max_floors"] == 4
    assert r["MULTI_HOUSEHOLD"]["max_households"] == 19
    assert r["MULTI_HOUSEHOLD"]["area_lt_m2"] == Decimal("1000")
    assert r["APARTMENT"]["min_floors"] == 5
    assert r["ROW_HOUSE"]["area_ge_m2"] == Decimal("1000")
    assert r["MULTI_UNIT"]["area_lt_m2"] == Decimal("1000")


def test_apply_suggestion_leaves_confirmed_type(db_session):
    b = Building(register_id="AS-1", source=Source.IMPORT,
                 housing_type=HousingType.APARTMENT)
    db_session.add(b)
    db_session.flush()
    s = HousingSuggestion(HousingType.MULTI_UNIT, "기타용도: 다세대주택", ("X",))
    apply_suggestion(b, s, True)
    assert b.housing_type == HousingType.APARTMENT
    assert b.housing_type_suggested == "MULTI_UNIT"
    assert b.housing_type_basis == "기타용도: 다세대주택"
    assert b.housing_type_warnings == ["X"] and b.name_hint_villa is True
    assert b.housing_type_confirmed_by is None and b.housing_type_confirmed_at is None
    apply_suggestion(b, HousingSuggestion(HousingType.OTHER, "b", ()), False)
    assert b.housing_type == HousingType.APARTMENT
    assert b.housing_type_suggested == "OTHER" and b.name_hint_villa is False
