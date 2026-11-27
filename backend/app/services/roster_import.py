"""토지등소유자 명부 가져오기 (import kind ``owner_roster``, item U).

A lawful owner roster (Excel/CSV) is MATCHED to the stored assets and to the provisional (임시)
owners the committee created while recording consents. ``import_service`` owns the file
handling (limits, parsing, column mapping, forbidden columns, encryption of contact, the
batch life cycle); this module owns the roster rules:

- row validation (``validate_row``),
- matching a row to ONE asset (``AssetIndex.match``): MATCHED_UNIT / MATCHED_BUILDING /
  MATCHED_LAND / AMBIGUOUS (candidates listed) / NOT_FOUND / OUTSIDE_SCOPE. 지번 is compared on
  the PNU's 산 flag + 본번 + 부번 exactly (214 never matches 2140) and the 동 name (신영동 vs
  구기동); 호 by building (대장번호 / 건물명 / 지번) + 동 + 호 through ``unit_labels.norm_*``,
- the plan (``plan``): per row RENAME (이름 확정 of the asset's provisional owner, in place: the
  owner id and so its consent stay), ASSIGN (ownership for the row's person), ALREADY (the
  person already holds it) or SKIP (확인 필요). Rows of assets WITHOUT an owner are grouped by
  normalised name + 종류 (+ the optional 소유자 식별 key) into ONE owner (다물권자); a name that
  matches an existing non-provisional owner needs an explicit choice (기존 소유자 사용 / 새
  소유자로 등록) — never merged silently. Several provisional owners are NEVER merged here
  (user decision): each matched provisional owner is renamed independently, and owners that
  end up with the same name are left to the duplicate_owner_names warning,
- approve (``apply``) and rollback (``rollback``), all-or-nothing.

Nothing here returns, logs or audits owner names or contact.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.engine.types import Intent, OwnerKind
from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    Owner,
    OwnerConsent,
    Ownership,
    OwnershipHistory,
    Parcel,
    Source,
)
from app.schemas.consent import ConsentPatch
from app.security import crypto
from app.services import consent_service as svc
from app.services.land_share import add_land_shares, ownership_snapshot
from app.services.scope import in_scope_assets
from app.services.unit_labels import norm_dong, norm_ho, unit_label

KIND = "owner_roster"

REQUIRED = {"display_name"}
OPTIONAL = {
    "kind", "agency_id", "jibun", "building", "dong", "ho", "asset_type", "share_num", "share_den",
    "verified", "whereabouts_unknown", "whereabouts_note", "contact", "intent",
    "document_submitted", "owner_ref",
}

# Korean (and a few plain) headers accepted without a column map. Compared after removing all
# whitespace and case-folding. A user column_map still wins.
ALIASES = {
    "소유자명": "display_name", "소유자": "display_name", "소유자이름": "display_name",
    "성명": "display_name", "이름": "display_name", "성명(명칭)": "display_name",
    "소유자종류": "kind", "종류": "kind", "소유자구분": "kind",
    "기관코드": "agency_id", "관리청": "agency_id", "재산관리청": "agency_id",
    "지번": "jibun", "소재지번": "jibun", "소재지": "jibun", "필지": "jibun",
    "건물": "building", "건물명": "building", "건축물": "building", "건축물명": "building",
    "대장번호": "building", "건축물대장번호": "building",
    "동": "dong", "동명": "dong", "호": "ho", "호수": "ho", "호실": "ho",
    "자산구분": "asset_type", "자산종류": "asset_type",
    "지분분자": "share_num", "지분분모": "share_den",
    "소유정보검증": "verified", "검증": "verified", "등기부확인": "verified",
    "등기부로확인함": "verified",
    "소재불명": "whereabouts_unknown", "사유": "whereabouts_note",
    "소재불명사유": "whereabouts_note",
    "연락처": "contact", "전화번호": "contact",
    "동의의사": "intent", "동의여부": "intent", "동의": "intent",
    "동의서제출": "document_submitted", "동의서": "document_submitted",
    "소유자식별(내부번호)": "owner_ref", "소유자식별": "owner_ref", "내부번호": "owner_ref",
}

STATUSES = ("MATCHED_UNIT", "MATCHED_BUILDING", "MATCHED_LAND", "AMBIGUOUS", "NOT_FOUND",
            "OUTSIDE_SCOPE", "ERROR")
MATCHED = {"MATCHED_UNIT", "MATCHED_BUILDING", "MATCHED_LAND"}

# review codes (the row is SKIPPED until resolved) and notes (informational, row still applies)
REVIEW_TEXT = {
    "AMBIGUOUS": "후보가 여러 개입니다 — 자산을 고르세요",
    "NOT_FOUND": "일치하는 자산이 없습니다",
    "OUTSIDE_SCOPE": "편입 필지 목록 밖의 자산입니다",
    "OWNER_DECISION": "같은 이름의 기존 소유자가 있습니다 — 기존 소유자 사용 / 새 소유자 등록을 고르세요",
    "OTHER_OWNER": "이 자산에 다른 소유자가 이미 있습니다 — 공유자로 추가하려면 '적용'을 고르세요",
    "CO_OWNED_PROVISIONAL": "임시 소유자가 있는 자산에 명부 소유자가 여러 명입니다 — 임시 소유자를 이을 사람을 고르세요",
    "PROVISIONAL_CONFLICT": "같은 임시 소유자에 서로 다른 소유자가 연결됩니다",
    "DUPLICATE_ROW": "같은 소유자·같은 자산 행이 이미 있습니다",
    "USER_SKIP": "건너뛰기로 선택함",
}
NOTE_TEXT = {
    "INTENT_MISMATCH": "같은 소유자의 동의 의사가 행마다 달라 적용하지 않습니다",
    "INTENT_DIFFERS": "기록된 동의와 달라 적용하지 않습니다(동의 화면에서 직접 수정)",
    "EXISTING_OWNER_KEPT": "기존 소유자 정보(종류·연락처·소재불명)는 바꾸지 않습니다",
}
KIND_WORDS = {"개인": ("PRIVATE", "개인"), "법인": ("PRIVATE", "법인"), "공공": ("PUBLIC", "공공"),
              "private": ("PRIVATE", "개인"), "public": ("PUBLIC", "공공")}
ASSET_WORDS = {"호": "UNIT", "전유": "UNIT", "전유부": "UNIT", "unit": "UNIT", "건물": "BUILDING",
               "건축물": "BUILDING", "building": "BUILDING", "토지": "LAND", "land": "LAND"}
INTENT_WORDS = {"동의": "AGREE", "찬성": "AGREE", "비동의": "DISAGREE", "부동의": "DISAGREE",
                "반대": "DISAGREE", "보류": "PENDING", "미확인": "UNKNOWN", "agree": "AGREE",
                "disagree": "DISAGREE", "pending": "PENDING", "unknown": "UNKNOWN"}
BOOL_WORDS = {"예": True, "네": True, "o": True, "y": True, "yes": True, "true": True, "1": True,
              "아니오": False, "아니요": False, "x": False, "n": False, "no": False,
              "false": False, "0": False}

_LOT_RE = re.compile(
    r"^(?P<area>.*?[가-힣])?\s*(?P<san>산)?\s*(?P<bon>\d{1,4})(?:\s*-\s*(?P<bu>\d{1,4}))?\s*(?:번지)?$")
_PNU_RE = re.compile(r"^\d{19}$")


class RowErrors(Exception):
    def __init__(self, errs: list[list[str]]):
        self.errs = errs


class RosterConflict(Exception):
    def __init__(self, message: str, extra: dict | None = None):
        super().__init__(message)
        self.message = message
        self.extra = extra or {}


# ---- small helpers -------------------------------------------------------------------------
def norm_name(name: str) -> str:
    """Same key as the owner list's 같은 사람인가요? check: no whitespace, case-folded."""
    return "".join((name or "").split()).lower()


def norm_header(h: str) -> str:
    return "".join((h or "").split()).lower()


def alias_for(header: str) -> str | None:
    return ALIASES.get(norm_header(header))


def _bool(v: str, field: str) -> bool:
    b = BOOL_WORDS.get(v.strip().lower())
    if b is None:
        raise RowErrors([[field, "예 또는 아니오로 입력하세요"]])
    return b


def parse_lot(text: str) -> dict | None:
    """'신영동 214-23' / '214-23' / '산 12' / a 19-digit PNU -> a lot key; None when unreadable."""
    t = " ".join(text.split())
    if _PNU_RE.match(t):
        return {"pnu": t}
    m = _LOT_RE.match(t)
    if not m:
        return None
    area = (m.group("area") or "").split()
    dong = area[-1] if area else None
    return {"dong": dong, "san": bool(m.group("san")), "bon": int(m.group("bon")),
            "bu": int(m.group("bu") or 0)}


def lot_key_of_pnu(pnu: str) -> tuple[bool, int, int] | None:
    if not _PNU_RE.match(pnu or ""):
        return None
    return pnu[10] == "2", int(pnu[11:15]), int(pnu[15:19])


def lot_dong(address: str | None) -> str | None:
    """'서울특별시 종로구 신영동 214-40' -> '신영동' (the last 동/리/가 word before the number)."""
    words = (address or "").split()
    for w in reversed(words):
        if w[-1:] in ("동", "리", "가") and not w[0].isdigit():
            return w
    return None


def gkey_of(name_key: str, kind_label: str, ref: str | None) -> str:
    raw = f"{name_key}|{kind_label}|{ref or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def mask_name(name: str) -> str:
    """Same masking as the duplicate-name list (김*수): first and last character only."""
    c = list("".join((name or "").split()))
    if len(c) <= 1:
        return "".join(c)
    if len(c) == 2:
        return c[0] + "*"
    return c[0] + "*" * (len(c) - 2) + c[-1]


# ---- row validation ------------------------------------------------------------------------
def validate_row(rec: dict) -> tuple[dict, str | None]:
    """Validated row data (no plaintext contact) and the encrypted contact."""
    errs: list[list[str]] = []
    out: dict = {}
    name = rec.get("display_name", "").strip()
    if not name or len(name) > 200:
        errs.append(["display_name", "소유자명이 필요합니다(200자 이내)"])
    out["display_name"] = name
    kw = KIND_WORDS.get(rec.get("kind", "개인").strip().lower() or "개인")
    if kw is None:
        errs.append(["kind", "소유자 종류는 개인, 법인 또는 공공입니다"])
        kw = ("PRIVATE", "개인")
    out["kind"], out["kind_label"] = kw
    agency = rec.get("agency_id", "").strip()
    if len(agency) > 64:
        errs.append(["agency_id", "기관 코드는 64자 이내입니다"])
    if agency:
        out["agency_id"] = agency
    if out["kind"] == "PUBLIC" and not agency:
        errs.append(["agency_id", "공공 소유자는 기관 코드(재산관리청)가 필요합니다"])
    for f, mx in (("building", 200), ("dong", 50), ("ho", 50), ("owner_ref", 100)):
        v = rec.get(f, "").strip()
        if len(v) > mx:
            errs.append([f, f"{mx}자 이내로 입력하세요"])
        elif v:
            out[f] = v
    jibun = rec.get("jibun", "").strip()
    if jibun:
        lot = parse_lot(jibun)
        if lot is None or len(jibun) > 100:
            errs.append(["jibun", "지번 형식을 읽을 수 없습니다(예: 신영동 214-23, 214-23, PNU 19자리)"])
        else:
            out["lot"] = lot
            out["jibun"] = jibun
    at = rec.get("asset_type", "").strip().lower()
    if at:
        a = ASSET_WORDS.get(at)
        if a is None:
            errs.append(["asset_type", "자산 구분은 호, 건물 또는 토지입니다"])
        else:
            out["asset_type"] = a
    else:
        out["asset_type"] = ("UNIT" if out.get("ho") else "BUILDING" if out.get("building")
                             else "LAND" if out.get("lot") else None)
        out["asset_type_derived"] = True
    a = out.get("asset_type")
    if a == "UNIT" and not (out.get("ho") and (out.get("building") or out.get("lot"))):
        errs.append(["ho", "호는 호와 함께 건물 또는 지번이 필요합니다"])
    elif a == "BUILDING" and not (out.get("building") or out.get("lot")):
        errs.append(["building", "건물은 대장번호·건물명 또는 지번이 필요합니다"])
    elif a == "LAND" and not out.get("lot"):
        errs.append(["jibun", "토지는 지번이 필요합니다"])
    elif a is None and not any(e[0] == "asset_type" for e in errs):
        errs.append(["jibun", "지번 또는 건물이 필요합니다"])
    num, den = rec.get("share_num", "").strip(), rec.get("share_den", "").strip()
    if num or den:
        if not (num.isdigit() and den.isdigit()) or int(den) <= 0 or int(num) > int(den):
            errs.append(["share_num", "지분은 분자·분모를 함께, 0 ≤ 분자 ≤ 분모(분모 > 0)로 입력하세요"])
        else:
            out["share_num"], out["share_den"], out["share_given"] = int(num), int(den), True
    for f in ("verified", "whereabouts_unknown", "document_submitted"):
        v = rec.get(f, "").strip()
        if v:
            try:
                out[f] = _bool(v, f)
            except RowErrors as e:
                errs += e.errs
    out.setdefault("verified", False)
    note = rec.get("whereabouts_note", "").strip()
    if len(note) > 500:
        errs.append(["whereabouts_note", "사유는 500자 이내입니다"])
    elif note:
        out["whereabouts_note"] = note
    if out.get("whereabouts_unknown") and not note:
        errs.append(["whereabouts_note", "소재불명은 사유가 필요합니다"])
    iv = rec.get("intent", "").strip().lower()
    if iv:
        i = INTENT_WORDS.get(iv)
        if i is None:
            errs.append(["intent", "동의 의사는 동의, 비동의, 보류 또는 미확인입니다"])
        else:
            out["intent"] = i
    contact = rec.get("contact", "").strip()
    if len(contact) > 200:
        errs.append(["contact", "연락처는 200자 이내입니다"])
    if errs:
        raise RowErrors(errs)
    return out, (crypto.encrypt(contact) if contact else None)


# ---- the asset index -----------------------------------------------------------------------
def _short_lot_label(dong: str | None, pnu: str) -> str:
    k = lot_key_of_pnu(pnu)
    if k is None:
        return pnu
    san, bon, bu = k
    num = f"{'산 ' if san else ''}{bon}" + (f"-{bu}" if bu else "")
    return f"{dong} {num}" if dong else num


class AssetIndex:
    """Everything the matcher needs, loaded once (parcels, buildings, units, owners, scope)."""

    def __init__(self, db: Session):
        self.parcels: dict[uuid.UUID, tuple[str, str | None]] = {
            i: (p, a) for i, p, a in db.execute(select(Parcel.id, Parcel.pnu, Parcel.address))}
        code_dong: dict[str, str] = {}
        for pnu, addr in self.parcels.values():
            d = lot_dong(addr)
            if d and pnu:
                code_dong.setdefault(pnu[:10], d)
        self.parcel_dong = {i: (lot_dong(a) or code_dong.get(p[:10])) for i, (p, a) in self.parcels.items()}
        self.by_pnu = {p: i for i, (p, _a) in self.parcels.items()}
        self.by_lotno: dict[tuple, list[uuid.UUID]] = defaultdict(list)
        for i, (p, _a) in self.parcels.items():
            k = lot_key_of_pnu(p)
            if k is not None:
                self.by_lotno[k].append(i)
        self.buildings = {i: (r, m, n) for i, r, m, n in db.execute(
            select(Building.id, Building.register_id, Building.mgmt_bld_no, Building.name))}
        self.bld_lots: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        self.lot_blds: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        for b, p in db.execute(select(BuildingParcel.building_id, BuildingParcel.parcel_id)):
            self.bld_lots[b].append(p)
            self.lot_blds[p].append(b)
        self.units: dict[uuid.UUID, list[tuple[uuid.UUID, str | None, str | None]]] = defaultdict(list)
        self.unit_bld: dict[uuid.UUID, uuid.UUID] = {}
        self.unit_place: dict[uuid.UUID, tuple[str | None, str | None]] = {}
        for u, b, d, h in db.execute(
                select(BuildingUnit.id, BuildingUnit.building_id, BuildingUnit.dong, BuildingUnit.ho)):
            self.units[b].append((u, d, h))
            self.unit_bld[u] = b
            self.unit_place[u] = (d, h)
        self.scope = in_scope_assets(db)
        self.asset_owners: dict[str, list[str]] = defaultdict(list)
        for oid, at, aid in db.execute(select(Ownership.owner_id, Ownership.asset_type, Ownership.asset_id)):
            self.asset_owners[f"{AssetType(at).value}:{aid}"].append(str(oid))
        self.owners: dict[str, dict] = {}
        self.by_name: dict[tuple[str, str], list[str]] = defaultdict(list)
        self.by_ref: dict[str, str] = {}
        for oid, name, kind, prov, ref in db.execute(
                select(Owner.id, Owner.display_name, Owner.kind, Owner.is_provisional, Owner.external_key)):
            k = OwnerKind(kind).value
            self.owners[str(oid)] = {"name": name, "kind": k, "provisional": bool(prov), "ref": ref}
            self.by_name[(norm_name(name), k)].append(str(oid))
            if ref:
                self.by_ref[ref] = str(oid)
        self.consent = {str(o): (Intent(i).value, bool(ds)) for o, i, ds in db.execute(
            select(OwnerConsent.owner_id, OwnerConsent.intent, OwnerConsent.document_submitted))}

    # -- lookups
    def lots(self, lot: dict) -> list[uuid.UUID]:
        if "pnu" in lot:
            i = self.by_pnu.get(lot["pnu"])
            return [i] if i else []
        ids = list(self.by_lotno.get((lot["san"], lot["bon"], lot["bu"]), []))
        if lot.get("dong") and ids:
            exact = [i for i in ids if self.parcel_dong.get(i) == lot["dong"]]
            # a parcel whose 동 is unknown (a stub from the 편입 필지 list) can still be the one
            ids = exact or [i for i in ids if self.parcel_dong.get(i) is None]
        return sorted(ids, key=lambda i: self.parcels[i][0])

    def find_buildings(self, value: str | None, lots: list[uuid.UUID] | None) -> list[uuid.UUID]:
        if value:
            exact = [b for b, (r, m, _n) in self.buildings.items() if value in (r, m)]
            if exact:
                return exact
            key = norm_name(value)
            named = [b for b, (_r, _m, n) in self.buildings.items() if n and norm_name(n) == key]
            if lots is not None:
                named = [b for b in named if set(self.bld_lots.get(b, ())) & set(lots)]
            return sorted(named, key=lambda b: self.buildings[b][0])
        if lots is None:
            return []
        out = {b for p in lots for b in self.lot_blds.get(p, ())}
        return sorted(out, key=lambda b: self.buildings[b][0])

    def in_scope(self, key: str) -> bool:
        at, aid = key.split(":", 1)
        return self.scope.contains(at, uuid.UUID(aid))

    def label(self, key: str) -> str:
        at, raw = key.split(":", 1)
        aid = uuid.UUID(raw)
        if at == "LAND":
            pnu, _a = self.parcels.get(aid, ("?", None))
            return _short_lot_label(self.parcel_dong.get(aid), pnu)
        if at == "BUILDING":
            return self._bld_label(aid)
        b = self.unit_bld.get(aid)
        d, h = self.unit_place.get(aid, (None, None))
        return f"{self._bld_label(b)} {unit_label(d, h)}".strip()

    def _bld_label(self, b: uuid.UUID | None) -> str:
        if b is None or b not in self.buildings:
            return "?"
        reg, _m, name = self.buildings[b]
        lots = self.bld_lots.get(b, [])
        lot = (_short_lot_label(self.parcel_dong.get(lots[0]), self.parcels[lots[0]][0])
               if lots else None)
        main = name or reg
        return f"{main} ({lot})" if lot else main

    def match(self, d: dict) -> dict:
        """-> {status, asset, candidates[]} for a validated row."""
        at = d.get("asset_type")
        lots = self.lots(d["lot"]) if d.get("lot") else None
        if at == "LAND":
            cands = [f"LAND:{p}" for p in (lots or [])]
        else:
            blds = self.find_buildings(d.get("building"), lots)
            if at == "BUILDING":
                cands = [f"BUILDING:{b}" for b in blds]
            else:
                hk, dk = norm_ho(d.get("ho")), norm_dong(d.get("dong"))
                cands = [f"UNIT:{u}" for b in blds for (u, ud, uh) in self.units.get(b, ())
                         if norm_ho(uh) == hk and (not d.get("dong") or norm_dong(ud) == dk)]
        return self.status_for(at, cands)

    def status_for(self, at: str, cands: list[str], picked: str | None = None) -> dict:
        out = {"candidates": cands, "labels": {c: self.label(c) for c in cands[:20]},
               "asset": None}
        if picked is not None and picked in cands:
            cands = [picked]
            out["picked"] = picked
        if not cands:
            out["status"] = "NOT_FOUND"
        elif len(cands) > 1:
            out["status"] = "AMBIGUOUS"
        else:
            out["asset"] = cands[0]
            out["status"] = f"MATCHED_{at}" if self.in_scope(cands[0]) else "OUTSIDE_SCOPE"
        out["in_scope"] = {c: self.in_scope(c) for c in out["labels"]}
        return out


# ---- the plan ------------------------------------------------------------------------------
def _sig(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:24]


def plan(db: Session, entries: list[dict], decisions: dict | None) -> tuple[dict, dict]:
    """Match every live row, decide what approve would do, store it on each entry
    (``entry["match"]``, ``entry["plan"]``). Returns (summary counts, targets by key).
    Targets: what approve creates/changes per owner (not stored; recomputed at approve)."""
    decisions = decisions or {}
    drows: dict = decisions.get("rows") or {}
    dgroups: dict = decisions.get("groups") or {}
    ix = AssetIndex(db)
    live = [e for e in entries if not e["errors"] and not e["dup"] and e.get("data")]
    for e in entries:
        e.pop("match", None)
        e.pop("plan", None)

    # 1. match
    for e in live:
        d = e["data"]
        m = ix.match(d)
        picked = (drows.get(str(e["row"])) or {}).get("asset")
        if picked and m["status"] == "AMBIGUOUS" and picked in m["candidates"]:
            m = ix.status_for(d["asset_type"], m["candidates"], picked)
        e["match"] = m

    # 2. groups (one person per normalised name + 종류 + optional key, within the file)
    groups: dict[str, dict] = {}
    for e in live:
        d = e["data"]
        g = gkey_of(norm_name(d["display_name"]), d["kind_label"], d.get("owner_ref"))
        e["gkey"] = g
        grp = groups.setdefault(g, {"rows": [], "name_key": norm_name(d["display_name"]),
                                    "kind": d["kind"], "ref": d.get("owner_ref")})
        grp["rows"].append(e)
    for g, grp in groups.items():
        same = [o for o in ix.by_name.get((grp["name_key"], grp["kind"]), [])
                if not ix.owners[o]["provisional"]]
        by_ref = ix.by_ref.get(grp["ref"]) if grp["ref"] else None
        existing = sorted(set(same) | ({by_ref} if by_ref else set()))
        grp["existing"] = existing
        chosen = dgroups.get(g)
        if chosen == "new" or (chosen and chosen in existing):
            grp["decision"] = chosen
        elif by_ref:
            grp["decision"] = by_ref  # the committee's own key: the same owner
        elif existing:
            grp["decision"] = None  # never merged silently: the user chooses
        else:
            grp["decision"] = "new"

    # 3. per row action
    by_asset: dict[str, list[dict]] = defaultdict(list)
    for e in live:
        if e["match"]["status"] in MATCHED:
            by_asset[e["match"]["asset"]].append(e)
    seen_pairs: set = set()
    rename_claims: dict[str, set] = defaultdict(set)
    for e in live:
        m, g = e["match"], groups[e["gkey"]]
        p = {"action": "SKIP", "review": [], "notes": [], "owner": None}
        e["plan"] = p
        over = drows.get(str(e["row"])) or {}
        if m["status"] not in MATCHED:
            p["review"].append(m["status"] if m["status"] != "OUTSIDE_SCOPE" else "OUTSIDE_SCOPE")
            continue
        key = m["asset"]
        if (e["gkey"], key) in seen_pairs:
            p["review"].append("DUPLICATE_ROW")
            continue
        seen_pairs.add((e["gkey"], key))
        if over.get("action") == "skip":
            p["review"].append("USER_SKIP")
            continue
        owners = ix.asset_owners.get(key, [])
        person = g["decision"]
        groups_here = {x["gkey"] for x in by_asset[key]}
        if person not in (None, "new") and person in owners:
            p["action"], p["owner"] = "ALREADY", person
        elif not owners:
            p["action"] = "ASSIGN"
        elif len(owners) == 1 and ix.owners[owners[0]]["provisional"]:
            stand = [x for x in by_asset[key] if (drows.get(str(x["row"])) or {}).get("stand_in")]
            if len(groups_here) == 1 or (len(stand) == 1 and stand[0] is e):
                p["action"], p["owner"] = "RENAME", owners[0]
                rename_claims[owners[0]].add(e["gkey"])
            elif len(stand) == 1:
                p["action"] = "ASSIGN"  # a co-owner next to the person who takes the stand-in
            else:
                p["review"].append("CO_OWNED_PROVISIONAL")
        elif over.get("action") == "apply":
            p["action"] = "ASSIGN"
        else:
            p["review"].append("OTHER_OWNER")
        if p["action"] == "ASSIGN":
            if person is None:
                p["review"].append("OWNER_DECISION")
                p["action"] = "SKIP"
            else:
                p["owner"] = person if person != "new" else f"new:{e['gkey']}"
    # a provisional owner claimed by two different persons: nobody renames it
    for e in live:
        p = e["plan"]
        if p["action"] == "RENAME" and len(rename_claims[p["owner"]]) > 1:
            p["action"], p["owner"] = "SKIP", None
            p["review"].append("PROVISIONAL_CONFLICT")

    # 4. targets (one per resulting owner) and the consent each would get
    targets: dict[str, dict] = {}
    for e in live:
        p = e["plan"]
        if p["action"] == "SKIP":
            continue
        o = p["owner"]
        if p["action"] == "RENAME":
            tk, tkind = f"P:{o}", "rename"
        elif o.startswith("new:"):
            tk, tkind = f"N:{e['gkey']}", "new"
        else:
            tk, tkind = f"E:{o}", "existing"
        t = targets.setdefault(tk, {"kind": tkind, "owner_id": None if tkind == "new" else o,
                                    "gkey": e["gkey"], "rows": []})
        t["rows"].append(e)
        p["target"] = tk
    for tk, t in targets.items():
        rows = t["rows"]
        d0 = rows[0]["data"]
        t["name"], t["kind_value"] = d0["display_name"], d0["kind"]
        t["agency_id"] = next((r["data"]["agency_id"] for r in rows if r["data"].get("agency_id")), None)
        t["owner_ref"] = d0.get("owner_ref")
        t["contact_enc"] = next((r["contact_enc"] for r in rows if r.get("contact_enc")), None)
        wu = [r["data"] for r in rows if r["data"].get("whereabouts_unknown")]
        t["whereabouts"] = (True, wu[0]["whereabouts_note"]) if wu else None
        if t["kind"] == "existing":
            if t["contact_enc"] or t["whereabouts"] or d0["kind"] != ix.owners[t["owner_id"]]["kind"]:
                for r in rows:
                    r["plan"]["notes"].append("EXISTING_OWNER_KEPT")
        intents = {r["data"]["intent"] for r in rows if r["data"].get("intent")}
        docs = {r["data"]["document_submitted"] for r in rows if "document_submitted" in r["data"]}
        patch: dict = {}
        if len(intents) > 1 or len(docs) > 1:
            for r in rows:
                if r["data"].get("intent") or "document_submitted" in r["data"]:
                    r["plan"]["notes"].append("INTENT_MISMATCH")
        else:
            current, cur_doc = ix.consent.get(t["owner_id"] or "", ("UNKNOWN", False))
            if intents:
                v = next(iter(intents))
                if current not in ("UNKNOWN", v):
                    for r in rows:
                        if r["data"].get("intent"):
                            r["plan"]["notes"].append("INTENT_DIFFERS")
                    docs = set()
                elif v != current:
                    patch["intent"] = v
            if docs and next(iter(docs)) != cur_doc:
                patch["document_submitted"] = next(iter(docs))
        t["consent_patch"] = patch or None

    # 5. counts
    counts = {s: 0 for s in STATUSES}
    for e in entries:
        if e["errors"]:
            counts["ERROR"] += 1
        elif e.get("match"):
            counts[e["match"]["status"]] += 1
    review_rows = [e for e in live if e["plan"]["action"] == "SKIP"]
    decisions_required = sum(
        1 for g in groups.values() if g["decision"] is None
        and any("OWNER_DECISION" in r["plan"]["review"] for r in g["rows"]))
    # owners sharing one normalised name after approve (info: a later merge may be needed)
    names: dict[str, set] = defaultdict(set)
    for tk, t in targets.items():
        names[norm_name(t["name"])].add(tk if t["kind"] == "new" else t["owner_id"])
    same_name = 0
    for nk, ids in names.items():
        others = {o for o in ix.by_name.get((nk, "PRIVATE"), []) + ix.by_name.get((nk, "PUBLIC"), [])
                  if not ix.owners[o]["provisional"]}
        total = ids | others
        if len(total) > 1:
            same_name += len(total)
    for e in live:
        g = groups[e["gkey"]]
        e["plan"]["existing"] = g["existing"]
        e["plan"]["decision"] = g["decision"]
    summary = {
        "statuses": counts,
        "ok_rows": len(live) - len(review_rows),
        "review_rows": len(review_rows),
        "renamed_provisional": sum(1 for t in targets.values() if t["kind"] == "rename"),
        "new_owners": sum(1 for t in targets.values() if t["kind"] == "new"),
        "existing_owners": sum(1 for t in targets.values() if t["kind"] == "existing"),
        "ownerships_new": sum(1 for e in live if e["plan"]["action"] == "ASSIGN"),
        "decisions_required": decisions_required,
        "consents_to_apply": sum(1 for t in targets.values() if t["consent_patch"]),
        "intent_notes": sum(1 for e in live if any(n.startswith("INTENT") for n in e["plan"]["notes"])),
        # applied rows that still carry a note (shown under 확인 필요 too)
        "note_rows": sum(1 for e in live if e["plan"]["action"] != "SKIP" and e["plan"]["notes"]),
        "same_name_owners": same_name,
    }
    summary["sig"] = _sig({
        "rows": [(e["row"], e["plan"]["action"], e["match"].get("asset"), e["plan"].get("target"),
                  e["plan"]["review"]) for e in live],
        "consents": {k: t["consent_patch"] for k, t in targets.items()},
        "existing": {k: g["existing"] for k, g in groups.items()},
    })
    return summary, targets


def review_rows_for_csv(entries: list[dict]):
    """(row, field, message) for rows that will be skipped: status and candidates (asset labels
    only — never a name or contact)."""
    for e in entries:
        p, m = e.get("plan"), e.get("match")
        if not p or p["action"] != "SKIP":
            continue
        for code in p["review"]:
            msg = REVIEW_TEXT.get(code, code)
            if code == "AMBIGUOUS" and m:
                msg += ": " + " / ".join(m["labels"].values())
            yield [e["row"], code, msg]


# ---- approve -------------------------------------------------------------------------------
_OWNER_FIELDS = ("display_name", "kind", "agency_id", "is_provisional", "whereabouts_unknown",
                 "whereabouts_note", "contact_encrypted", "external_key")


def _owner_state(o: Owner) -> dict:
    out = {f: getattr(o, f) for f in _OWNER_FIELDS}
    out["kind"] = OwnerKind(o.kind).value
    return out


def _restore_owner(o: Owner, state: dict) -> None:
    for f in _OWNER_FIELDS:
        v = state[f]
        setattr(o, f, OwnerKind(v) if f == "kind" else v)


def _ref_free(db: Session, ref: str | None, owner_id=None) -> bool:
    if not ref:
        return False
    other = db.scalar(select(Owner.id).where(Owner.external_key == ref))
    return other is None or other == owner_id


def _ensure_ownership(db, batch, actor, owner_id, key: str, d: dict, undo: dict, counts: dict):
    at_s, raw = key.split(":", 1)
    at, aid = AssetType(at_s), uuid.UUID(raw)
    own = db.scalars(select(Ownership).where(
        Ownership.owner_id == owner_id, Ownership.asset_type == at, Ownership.asset_id == aid)
        .with_for_update()).first()
    if own is not None:
        before = ownership_snapshot(own)
        if d.get("verified") and not own.verified:
            own.verified = True  # only ever upgraded: a roster 아니오 never un-verifies a row
        if d.get("share_given"):
            own.share_num, own.share_den = d["share_num"], d["share_den"]
        if ownership_snapshot(own) != before:
            db.flush()
            db.add(OwnershipHistory(ownership_id=own.id, before=before,
                                    after=ownership_snapshot(own), changed_by=actor.id))
            if str(own.id) not in undo["ownerships_created"] and not any(
                    u["id"] == str(own.id) for u in undo["ownerships_updated"]):
                undo["ownerships_updated"].append({"id": str(own.id), "before": before})
            counts["ownerships_updated"] += 1
        return
    own = Ownership(owner_id=owner_id, asset_type=at, asset_id=aid,
                    share_num=d.get("share_num", 1), share_den=d.get("share_den", 1),
                    verified=bool(d.get("verified")), source=Source.IMPORT, import_batch_id=batch.id)
    db.add(own)
    db.flush()
    db.add(OwnershipHistory(ownership_id=own.id, before=None, after=ownership_snapshot(own),
                            changed_by=actor.id))
    undo["ownerships_created"][str(own.id)] = None
    counts["ownerships_created"] += 1
    if at == AssetType.UNIT:
        # (0012, user decision d) a 호 owner is a 대지권 holder of the building's lots
        unit = db.get(BuildingUnit, aid)
        for x in add_land_shares(db, actor.id, owner_id, unit.building_id):
            undo["ownerships_created"][str(x.id)] = None
            counts["land_shares_added"] += 1


def apply(db: Session, batch, actor, rows: list[dict], undo: dict, skip_review: bool) -> dict:
    """Approve: re-plan against the current data (must equal the preview the user saw), then
    rename / create owners, add ownerships, apply consents. Caller owns the transaction and
    runs the single after_data_change at the end."""
    from app.services.import_service import fingerprint

    summary = batch.summary or {}
    stored = summary.get("roster") or {}
    entries = copy.deepcopy(rows)
    counts_now, targets = plan(db, entries, summary.get("roster_decisions"))
    if counts_now["sig"] != stored.get("sig"):
        raise RosterConflict("roster_changed")
    if counts_now["decisions_required"]:
        raise RosterConflict("roster_decisions_required", {"count": counts_now["decisions_required"]})
    error_rows = sum(1 for r in rows if r["errors"])
    if (error_rows or counts_now["review_rows"]) and not skip_review:
        raise RosterConflict(
            "batch has error rows; fix the file or approve with skip_error_rows=true",
            {"error_rows": error_rows + counts_now["review_rows"]})
    undo.update({"owners_created": {}, "owners_renamed": [], "ownerships_created": {},
                 "ownerships_updated": [], "consents": [], "consent_versions": {}})
    counts = {"renamed_provisional": 0, "new_owners": 0, "existing_owners": 0,
              "ownerships_created": 0, "ownerships_updated": 0, "land_shares_added": 0,
              "consents_applied": 0, "consents_skipped": 0}
    owner_of: dict[str, Owner] = {}
    for tk in sorted(targets, key=lambda k: targets[k]["rows"][0]["row"]):
        t = targets[tk]
        if t["kind"] == "new":
            o = Owner(display_name=t["name"], kind=OwnerKind(t["kind_value"]), agency_id=t["agency_id"],
                      source=Source.IMPORT, import_batch_id=batch.id,
                      contact_encrypted=t["contact_enc"],
                      external_key=t["owner_ref"] if _ref_free(db, t["owner_ref"]) else None)
            if t["whereabouts"]:
                o.whereabouts_unknown, o.whereabouts_note = t["whereabouts"]
            db.add(o)
            db.flush()
            undo["owners_created"][str(o.id)] = None
            counts["new_owners"] += 1
        else:
            o = db.scalars(select(Owner).where(Owner.id == uuid.UUID(t["owner_id"]))
                           .with_for_update()).first()
            if o is None or (t["kind"] == "rename" and not o.is_provisional):
                raise RosterConflict("roster_changed")
            if t["kind"] == "rename":
                before = _owner_state(o)
                # 이름 확정 IN PLACE: same owner id, so its voter units and its consent stay
                o.display_name = t["name"]
                o.is_provisional = False
                o.kind = OwnerKind(t["kind_value"])
                if t["agency_id"]:
                    o.agency_id = t["agency_id"]
                if t["contact_enc"]:
                    o.contact_encrypted = t["contact_enc"]
                if t["whereabouts"]:
                    o.whereabouts_unknown, o.whereabouts_note = t["whereabouts"]
                if not o.external_key and _ref_free(db, t["owner_ref"], o.id):
                    o.external_key = t["owner_ref"]
                db.flush()
                undo["owners_renamed"].append({"id": str(o.id), "before": before})
                counts["renamed_provisional"] += 1
            else:
                counts["existing_owners"] += 1
        owner_of[tk] = o
        for e in t["rows"]:
            _ensure_ownership(db, batch, actor, o.id, e["match"]["asset"], e["data"], undo, counts)
    db.flush()
    # consent records exist only for owners in a unit: rebuild first, then apply per owner
    svc.rebuild_voter_units(db)
    for tk, t in targets.items():
        if not t["consent_patch"]:
            continue
        o = owner_of[tk]
        rec = svc._lock_owner_consent(db, o.id)
        if rec is None:
            counts["consents_skipped"] += 1
            continue
        before = svc.owner_consent_state(rec)
        try:
            patch = ConsentPatch.model_validate({**t["consent_patch"], "version": rec.version})
            svc.set_owner_consent(db, o.id, patch, rec.version, actor.id, recalc=False)
        except (svc.ConsentConflict, svc.ConsentInvalid, svc.StaleVersion, svc.ConsentNotFound):
            counts["consents_skipped"] += 1
            continue
        if t["kind"] != "new":
            undo["consents"].append({"owner_id": str(o.id), "before": before,
                                     "after_version": rec.version})
        counts["consents_applied"] += 1
    db.flush()
    for oid in undo["owners_created"]:
        undo["owners_created"][oid] = fingerprint(db.get(Owner, uuid.UUID(oid)))
        undo["consent_versions"][oid] = db.scalar(
            select(OwnerConsent.version).where(OwnerConsent.owner_id == uuid.UUID(oid)))
    for r in undo["owners_renamed"]:
        r["fp"] = fingerprint(db.get(Owner, uuid.UUID(r["id"])))
    for oid in undo["ownerships_created"]:
        undo["ownerships_created"][oid] = fingerprint(db.get(Ownership, uuid.UUID(oid)))
    for r in undo["ownerships_updated"]:
        r["fp"] = fingerprint(db.get(Ownership, uuid.UUID(r["id"])))
    counts["applied"] = sum(1 for t in targets.values() for _ in t["rows"])
    counts["skipped_review"] = counts_now["review_rows"]
    return counts


# ---- rollback ------------------------------------------------------------------------------
def rollback_conflicts(db: Session, batch) -> list[dict]:
    from app.services.import_service import fingerprint

    undo = batch.undo or {}
    approved_at = batch.approved_at
    out: list[dict] = []

    def changed(obj, fp) -> bool:
        return fp != fingerprint(obj) or (approved_at is not None and obj.updated_at > approved_at)

    created_owns = {uuid.UUID(i) for i in undo.get("ownerships_created", {})}
    for oid, fp in undo.get("owners_created", {}).items():
        o = db.get(Owner, uuid.UUID(oid))
        if o is None:
            continue
        reason = None
        rec = db.execute(select(OwnerConsent.version, OwnerConsent.intent)
                         .where(OwnerConsent.owner_id == o.id)).first()
        recorded = undo.get("consent_versions", {}).get(oid)
        # a record the rebuild created later (no unit at approve time) and nobody edited is fine
        untouched_new = recorded is None and rec is not None and rec[0] == 1 and Intent(rec[1]) is Intent.UNKNOWN
        others = db.scalars(select(Ownership.id).where(Ownership.owner_id == o.id)).all()
        if changed(o, fp):
            reason = "edited_since_import"
        elif (rec[0] if rec else None) != recorded and not untouched_new:
            reason = "has_consent_history"
        elif any(i not in created_owns for i in others):
            reason = "referenced_by_other_rows"
        if reason:
            out.append({"table": "owners", "id": oid, "reason": reason})
    for r in undo.get("owners_renamed", []):
        o = db.get(Owner, uuid.UUID(r["id"]))
        if o is not None and changed(o, r.get("fp")):
            out.append({"table": "owners", "id": r["id"], "reason": "edited_since_import"})
    for oid, fp in undo.get("ownerships_created", {}).items():
        o = db.get(Ownership, uuid.UUID(oid))
        if o is not None and changed(o, fp):
            out.append({"table": "ownerships", "id": oid, "reason": "edited_since_import"})
    for r in undo.get("ownerships_updated", []):
        o = db.get(Ownership, uuid.UUID(r["id"]))
        if o is not None and changed(o, r.get("fp")):
            out.append({"table": "ownerships", "id": r["id"], "reason": "edited_since_import"})
    for c in undo.get("consents", []):
        v = db.scalar(select(OwnerConsent.version).where(OwnerConsent.owner_id == uuid.UUID(c["owner_id"])))
        if v is not None and v != c["after_version"]:
            out.append({"table": "consents", "id": c["owner_id"], "reason": "edited_since_import"})
    return out


def rollback(db: Session, batch, actor) -> int:
    """All-or-nothing undo (the caller checked ``rollback_conflicts`` is empty): consents of
    renamed / existing owners back to their state before the import, ownership edits restored,
    created ownerships and owners removed, renamed owners provisional again with their old name.
    Returns the number of restored/removed rows."""
    from app.services.import_service import _restore_consents

    undo = batch.undo or {}
    n, _ = _restore_consents(db, batch, actor)
    for r in undo.get("ownerships_updated", []):
        o = db.get(Ownership, uuid.UUID(r["id"]))
        if o is None:
            continue
        now = ownership_snapshot(o)
        o.share_num, o.share_den = r["before"]["share_num"], r["before"]["share_den"]
        o.verified = r["before"]["verified"]
        db.flush()
        db.add(OwnershipHistory(ownership_id=o.id, before=now, after=ownership_snapshot(o),
                                changed_by=actor.id))
        n += 1
    for oid in undo.get("ownerships_created", {}):
        o = db.get(Ownership, uuid.UUID(oid))
        if o is None:
            continue
        db.add(OwnershipHistory(ownership_id=o.id, before=ownership_snapshot(o), after=None,
                                changed_by=actor.id))
        db.delete(o)
        n += 1
    db.flush()
    for oid in undo.get("owners_created", {}):
        o = db.get(Owner, uuid.UUID(oid))
        if o is None:
            continue
        svc.remove_owner_consent(db, o, actor.id, "owner roster import rolled back")
        db.execute(delete(Owner).where(Owner.id == o.id))
        n += 1
    for r in undo.get("owners_renamed", []):
        o = db.get(Owner, uuid.UUID(r["id"]))
        if o is None:
            continue
        _restore_owner(o, r["before"])
        n += 1
    db.flush()
    return n


# ---- reading (rows table) ------------------------------------------------------------------
def rows_view(db: Session, entries: list[dict], *, show_names: bool, flt: str, page: int,
              page_size: int) -> dict:
    """The per-row table of a PREVIEW. Names are masked unless ``show_names`` (ADMIN /
    SUPER_ADMIN); existing-owner candidates carry id + (masked) name only."""
    def bucket(e) -> str:
        if e["errors"]:
            return "review"
        p = e.get("plan")
        if not p:
            return "review" if e["dup"] else "ok"
        return "review" if p["action"] == "SKIP" or p["notes"] else "ok"

    sel = [e for e in entries if flt == "all" or bucket(e) == flt]
    total = len(sel)
    chunk = sel[(page - 1) * page_size: page * page_size]
    ids = {uuid.UUID(o) for e in chunk for o in ((e.get("plan") or {}).get("existing") or [])}
    ids |= {uuid.UUID(e["plan"]["owner"]) for e in chunk if e.get("plan") and e["plan"].get("owner")
            and not e["plan"]["owner"].startswith("new:")}
    names = {str(i): (n, p) for i, n, p in db.execute(
        select(Owner.id, Owner.display_name, Owner.is_provisional).where(Owner.id.in_(ids)))} if ids else {}

    def shown(n: str | None, provisional: bool = False) -> str | None:
        if n is None:
            return None
        return n if show_names or provisional else mask_name(n)

    items = []
    for e in chunk:
        d = e.get("data") or {}
        m = e.get("match") or {}
        p = e.get("plan") or {}
        owner = p.get("owner")
        cur = names.get(owner) if owner and not owner.startswith("new:") else None
        items.append({
            "row": e["row"],
            "status": "ERROR" if e["errors"] else ("DUPLICATE" if e["dup"] else m.get("status")),
            "errors": [{"field": f, "message": msg} for f, msg in e["errors"]],
            "name": shown(d.get("display_name")),
            "kind_label": d.get("kind_label"),
            "input": {k: d.get(k) for k in ("jibun", "building", "dong", "ho", "asset_type")},
            "asset": ({"key": m["asset"], "label": m["labels"].get(m["asset"])}
                      if m.get("asset") else None),
            "candidates": [{"key": k, "label": lbl, "in_scope": (m.get("in_scope") or {}).get(k)}
                           for k, lbl in (m.get("labels") or {}).items()],
            "candidate_count": len(m.get("candidates") or []),
            "action": p.get("action"),
            "review": [{"code": c, "message": REVIEW_TEXT.get(c, c)} for c in p.get("review", [])],
            "notes": [{"code": c, "message": NOTE_TEXT.get(c, c)} for c in dict.fromkeys(p.get("notes", []))],
            "group": e.get("gkey"),
            "decision": p.get("decision"),
            "existing": [{"id": o, "name": shown(*names.get(o, (None, False)))}
                         for o in p.get("existing", [])],
            "provisional_name": cur[0] if cur and p.get("action") == "RENAME" else None,
            "intent": d.get("intent"),
            "document_submitted": d.get("document_submitted"),
            "verified": d.get("verified"),
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def merge_decisions(old: dict | None, body: dict) -> dict:
    """Merge one decisions request into the stored ones (None clears an entry)."""
    out = {"rows": dict((old or {}).get("rows") or {}), "groups": dict((old or {}).get("groups") or {})}
    for k, v in (body.get("rows") or {}).items():
        if v is None:
            out["rows"].pop(str(k), None)
        else:
            out["rows"][str(k)] = {kk: vv for kk, vv in v.items() if vv not in (None, False)}
    for k, v in (body.get("groups") or {}).items():
        if v is None:
            out["groups"].pop(k, None)
        else:
            out["groups"][k] = v
    return out
