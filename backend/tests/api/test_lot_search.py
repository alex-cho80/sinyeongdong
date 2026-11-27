"""지번 search on 건축물 (and the AssetPicker), the cross-building 호 list and 토지: real-world forms
('214-23', '214 23', '214-23번지', '신영동 214-23', '구기동 27-10', '214', '산5') matched EXACTLY on the
PNU's 본번/부번 digits (214 never matches 2140, 213-2 never matches 213-20); the 동 name filters by
the parcel address. No duplicate rows for buildings on several matching lots."""
import pytest

from tests import factories as f

A = "/api/admin/assets"
SY, GG = "1111018600", "1111018200"  # 신영동, 구기동 법정동코드


def pnu(adm, main, sub=0, san=False):
    return f"{adm}{2 if san else 1}{main:04d}{sub:04d}"


LOTS = {  # register_id: (adm, 동, main, sub, san)
    "B-214-23": (SY, "신영동", 214, 23, False),
    "B-214": (SY, "신영동", 214, 0, False),
    "B-2140": (SY, "신영동", 2140, 0, False),
    "B-213-2": (SY, "신영동", 213, 2, False),
    "B-213-20": (SY, "신영동", 213, 20, False),
    "B-SY-27-10": (SY, "신영동", 27, 10, False),
    "B-GG-27-10": (GG, "구기동", 27, 10, False),
    "B-SAN-5": (SY, "신영동", 5, 0, True),
}


@pytest.fixture
def lots(db_session):
    out = {}
    for reg, (adm, dong, main, sub, san) in LOTS.items():
        lot = f"{'산' if san else ''}{main}" + (f"-{sub}" if sub else "")
        p = f.parcel(db_session, pnu(adm, main, sub, san), address=f"서울특별시 종로구 {dong} {lot}")
        out[reg] = f.building(db_session, reg, p, name="가빌라" if reg == "B-214-23" else None)
        f.unit(db_session, out[reg], "101")
    # a building on TWO matching lots must appear once
    extra = f.parcel(db_session, pnu(SY, 214, 24), address="서울특별시 종로구 신영동 214-24")
    from app.models import BuildingParcel
    db_session.add(BuildingParcel(building_id=out["B-214-23"].id, parcel_id=extra.id))
    db_session.commit()
    return out


@pytest.fixture
def reader(sclient, make_user, full_login):
    full_login(make_user("read-lot@example.com", role="READ_ONLY"))
    return sclient


def _regs(client, url, q):
    r = client.get(url, params={"q": q, "page_size": 200})
    assert r.status_code == 200, r.text
    return sorted({i.get("register_id") or i.get("building_register_id") for i in r.json()["items"]})


@pytest.mark.parametrize(("q", "expected"), [
    ("214-23", ["B-214-23"]),
    ("214 23", ["B-214-23"]),
    ("214-23번지", ["B-214-23"]),
    ("신영동 214-23", ["B-214-23"]),
    ("종로구 신영동 214-23번지", ["B-214-23"]),
    ("214", ["B-214", "B-214-23"]),        # 본번 only: 214 and 214-*, never 2140
    ("2140", ["B-2140"]),
    ("213-2", ["B-213-2"]),                # never 213-20
    ("213-20", ["B-213-20"]),
    ("27-10", ["B-GG-27-10", "B-SY-27-10"]),
    ("구기동 27-10", ["B-GG-27-10"]),
    ("신영동 27-10", ["B-SY-27-10"]),
    ("산5", ["B-SAN-5"]),
    ("산 5", ["B-SAN-5"]),
    ("가빌라", ["B-214-23"]),              # names and register ids still work
    ("B-213-2", ["B-213-2", "B-213-20"]),
])
def test_building_search_by_lot(reader, lots, q, expected):
    assert _regs(reader, f"{A}/buildings", q) == expected


def test_no_duplicate_rows_for_a_building_on_two_matching_lots(reader, lots):
    r = reader.get(f"{A}/buildings", params={"q": "214", "page_size": 200}).json()
    regs = [i["register_id"] for i in r["items"]]
    assert regs.count("B-214-23") == 1 and r["total"] == 2


@pytest.mark.parametrize(("q", "expected"), [
    ("214-23", ["B-214-23"]), ("구기동 27-10", ["B-GG-27-10"]), ("213-2", ["B-213-2"]),
    ("가빌라", ["B-214-23"]),
])
def test_cross_building_unit_list_matches_the_lot_and_name(reader, lots, q, expected):
    assert _regs(reader, f"{A}/units", q) == expected


def test_unit_list_still_finds_ho(reader, lots):
    r = reader.get(f"{A}/units", params={"q": "101", "page_size": 200}).json()
    assert r["total"] == len(LOTS)


@pytest.mark.parametrize(("q", "expected"), [
    ("214", [pnu(SY, 214), pnu(SY, 214, 23), pnu(SY, 214, 24)]),
    ("213-2", [pnu(SY, 213, 2)]),
    ("구기동 27-10", [pnu(GG, 27, 10)]),
    (pnu(SY, 2140), [pnu(SY, 2140)]),       # a full PNU still works
])
def test_parcel_search_uses_the_same_lot_rule(reader, lots, q, expected):
    r = reader.get(f"{A}/parcels", params={"q": q, "page_size": 200}).json()
    assert sorted(i["pnu"] for i in r["items"]) == sorted(expected)
