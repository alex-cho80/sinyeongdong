"""Synthetic world shared by the security exposure tests (no real personal data)."""
from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal

from openpyxl import load_workbook
from sqlalchemy import select

from app.engine.types import OwnerKind
from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    Owner,
    Ownership,
    Parcel,
    VoterUnitRow,
)
from app.security import crypto

H = "X-CSRF-Token"

# Distinctive synthetic phone numbers (never reused elsewhere in the test-suite).
CONTACT_A = "010-7351-2486"
CONTACT_B = "02-3987-6140"
CONTACT_C = "010-5512-9034"  # arrives through an owners import
CONTACT_D = "010-6648-2271"  # in an import row that FAILS validation (errors.csv)
CONTACTS = [CONTACT_A, CONTACT_B, CONTACT_C, CONTACT_D]
NAME_A, NAME_B, NAME_C = "김보안테스트", "이은닉테스트", "박가져옴테스트"
NAMES = [NAME_A, NAME_B, NAME_C]
NOTE = "비공개메모-ZX81"


def contact_variants(c: str) -> list[str]:
    digits = re.sub(r"\D", "", c)
    return [c, digits, c.replace("-", " "), c.replace("-", ".")]


def digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def body_text(resp) -> str:
    """Response body normalised for scanning: JSON re-dumped unescaped, xlsx cells joined."""
    ctype = resp.headers.get("content-type", "")
    if "spreadsheetml" in ctype:
        wb = load_workbook(io.BytesIO(resp.content), read_only=True)
        return "\n".join(
            str(c) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for c in row
        )
    text = resp.content.decode("utf-8", errors="replace")
    if "json" in ctype:
        try:
            return json.dumps(json.loads(text), ensure_ascii=False)
        except ValueError:
            pass
    return text


def find_leaks(text: str, secrets: list[str]) -> list[str]:
    """Each secret leaks if its raw/variant form OR digit-only form appears."""
    hits = []
    flat = digits_only(text)
    for s in secrets:
        for v in contact_variants(s):
            if v in text:
                hits.append(v)
        d = digits_only(s)
        if len(d) >= 8 and d in flat:
            hits.append(f"digits:{d}")
    return sorted(set(hits))


@dataclass
class World:
    parcel_ids: list = field(default_factory=list)
    pnus: list = field(default_factory=list)
    building_id: object = None
    unit_id: object = None
    owner_ids: dict = field(default_factory=dict)
    voter_ids: list = field(default_factory=list)
    batch_ids: dict = field(default_factory=dict)
    district_id: object = None
    user_id: object = None


def seed_world(db, sclient, make_user, full_login) -> World:
    """Owners A/B directly in the DB (encrypted contact); consent edit, ownership edit,
    a clean owners import (contact C) and a failing one (contact D) through the API as ADMIN."""
    from app.services.consent_service import rebuild_voter_units, recalculate

    w = World()
    p1 = Parcel(pnu="1111010100100010001", address="서울 종로구 보안로 1", area_m2=Decimal("120.5"))
    p2 = Parcel(pnu="1111010100100010002", address="서울 종로구 보안로 2", area_m2=Decimal("80"))
    db.add_all([p1, p2])
    db.flush()
    b = Building(register_id="SEC-B1", name="보안빌라", housing_type="MULTI_UNIT")
    db.add(b)
    db.flush()
    db.add(BuildingParcel(building_id=b.id, parcel_id=p1.id))
    u = BuildingUnit(building_id=b.id, dong="A", ho="101")
    db.add(u)
    db.flush()
    oa = Owner(kind=OwnerKind.PRIVATE, display_name=NAME_A,
               contact_encrypted=crypto.encrypt(CONTACT_A))
    ob = Owner(kind=OwnerKind.PRIVATE, display_name=NAME_B,
               contact_encrypted=crypto.encrypt(CONTACT_B), whereabouts_note=NOTE)
    db.add_all([oa, ob])
    db.flush()
    own_a = Ownership(owner_id=oa.id, asset_type=AssetType.LAND, asset_id=p1.id,
                      share_num=1, share_den=1, verified=True)
    db.add_all([own_a, Ownership(owner_id=oa.id, asset_type=AssetType.LAND, asset_id=p2.id,
                                 share_num=1, share_den=1, verified=True),
                Ownership(owner_id=ob.id, asset_type=AssetType.UNIT, asset_id=u.id,
                          share_num=1, share_den=1, verified=True)])
    db.flush()
    rebuild_voter_units(db)
    recalculate(db)

    w.parcel_ids, w.pnus = [p1.id, p2.id], [p1.pnu, p2.pnu]
    w.building_id, w.unit_id = b.id, u.id
    w.owner_ids = {"A": oa.id, "B": ob.id}
    w.voter_ids = [r.voter_id for r in db.scalars(select(VoterUnitRow)).all()]

    admin = make_user("seed-admin@example.com", role="SUPER_ADMIN")
    csrf = full_login(admin)
    w.user_id = admin.id
    # consent edit (writes history rows) + ownership edit (ownership history)
    r = sclient.get("/api/admin/consents", headers={H: csrf})
    member = r.json()["items"][0]["members"][0]  # (0012) consent is per owner
    r = sclient.put(f"/api/admin/consents/owners/{member['owner_id']}",
                    json={"intent": "AGREE", "note": "확인함", "version": member["version"]},
                    headers={H: csrf})
    assert r.status_code == 200, r.text
    r = sclient.put(f"/api/admin/people/ownerships/{own_a.id}",
                    json={"share_num": 1, "share_den": 1}, headers={H: csrf})
    assert r.status_code == 200, r.text
    # owner created through the API with a contact, then edited
    r = sclient.post("/api/admin/people/owners",
                     json={"kind": "PRIVATE", "display_name": "최등록테스트",
                           "contact": "010-1200-3400"}, headers={H: csrf})
    assert r.status_code == 201, r.text
    # clean import with contact (approved) and a failing one (errors.csv)
    ok = ("owner_key,kind,display_name,contact\n"
          f"K-IMP-1,PRIVATE,{NAME_C},{CONTACT_C}\n").encode()
    bad = ("owner_key,kind,display_name,contact\n"
           f"K-IMP-2,NOT_A_KIND,이름오류테스트,{CONTACT_D}\n").encode()
    r = sclient.post("/api/admin/imports", files={"file": ("o.csv", ok, "text/csv")},
                     data={"kind": "owners"}, headers={H: csrf})
    assert r.status_code == 201, r.text
    w.batch_ids["ok"] = r.json()["id"]
    r = sclient.post(f"/api/admin/imports/{w.batch_ids['ok']}/approve",
                     json={"skip_error_rows": False}, headers={H: csrf})
    assert r.status_code == 200, r.text
    r = sclient.post("/api/admin/imports", files={"file": ("o2.csv", bad, "text/csv")},
                     data={"kind": "owners"}, headers={H: csrf})
    assert r.status_code == 201, r.text
    w.batch_ids["bad"] = r.json()["id"]
    r = sclient.post("/api/admin/districts", json={"name": "보안구역"},
                     headers={H: csrf})
    assert r.status_code == 201, r.text
    w.district_id = r.json()["id"]
    sclient.cookies.clear()
    w.voter_ids = [r.voter_id for r in db.scalars(select(VoterUnitRow)).all()]
    return w
