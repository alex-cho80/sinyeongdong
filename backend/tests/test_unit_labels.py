"""동/호 labels: real 건축HUB 전유부 values already carry the suffix ('다동', '2층302호'); a suffix is
appended only when missing, so a label never reads '호호' / '동동'."""
import pytest

from app.services.unit_labels import unit_label, with_suffix


@pytest.mark.parametrize(("dong", "ho", "label"), [
    ("다동", "2층302호", "다동 2층302호"),
    ("1", "302", "1동 302호"),
    ("가", "101", "가동 101호"),
    ("가동", "302호", "가동 302호"),
    ("A동", "B01호", "A동 B01호"),
    ("101동", "2층 302호", "101동 2층 302호"),
    ("  다동 ", " 302 ", "다동 302호"),
    (None, "302호", "302호"),
    ("가", None, "가동"),
    (None, None, ""),
    ("", "  ", ""),
])
def test_unit_label_appends_a_suffix_only_when_missing(dong, ho, label):
    assert unit_label(dong, ho) == label
    assert "호호" not in label and "동동" not in label


def test_with_suffix():
    assert with_suffix("B01", "호") == "B01호" and with_suffix("B01호", "호") == "B01호"
    assert with_suffix("  ", "호") is None and with_suffix(None, "동") is None
