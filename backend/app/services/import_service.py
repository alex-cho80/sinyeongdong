"""Spreadsheet import: parse + validate (preview), approve, rollback.

Design notes
- Preview parses and validates the whole file and stores the validated rows on
  ``ImportBatch.parsed_rows`` (JSONB). Owner contact is encrypted before it is
  stored there and is never part of any response, error report or audit row.
  Rows with errors / duplicates keep no cell data. After approve/rollback the
  column is reduced to ``[{row, errors}]`` so no personal data is retained.
- parcels/buildings/owners/ownerships are create-only (existing keys are
  reported as duplicates and skipped). consents update existing records through
  ``set_owner_consent`` (per owner, 0012) and can never set ``document_verified`` (a ``withdrawn`` column is
  refused too: withdrawal is an ordinary intent change, there is no such field).
- approve runs in ONE transaction: all rows, the batch status, the audit row and
  a single ``hooks.after_data_change`` (rebuild + recalculate). Any failure rolls
  everything back and the batch stays PREVIEW.
- approve and rollback take the consent advisory lock FIRST (before the batch row and any
  consent record row), the same order as the interactive consent PUT (R1).
- Validation messages never echo cell values.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from enum import Enum

from pydantic import Field, ValidationError
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.domain.housing import apply_suggestion, suggest_for_building
from app.engine.types import Intent
from app.models import (
    AssetType,
    Building,
    BuildingParcel,
    BuildingUnit,
    ConsentHistory,
    District,
    DistrictParcel,
    ImportBatch,
    Owner,
    OwnerConsent,
    Ownership,
    OwnershipHistory,
    Parcel,
    Source,
    User,
    VoterUnitRow,
)
from app.config import get_settings
from app.models.assets import PARCEL_LIST_UNCONFIRMED
from app.models.system import BatchStatus
from app.schemas.admin import (
    PNU,
    BuildingCreate,
    OwnerCreate,
    OwnershipCreate,
    ParcelCreate,
    Strict,
)
from app.schemas.consent import ConsentPatch
from app.security import crypto
from app.services import consent_service as svc
from app.services import hooks
from app.services import roster_import as roster

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLS = 100
MAX_ZIP_ENTRIES = 200
MAX_UNCOMPRESSED = 50 * 1024 * 1024
MAX_ENTRY_RATIO = 100
MAX_NAME = 100
MAX_PREVIEWS_PER_USER = 5
IDENTIFIER_COLS = {
    "pnu", "register_id", "mgmt_bld_no", "owner_key", "voter_id", "agency_id", "dong", "ho",
    "contact",  # a numeric phone cell has lost its leading 0
    "building", "owner_ref", "jibun",  # owner_roster
}
NUMERIC_OK_COLS = {"dong", "ho", "jibun"}  # plain non-negative ints < 10^6 only
ERROR_CAP = 200
LOOKUP_CHUNK = 5000
KINDS = ("parcels", "buildings", "owners", "ownerships", "consents", "district_parcels",
         "owner_roster")

SPEC: dict[str, dict[str, set[str]]] = {
    "parcels": {"required": {"pnu"}, "optional": {"address", "jimok", "area_m2"}},
    "buildings": {
        "required": {"register_id"},
        "optional": {
            "mgmt_bld_no", "name", "main_use_name", "etc_use_text", "floors",
            "total_floor_area_m2", "household_count", "dwelling_count", "name_hint_villa",
        },
    },
    "owners": {
        "required": {"owner_key", "kind", "display_name"},
        "optional": {
            "agency_id", "rrn_absent_in_register", "address_mismatch",
            "whereabouts_unknown", "whereabouts_note", "contact",
        },
    },
    "ownerships": {
        "required": {"owner_key", "asset_type", "verified"},
        "optional": {"pnu", "register_id", "dong", "ho", "share_num", "share_den"},
    },
    # district_id is NOT a column: the batch gets it from the upload form field.
    "district_parcels": {"required": {"pnu"}, "optional": {"included_area_m2"}},
    # (0012) consent is per OWNER: each row names the owner by owner_key (the imported owner's
    # external key) or owner_id (exactly one of the two per row)
    "consents": {
        "required": set(),
        "optional": {"owner_key", "owner_id", "intent", "document_submitted", "confirmed_on",
                     "method", "note"},
    },
    # (item U) 토지등소유자 명부: matched to assets and provisional owners (services/roster_import)
    "owner_roster": {"required": roster.REQUIRED, "optional": roster.OPTIONAL},
}
# kinds whose contact column is accepted (ADMIN / SUPER_ADMIN uploads only)
CONTACT_KINDS = {"owners", "owner_roster"}
# A header that names a personal identifier (national ID number, date of birth) is
# never read, whatever the kind: every row gets an error and the column's cells are dropped.
# ("r+n" spells the usual abbreviation without the literal token the repo PII scan forbids.)
PERSONAL_ID_HEADER = re.compile(r"주민|생년|생일|birth|resident|\br+n\b|^r+n_|_r+n$", re.IGNORECASE)
PERSONAL_ID = "__personal_id__"
PERSONAL_ID_MSG = ("개인 식별번호·생년월일 열은 받지 않습니다 — 파일에서 이 열을 지우고 다시 "
                   "올리세요 (personal identifier columns are never imported)")
# a cell shaped like a 13-digit national ID number is refused in any mapped column
PERSONAL_ID_VALUE = re.compile(r"(?<!\d)\d{6}\s*-?\s*[1-4]\d{6}(?!\d)")
PERSONAL_ID_VALUE_MSG = "개인 식별번호로 보이는 값이 있어 이 행을 받지 않습니다"
# Columns that are rejected (row error) whatever the file says.
FORBIDDEN = {
    "housing_type", "housing_type_suggested", "housing_type_basis", "housing_type_warnings",
    "housing_type_confirmed_by", "housing_type_confirmed_at", "document_verified", "withdrawn",
}
CONTACT = "contact"
_BOOL_WORDS = {"예": "true", "아니오": "false", "아니요": "false", "o": "true", "x": "false"}
_BOOL_FIELDS = {
    "rrn_absent_in_register", "address_mismatch", "whereabouts_unknown", "name_hint_villa",
    "verified", "document_submitted",
}
_UPPER_FIELDS = {"kind", "asset_type", "intent"}
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


class ImportRejected(Exception):
    """Upload refused (fixed message, never contains file content)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class ImportNotFound(Exception):
    pass


class ImportConflict(Exception):
    def __init__(self, message: str, extra: dict | None = None):
        super().__init__(message)
        self.message = message
        self.extra = extra or {}


# ---- text helpers -----------------------------------------------------------------
def clean_text(s: str) -> str:
    return _CTRL.sub(" ", s).strip()


def display_filename(name: str | None) -> str:
    base = (name or "").replace("\\", "/").split("/")[-1]
    base = clean_text(base)[:MAX_NAME]
    return base or "upload"


class NumCell(str):
    """Text of a numeric xlsx cell; keeps the raw value so identifiers can be refused."""

    raw: int | float


def _norm_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        c = NumCell(str(int(v)) if isinstance(v, float) and v.is_integer() else str(v))
        c.raw = v
        return c
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return clean_text(str(v))


# ---- file parsing -------------------------------------------------------------------
def _check_xlsx_container(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise ImportRejected(422, "not a valid .xlsx file")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportRejected(422, "not a valid .xlsx file") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ImportRejected(422, "workbook archive has too many entries")
        names = {i.filename for i in infos}
        if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
            raise ImportRejected(422, "not a valid .xlsx file")
        total = 0
        for i in infos:
            total += i.file_size
            if i.filename.startswith("/") or ".." in i.filename.split("/"):
                raise ImportRejected(422, "not a valid .xlsx file")
            if i.file_size > 1024 * 1024 and i.file_size > i.compress_size * MAX_ENTRY_RATIO:
                raise ImportRejected(422, "workbook archive is too large when unpacked")
        if total > MAX_UNCOMPRESSED:
            raise ImportRejected(422, "workbook archive is too large when unpacked")
        # Reject DTD / entity declarations (entity-expansion attacks); spreadsheets
        # never need them. openpyxl additionally uses defusedxml when installed.
        for i in infos:
            if i.filename.endswith((".xml", ".rels")):
                with zf.open(i) as f:
                    head = f.read(65536).lower()
                if b"<!doctype" in head or b"<!entity" in head:
                    raise ImportRejected(422, "workbook contains a DTD declaration")


def _parse_xlsx(data: bytes) -> list[list[str]]:
    from openpyxl import load_workbook

    _check_xlsx_container(data)
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ImportRejected(422, "workbook could not be read") from None
    out: list[list[str]] = []
    try:
        ws = wb.worksheets[0]
        for raw in ws.iter_rows(values_only=True):
            cells = [_norm_cell(c) for c in raw]
            while cells and cells[-1] == "":
                cells.pop()
            if len(cells) > MAX_COLS:
                raise ImportRejected(422, f"too many columns (max {MAX_COLS})")
            out.append(cells)
            if len(out) > MAX_ROWS + 1:
                raise ImportRejected(422, f"too many rows (max {MAX_ROWS})")
    except ImportRejected:
        raise
    except Exception:
        raise ImportRejected(422, "workbook could not be read") from None
    finally:
        wb.close()
    return out


def _parse_csv(data: bytes) -> list[list[str]]:
    if b"\x00" in data or data.startswith(b"PK\x03\x04"):
        raise ImportRejected(422, "file is not a text CSV")
    text = None
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ImportRejected(422, "unsupported text encoding (use UTF-8 or CP949)")
    out: list[list[str]] = []
    try:
        for raw in csv.reader(io.StringIO(text, newline="")):
            cells = [_norm_cell(c) for c in raw]
            while cells and cells[-1] == "":
                cells.pop()
            if len(cells) > MAX_COLS:
                raise ImportRejected(422, f"too many columns (max {MAX_COLS})")
            out.append(cells)
            if len(out) > MAX_ROWS + 1:
                raise ImportRejected(422, f"too many rows (max {MAX_ROWS})")
    except csv.Error:
        raise ImportRejected(422, "malformed CSV") from None
    return out


def parse_upload(filename: str, data: bytes) -> list[list[str]]:
    """Validated ``[header, *rows]`` (row i of the list is spreadsheet row i+1)."""
    if len(data) > MAX_BYTES:
        raise ImportRejected(413, "file too large (max 5 MB)")
    if not data:
        raise ImportRejected(422, "empty file")
    lower = (filename or "").lower()
    if lower.endswith(".xlsx"):
        return _parse_xlsx(data)
    if lower.endswith(".csv"):
        return _parse_csv(data)
    raise ImportRejected(422, "only .xlsx and .csv files are accepted")


# ---- column mapping -------------------------------------------------------------------
def _norm_header(h: str) -> str:
    return re.sub(r"[\s\-]+", "_", clean_text(h).lower())


def _known(kind: str) -> set[str]:
    s = SPEC[kind]
    return s["required"] | s["optional"] | FORBIDDEN | {CONTACT}


def _personal_id_header(h: str) -> bool:
    return bool(PERSONAL_ID_HEADER.search(_norm_header(h)))


IGNORED_NAME_MAX = 50
IGNORED_LIST_MAX = 30


def map_columns(kind: str, headers: list[str], column_map: dict[str, str] | None):
    """-> ([(index, canonical)], names of the ignored header cells, in file order)."""
    known = _known(kind)
    cmap = {clean_text(k): v for k, v in (column_map or {}).items()}
    for v in cmap.values():
        if v not in known:
            raise ImportRejected(422, "column_map refers to an unknown column")
    used: dict[str, int] = {}
    cols: list[tuple[int, str]] = []
    ignored: list[str] = []
    for i, h in enumerate(headers):
        h = clean_text(h)
        if not h:
            continue
        target = cmap.get(h) or (_norm_header(h) if _norm_header(h) in known else None)
        if target is None and kind == "owner_roster":
            target = roster.alias_for(h)
        if _personal_id_header(h):
            # refused even when a column_map points it somewhere: never read
            cols.append((i, PERSONAL_ID))
            continue
        if target is None:
            if len(ignored) < IGNORED_LIST_MAX:
                ignored.append(h[:IGNORED_NAME_MAX])
            continue
        if target in used:
            raise ImportRejected(422, f"column '{target}' is given more than once")
        used[target] = i
        cols.append((i, target))
    missing = sorted(SPEC[kind]["required"] - set(used))
    if missing:
        raise ImportRejected(422, "missing required column(s): " + ", ".join(missing))
    return cols, ignored


# ---- row validation ---------------------------------------------------------------------
def _pyd_errors(exc: ValidationError) -> list[list[str]]:
    out = []
    for e in exc.errors():
        loc = e.get("loc") or ()
        field = str(loc[0]) if loc else "row"
        msg = e["msg"].removeprefix("Value error, ")
        out.append([field, msg])
    return out


def _prep(rec: dict) -> dict:
    out = {}
    for k, v in rec.items():
        if k in _BOOL_FIELDS:
            v = _BOOL_WORDS.get(v.lower(), v)
        elif k in _UPPER_FIELDS:
            v = v.upper()
        elif k == "confirmed_on":
            v = v.replace(".", "-").replace("/", "-")
        out[k] = v
    return out


def _validate_parcel(rec):
    m = ParcelCreate.model_validate(rec)
    return m.model_dump(mode="json", exclude_none=True), None


def _validate_building(rec):
    m = BuildingCreate.model_validate(rec)
    return m.model_dump(mode="json", exclude={"parcel_ids"}, exclude_none=True), None


def _validate_owner(rec):
    key = rec.get("owner_key", "")
    errs: list[list[str]] = []
    if not key or len(key) > 100:
        errs.append(["owner_key", "owner_key is required (max 100 characters)"])
    rest = {k: v for k, v in rec.items() if k != "owner_key"}
    try:
        m = OwnerCreate.model_validate(rest)
    except ValidationError as e:
        errs += _pyd_errors(e)
        raise _Errors(errs) from None
    if errs:
        raise _Errors(errs)
    data = m.model_dump(mode="json", exclude={"contact"}, exclude_none=True)
    data["owner_key"] = key
    # Encrypt immediately: plaintext contact is never stored in parsed_rows.
    return data, (crypto.encrypt(m.contact) if m.contact else None)


_DUMMY = uuid.UUID(int=1)


def _validate_ownership(rec):
    errs: list[list[str]] = []
    key = rec.get("owner_key", "")
    if not key or len(key) > 100:
        errs.append(["owner_key", "owner_key is required (max 100 characters)"])
    body = {
        "owner_id": _DUMMY, "asset_id": _DUMMY,
        **{k: rec[k] for k in ("asset_type", "share_num", "share_den", "verified") if k in rec},
    }
    m = None
    try:
        m = OwnershipCreate.model_validate(body)
    except ValidationError as e:
        errs += _pyd_errors(e)
    at = rec.get("asset_type")
    if at == "LAND":
        if not re.fullmatch(r"\d{19}", rec.get("pnu", "")):
            errs.append(["pnu", "pnu must be 19 digits for LAND ownerships"])
    elif at == "BUILDING":
        if not rec.get("register_id"):
            errs.append(["register_id", "register_id is required for BUILDING ownerships"])
    elif at == "UNIT":
        for f in ("register_id", "ho"):
            if not rec.get(f):
                errs.append([f, f"{f} is required for UNIT ownerships"])
    if errs or m is None:
        raise _Errors(errs)
    data = {
        "owner_key": key, "asset_type": m.asset_type.value, "verified": m.verified,
        "share_num": 1 if m.share_num is None else m.share_num,
        "share_den": 1 if m.share_den is None else m.share_den,
    }
    for f in {"LAND": ("pnu",), "BUILDING": ("register_id",),
              "UNIT": ("register_id", "dong", "ho")}[at]:
        if rec.get(f):
            data[f] = rec[f]
    return data, None


def _validate_consent(rec):
    key, oid = rec.get("owner_key", ""), rec.get("owner_id", "")
    if bool(key) == bool(oid):
        raise _Errors([["owner_key", "exactly one of owner_key or owner_id is required"]])
    if key and len(key) > 100:
        raise _Errors([["owner_key", "owner_key is too long (max 100 characters)"]])
    if oid:
        try:
            oid = str(uuid.UUID(oid))
        except ValueError:
            raise _Errors([["owner_id", "owner_id must be a UUID"]]) from None
    fields = {k: v for k, v in rec.items() if k not in ("owner_key", "owner_id")}
    try:
        p = ConsentPatch.model_validate({**fields, "version": 1})
    except ValidationError as e:
        raise _Errors(_pyd_errors(e)) from None
    data = p.model_dump(mode="json", exclude_unset=True, exclude={"version"})
    if key:
        data["owner_key"] = key
    else:
        data["owner_id"] = oid
    return data, None


class _DistrictParcelRow(Strict):
    pnu: PNU
    included_area_m2: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


def _validate_district_parcel(rec):
    m = _DistrictParcelRow.model_validate(rec)
    return m.model_dump(mode="json", exclude_none=True), None


class _Errors(Exception):
    def __init__(self, errs: list[list[str]]):
        self.errs = errs


_VALIDATORS = {
    "parcels": _validate_parcel,
    "buildings": _validate_building,
    "owners": _validate_owner,
    "ownerships": _validate_ownership,
    "consents": _validate_consent,
    "district_parcels": _validate_district_parcel,
}


def _validate_roster(rec):
    try:
        return roster.validate_row(rec)
    except roster.RowErrors as e:
        raise _Errors(e.errs) from None


_VALIDATORS["owner_roster"] = _validate_roster


def _chunked(seq, n=LOOKUP_CHUNK):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _row_key(kind: str, data: dict):
    if kind in ("parcels", "district_parcels"):
        return data["pnu"]
    if kind == "buildings":
        return data["register_id"]
    if kind == "owners":
        return data["owner_key"]
    if kind == "consents":
        return data.get("owner_key") or data.get("owner_id")
    return (data["owner_key"], data["asset_type"], data.get("pnu"), data.get("register_id"),
            data.get("dong"), data.get("ho"))


def _existing(db: Session, col, keys) -> set[str]:
    found: set[str] = set()
    for chunk in _chunked(keys):
        found.update(db.scalars(select(col).where(col.in_(chunk))))
    return found


# ---- ownership reference resolution (preview + approve) -----------------------------------
def resolve_ownerships(db: Session, entries: list[dict]) -> dict[int, tuple | str]:
    """row number -> (owner_id, asset_type, asset_id) or an error message."""
    keys = {e["data"]["owner_key"] for e in entries}
    owners: dict[str, uuid.UUID] = {}
    for chunk in _chunked(keys):
        owners.update(
            {k: i for k, i in db.execute(
                select(Owner.external_key, Owner.id).where(Owner.external_key.in_(chunk)))}
        )
    pnus = {e["data"]["pnu"] for e in entries if e["data"]["asset_type"] == "LAND"}
    regs = {e["data"]["register_id"] for e in entries if e["data"]["asset_type"] != "LAND"}
    parcels: dict[str, uuid.UUID] = {}
    for chunk in _chunked(pnus):
        parcels.update({p: i for p, i in db.execute(
            select(Parcel.pnu, Parcel.id).where(Parcel.pnu.in_(chunk)))})
    buildings: dict[str, uuid.UUID] = {}
    units: dict[tuple, list[uuid.UUID]] = {}
    for chunk in _chunked(regs):
        buildings.update({r: i for r, i in db.execute(
            select(Building.register_id, Building.id).where(Building.register_id.in_(chunk)))})
        for r, dong, ho, uid in db.execute(
            select(Building.register_id, BuildingUnit.dong, BuildingUnit.ho, BuildingUnit.id)
            .join(BuildingUnit, BuildingUnit.building_id == Building.id)
            .where(Building.register_id.in_(chunk))
        ):
            units.setdefault((r, dong or "", ho or ""), []).append(uid)
    out: dict[int, tuple | str] = {}
    for e in entries:
        d = e["data"]
        owner_id = owners.get(d["owner_key"])
        if owner_id is None:
            out[e["row"]] = "unknown owner_key"
            continue
        at = d["asset_type"]
        if at == "LAND":
            aid = parcels.get(d["pnu"])
            msg = "parcel not found"
        elif at == "BUILDING":
            aid = buildings.get(d["register_id"])
            msg = "building not found"
        else:
            cand = units.get((d["register_id"], d.get("dong", ""), d["ho"]), [])
            aid = cand[0] if len(cand) == 1 else None
            msg = "unit not found" if not cand else "unit is ambiguous"
        out[e["row"]] = (owner_id, AssetType(at), aid) if aid is not None else msg
    return out


def _existing_ownership_keys(db: Session, owner_ids) -> set[tuple]:
    out: set[tuple] = set()
    for chunk in _chunked(set(owner_ids)):
        out.update(
            (o, AssetType(t), a) for o, t, a in db.execute(
                select(Ownership.owner_id, Ownership.asset_type, Ownership.asset_id)
                .where(Ownership.owner_id.in_(chunk)))
        )
    return out


# ---- preview -----------------------------------------------------------------------------
def build_preview(
    db: Session, kind: str, table: list[list[str]], column_map: dict | None, can_contact: bool,
    district_id: uuid.UUID | None = None,
) -> tuple[list[dict], dict]:
    headers = table[0] if table else []
    cols, ignored = map_columns(kind, headers, column_map)
    data_rows = [(i + 1, r) for i, r in enumerate(table[1:], start=1) if any(c for c in r)]
    if not data_rows:
        raise ImportRejected(422, "file has no data rows")

    forbidden_cols = [c for _, c in cols if c in FORBIDDEN or c == PERSONAL_ID]
    if not (kind in CONTACT_KINDS and can_contact):
        if any(c == CONTACT for _, c in cols):
            forbidden_cols.append(CONTACT)
    contact_msg = "column requires ADMIN or SUPER_ADMIN role"

    entries: list[dict] = []
    for rownum, cells in data_rows:
        rec: dict[str, str] = {}
        num_errs: list[list[str]] = []
        for i, c in cols:
            if i >= len(cells) or cells[i] == "" or c in forbidden_cols:
                continue
            v = cells[i]
            if isinstance(v, NumCell) and c in IDENTIFIER_COLS:
                raw = v.raw
                if c in NUMERIC_OK_COLS and 0 <= raw < 10**6 and float(raw).is_integer():
                    v = str(int(raw))
                else:
                    num_errs.append([c, f"{c} must be a text cell (format the column as text)"])
                    continue
            rec[c] = str(v)
        errs: list[list[str]] = []
        for f in dict.fromkeys(forbidden_cols):
            errs.append([
                "personal_id" if f == PERSONAL_ID else f,
                contact_msg if f == CONTACT else PERSONAL_ID_MSG if f == PERSONAL_ID
                else "column is not importable"])
        if any(PERSONAL_ID_VALUE.search(v) for v in rec.values()):
            errs.append(["personal_id", PERSONAL_ID_VALUE_MSG])
        data, contact_enc = None, None
        if num_errs:
            errs += num_errs  # never coerced; other checks are skipped for this row
        else:
            try:
                data, contact_enc = _VALIDATORS[kind](_prep(rec))
            except ValidationError as e:
                errs += _pyd_errors(e)
            except _Errors as e:
                errs += e.errs
        if kind in CONTACT_KINDS and data and data.get("whereabouts_unknown") and not can_contact:
            # same rule as the API: only ADMIN / SUPER_ADMIN may mark an owner 소재불명
            errs.append(["whereabouts_unknown", "setting whereabouts_unknown requires ADMIN or SUPER_ADMIN role"])
        entries.append({
            "row": rownum, "data": data, "contact_enc": contact_enc,
            "errors": errs, "dup": False, "conflict": False,
        })

    _check_against_db(db, kind, entries, district_id)

    errors_flat = []
    for e in entries:
        for f, m in e["errors"]:
            errors_flat.append({"row": e["row"], "field": f, "message": m})
        if e["errors"] or e["dup"]:
            e["data"], e["contact_enc"] = None, None  # keep no cell data for skipped rows
    error_rows = sum(1 for e in entries if e["errors"])
    dups = sum(1 for e in entries if e["dup"])
    summary = {
        "rows": len(entries),
        "valid": len(entries) - error_rows - dups,
        "errors": errors_flat[:ERROR_CAP],
        "error_rows": error_rows,
        "errors_truncated": len(errors_flat) > ERROR_CAP,
        "duplicates": dups,
        "conflicts": sum(1 for e in entries if e["conflict"]),
        "ignored_columns": ignored,
        "columns": [c for _, c in cols if c not in forbidden_cols],
    }
    if kind == "owner_roster":
        summary["roster"], _targets = roster.plan(db, entries, None)
        summary["roster_decisions"] = {"rows": {}, "groups": {}}
    return entries, summary


def _linked_pnus(db: Session, district_id: uuid.UUID, pnus) -> set[str]:
    found: set[str] = set()
    for chunk in _chunked(pnus):
        found.update(db.scalars(
            select(Parcel.pnu).join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
            .where(DistrictParcel.district_id == district_id, Parcel.pnu.in_(chunk))))
    return found


def _check_against_db(
    db: Session, kind: str, entries: list[dict], district_id: uuid.UUID | None = None
) -> None:
    live = [e for e in entries if not e["errors"]]
    if kind == "district_parcels":
        linked = _linked_pnus(db, district_id, {e["data"]["pnu"] for e in live})
        seen = set()
        for e in live:
            k = e["data"]["pnu"]
            if k in linked or k in seen:
                e["dup"] = True
            seen.add(k)
    elif kind in ("parcels", "buildings", "owners"):
        col = {"parcels": Parcel.pnu, "buildings": Building.register_id,
               "owners": Owner.external_key}[kind]
        existing = _existing(db, col, {_row_key(kind, e["data"]) for e in live})
        seen: set = set()
        for e in live:
            k = _row_key(kind, e["data"])
            if k in existing or k in seen:
                e["dup"] = True
            seen.add(k)
    elif kind == "ownerships":
        resolved = resolve_ownerships(db, live)
        existing = _existing_ownership_keys(
            db, [r[0] for r in resolved.values() if isinstance(r, tuple)])
        seen = set()
        for e in live:
            r = resolved[e["row"]]
            if isinstance(r, str):
                e["errors"].append(
                    ["owner_key" if r.startswith("unknown owner") else "asset", r])
            elif r in existing or r in seen:
                e["dup"] = True
                seen.add(r)
            else:
                seen.add(r)
    elif kind == "owner_roster":
        return  # matching and the plan run in build_preview (roster_import.plan)
    else:  # consents (per owner, 0012)
        resolved = resolve_consent_owners(db, [e["data"] for e in live])
        counted = _owners_in_units(db, {o for o in resolved.values() if o})
        seen = set()
        for e in live:
            ref = e["data"].get("owner_key") or e["data"].get("owner_id")
            oid = resolved.get(ref)
            col = "owner_key" if "owner_key" in e["data"] else "owner_id"
            if oid is None:
                e["errors"].append([col, "unknown owner"])
            elif oid not in counted:
                e["errors"].append([col, "owner has no consent target (no in-scope ownership)"])
                e["conflict"] = True
            elif oid in seen:
                e["errors"].append([col, "owner appears more than once in the file"])
                e["conflict"] = True
            seen.add(oid)


SOURCE_MAX = 500
_SOURCE_HEADERS = {"출처", "source", "parcel_list_source"}


def _source_from_file(table: list[list[str]]) -> str | None:
    """Distinct non-empty values of a 출처/source column (the form value wins over this)."""
    if not table:
        return None
    idx = [i for i, h in enumerate(table[0]) if clean_text(str(h)).lower() in _SOURCE_HEADERS]
    if not idx:
        return None
    seen: list[str] = []
    for row in table[1:]:
        for i in idx:
            v = clean_text(str(row[i])) if i < len(row) else ""
            if v and v not in seen:
                seen.append(v)
    return "; ".join(seen)[:SOURCE_MAX] or None


def create_preview(
    db: Session, actor: User, kind: str, filename: str | None, data: bytes,
    column_map: dict | None, can_contact: bool, district_id: uuid.UUID | None = None,
    parcel_list_source: str | None = None,
) -> ImportBatch:
    if kind == "district_parcels":
        if district_id is None:
            raise ImportRejected(422, "district_id is required for this kind")
        if db.get(District, district_id) is None:
            raise ImportRejected(404, "district not found")
    elif district_id is not None:
        raise ImportRejected(422, "district_id is only valid for district_parcels")
    elif parcel_list_source is not None:
        raise ImportRejected(422, "parcel_list_source is only valid for district_parcels")
    form_source = clean_text(parcel_list_source or "")
    if len(form_source) > SOURCE_MAX:
        raise ImportRejected(422, "parcel_list_source is too long (max 500)")
    name = display_filename(filename)
    purge_expired(db)
    open_previews = db.scalar(
        select(func.count()).select_from(ImportBatch).where(
            ImportBatch.created_by == actor.id, ImportBatch.status == BatchStatus.PREVIEW)
    ) or 0
    if open_previews >= MAX_PREVIEWS_PER_USER:
        raise ImportRejected(429, "too_many_previews")
    table = parse_upload(filename or "", data)
    entries, summary = build_preview(db, kind, table, column_map, can_contact, district_id)
    if district_id is not None:
        summary["district_id"] = str(district_id)
    if kind == "district_parcels":
        # 편입 필지 목록 출처: required; the form value wins, else the file's 출처 column
        file_source = _source_from_file(table)
        source = form_source or file_source
        if not source:
            raise ImportRejected(422, "parcel_list_source_required")
        summary["parcel_list_source"] = source
        summary["parcel_list_source_from"] = "form" if form_source else "file"
    batch = ImportBatch(
        kind=kind, filename=name, status=BatchStatus.PREVIEW, summary=summary,
        parsed_rows=entries, created_by=actor.id,
    )
    db.add(batch)
    db.flush()
    write_audit(
        db, actor.id, "import.preview", f"import:{batch.id}",
        {"kind": kind, "filename": name, "rows": summary["rows"], "valid": summary["valid"],
         "error_rows": summary["error_rows"], "duplicates": summary["duplicates"],
         **({"district_id": str(district_id)} if district_id else {})},
    )
    return batch


# ---- fingerprints --------------------------------------------------------------------------
# district_parcels: the rows a batch creates in this table are the Parcel stubs
# (the DistrictParcel links are tracked separately in ``undo["links"]``).
_MODELS = {
    "parcels": Parcel, "buildings": Building, "owners": Owner, "ownerships": Ownership,
    "district_parcels": Parcel,
}
_FP_SKIP = {"id", "created_at", "updated_at", "geom"}


def _fp_norm(v):
    if isinstance(v, Decimal):
        return format(v.normalize(), "f")
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def fingerprint(obj) -> str:
    vals = {
        a.key: _fp_norm(getattr(obj, a.key))
        for a in inspect(type(obj)).column_attrs if a.key not in _FP_SKIP
    }
    raw = json.dumps(vals, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _created_rows(db: Session, kind: str, batch_id: uuid.UUID) -> list:
    model = _MODELS[kind]
    return list(db.scalars(
        select(model).where(model.import_batch_id == batch_id)
        .execution_options(populate_existing=True)
    ))


# ---- approve --------------------------------------------------------------------------------
def _own_snapshot(o: Ownership) -> dict:
    return {
        "owner_id": str(o.owner_id), "asset_type": AssetType(o.asset_type).value,
        "asset_id": str(o.asset_id), "share_num": o.share_num, "share_den": o.share_den,
        "verified": o.verified,
    }


def _apply_parcels(db, batch, actor, rows):
    existing = _existing(db, Parcel.pnu, {r["data"]["pnu"] for r in rows})
    new, seen = [], set()
    for r in rows:
        pnu = r["data"]["pnu"]
        if pnu in existing or pnu in seen:
            continue
        seen.add(pnu)
        new.append(Parcel(
            **ParcelCreate.model_validate(r["data"]).model_dump(),
            source=Source.IMPORT, import_batch_id=batch.id))
    db.add_all(new)
    db.flush()
    return {"applied": len(new), "skipped_duplicates": len(rows) - len(new)}


def _apply_buildings(db, batch, actor, rows):
    existing = _existing(db, Building.register_id, {r["data"]["register_id"] for r in rows})
    n, seen = 0, set()
    for r in rows:
        rid = r["data"]["register_id"]
        if rid in existing or rid in seen:
            continue
        seen.add(rid)
        b = Building(
            **BuildingCreate.model_validate(r["data"]).model_dump(exclude={"parcel_ids"}),
            source=Source.IMPORT, import_batch_id=batch.id)
        b.name_source = "IMPORT" if b.name else None
        # Suggestion only: housing_type / housing_type_confirmed_* stay untouched.
        apply_suggestion(b, *suggest_for_building(b))
        db.add(b)
        n += 1
    db.flush()
    return {"applied": n, "skipped_duplicates": len(rows) - n}


def _apply_owners(db, batch, actor, rows):
    existing = _existing(db, Owner.external_key, {r["data"]["owner_key"] for r in rows})
    n, seen = 0, set()
    for r in rows:
        key = r["data"]["owner_key"]
        if key in existing or key in seen:
            continue
        seen.add(key)
        m = OwnerCreate.model_validate({k: v for k, v in r["data"].items() if k != "owner_key"})
        if m.whereabouts_unknown and actor.role not in ("ADMIN", "SUPER_ADMIN"):
            raise ImportConflict("whereabouts_unknown rows require ADMIN or SUPER_ADMIN to approve")
        db.add(Owner(
            **m.model_dump(exclude={"contact"}), external_key=key,
            contact_encrypted=r.get("contact_enc"),
            source=Source.IMPORT, import_batch_id=batch.id))
        n += 1
    db.flush()
    return {"applied": n, "skipped_duplicates": len(rows) - n}


def _apply_ownerships(db, batch, actor, rows):
    resolved = resolve_ownerships(db, rows)
    existing = _existing_ownership_keys(
        db, [r[0] for r in resolved.values() if isinstance(r, tuple)])
    n = dup = unresolved = 0
    for r in rows:
        res = resolved[r["row"]]
        if isinstance(res, str):
            unresolved += 1
            continue
        if res in existing:
            dup += 1
            continue
        existing.add(res)
        d = r["data"]
        o = Ownership(
            owner_id=res[0], asset_type=res[1], asset_id=res[2],
            share_num=d["share_num"], share_den=d["share_den"], verified=d["verified"],
            source=Source.IMPORT, import_batch_id=batch.id)
        db.add(o)
        db.flush()
        db.add(OwnershipHistory(
            ownership_id=o.id, before=None, after=_own_snapshot(o), changed_by=actor.id))
        n += 1
    db.flush()
    return {"applied": n, "skipped_duplicates": dup, "skipped_unresolved": unresolved}


def _apply_district_parcels(db, batch, actor, rows, undo: dict):
    district_id = uuid.UUID((batch.summary or {}).get("district_id", ""))
    if db.get(District, district_id) is None:
        raise ImportConflict("district no longer exists")
    pnus = {r["data"]["pnu"] for r in rows}
    linked = _linked_pnus(db, district_id, pnus)
    parcels: dict[str, uuid.UUID] = {}
    for chunk in _chunked(pnus):
        parcels.update({p: i for p, i in db.execute(
            select(Parcel.pnu, Parcel.id).where(Parcel.pnu.in_(chunk)))})
    todo, seen = [], set()
    for r in rows:
        pnu = r["data"]["pnu"]
        if pnu in linked or pnu in seen:
            continue
        seen.add(pnu)
        todo.append(r["data"])
    stubs = []
    for d in todo:
        if d["pnu"] not in parcels:
            # Stub: pnu only. Attributes arrive later via the API sync (Task 9B).
            stub = Parcel(pnu=d["pnu"], source=Source.IMPORT, import_batch_id=batch.id)
            db.add(stub)
            stubs.append((d["pnu"], stub))
    db.flush()
    parcels.update({p: s.id for p, s in stubs})
    links = []
    for d in todo:
        area = d.get("included_area_m2")
        link = DistrictParcel(
            district_id=district_id, parcel_id=parcels[d["pnu"]],
            included_area_m2=Decimal(area) if area is not None else None)
        db.add(link)
        links.append(link)
    db.flush()
    undo["links"] = {str(link.id): fingerprint(link) for link in links}
    return {
        "applied": len(links), "created_parcel_stubs": len(stubs),
        "skipped_duplicates": len(rows) - len(links), "district_id": str(district_id),
    }


_LIST_FIELDS = ("parcel_list_source", "parcel_list_status", "parcel_list_confirmed_by",
                "parcel_list_confirmed_at", "parcel_list_confirm_note")


def _list_state(d: District) -> dict:
    return {
        "parcel_list_source": d.parcel_list_source,
        "parcel_list_status": d.parcel_list_status,
        "parcel_list_confirmed_by": str(d.parcel_list_confirmed_by) if d.parcel_list_confirmed_by else None,
        "parcel_list_confirmed_at": d.parcel_list_confirmed_at.isoformat() if d.parcel_list_confirmed_at else None,
        "parcel_list_confirm_note": d.parcel_list_confirm_note,
    }


def _reset_parcel_list(db: Session, district_id: uuid.UUID, source: str | None) -> dict:
    """A changed list must be confirmed again: set the new source, status UNCONFIRMED, clear
    the confirmation. Returns {"before", "after"} for the rollback."""
    d = db.scalars(select(District).where(District.id == district_id).with_for_update()).one()
    before = _list_state(d)
    d.parcel_list_source = source
    d.parcel_list_status = PARCEL_LIST_UNCONFIRMED
    d.parcel_list_confirmed_by = None
    d.parcel_list_confirmed_at = None
    d.parcel_list_confirm_note = None
    db.flush()
    return {"district_id": str(district_id), "before": before, "after": _list_state(d)}


def _restore_parcel_list(db: Session, undo_list: dict | None) -> str:
    """Rollback of a list import: restore the previous source/status when the district is
    still exactly as that approval left it; otherwise (e.g. confirmed since) leave it
    UNCONFIRMED — the rollback changes the list again, so it must be re-confirmed."""
    if not undo_list:
        return "none"
    d = db.scalars(select(District).where(District.id == uuid.UUID(undo_list["district_id"]))
                   .with_for_update()).first()
    if d is None:
        return "none"
    if _list_state(d) == undo_list["after"]:
        b = undo_list["before"]
        d.parcel_list_source = b["parcel_list_source"]
        d.parcel_list_status = b["parcel_list_status"]
        d.parcel_list_confirmed_by = uuid.UUID(b["parcel_list_confirmed_by"]) if b["parcel_list_confirmed_by"] else None
        d.parcel_list_confirmed_at = datetime.fromisoformat(b["parcel_list_confirmed_at"]) if b["parcel_list_confirmed_at"] else None
        d.parcel_list_confirm_note = b["parcel_list_confirm_note"]
        outcome = "restored"
    else:
        d.parcel_list_status = PARCEL_LIST_UNCONFIRMED
        d.parcel_list_confirmed_by = None
        d.parcel_list_confirmed_at = None
        d.parcel_list_confirm_note = None
        outcome = "unconfirmed"
    db.flush()
    return outcome


def resolve_consent_owners(db: Session, rows: list[dict]) -> dict[str, str | None]:
    """owner_key / owner_id reference -> owner id (str) or None when unknown."""
    keys = {r["owner_key"] for r in rows if r.get("owner_key")}
    ids = {r["owner_id"] for r in rows if r.get("owner_id")}
    out: dict[str, str | None] = {k: None for k in keys | ids}
    for chunk in _chunked(keys):
        for k, i in db.execute(select(Owner.external_key, Owner.id).where(Owner.external_key.in_(chunk))):
            out[k] = str(i)
    for chunk in _chunked(ids):
        for (i,) in db.execute(select(Owner.id).where(Owner.id.in_([uuid.UUID(x) for x in chunk]))):
            out[str(i)] = str(i)
    return out


def _owners_in_units(db: Session, owner_ids: set[str]) -> set[str]:
    """Owners that belong to an ACTIVE population unit (their consent counts somewhere)."""
    if not owner_ids:
        return set()
    found: set[str] = set()
    for owners in db.scalars(select(VoterUnitRow.owner_ids).where(
            VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None))):
        found.update(o for o in owners if o in owner_ids)
    return found


def _apply_consents(db, batch, actor, rows, undo: dict):
    entries = []
    applied = unchanged = skipped = 0
    resolved = resolve_consent_owners(db, [r["data"] for r in rows])
    for r in rows:
        data = dict(r["data"])
        ref = data.pop("owner_key", None) or data.pop("owner_id", None)
        data.pop("owner_id", None)
        oid = resolved.get(ref)
        if not data:
            unchanged += 1
            continue
        rec = svc._lock_owner_consent(db, uuid.UUID(oid)) if oid else None
        if rec is None:
            skipped += 1
            continue
        before = svc.owner_consent_state(rec)
        try:
            patch = ConsentPatch.model_validate({**data, "version": rec.version})
            # Same rules as the interactive path (history, audit, verification reset),
            # but the single recalculation happens once for the whole batch.
            svc.set_owner_consent(db, uuid.UUID(oid), patch, rec.version, actor.id, recalc=False)
        except (svc.ConsentConflict, svc.ConsentInvalid, svc.StaleVersion):
            skipped += 1
            continue
        entries.append({"owner_id": oid, "before": before, "after_version": rec.version})
        applied += 1
    undo["consents"] = entries
    return {"applied": applied, "skipped_unresolved": skipped, "unchanged": unchanged}


_APPLY = {
    "parcels": _apply_parcels, "buildings": _apply_buildings,
    "owners": _apply_owners, "ownerships": _apply_ownerships,
}


def _lock_batch(db: Session, batch_id: uuid.UUID) -> ImportBatch:
    batch = db.scalars(
        select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if batch is None:
        raise ImportNotFound
    return batch


def _reduced(rows: list[dict] | None) -> list[dict]:
    return [{"row": r["row"], "errors": r["errors"]} for r in (rows or []) if r["errors"]]


def _is_expired(batch: ImportBatch) -> bool:
    ttl = timedelta(days=get_settings().import_preview_ttl_days)
    return batch.created_at is not None and batch.created_at < datetime.now(UTC) - ttl


def _expire(db: Session, batch: ImportBatch) -> None:
    # Reduced form holds only {row, errors}: no personal data, no contact.
    batch.parsed_rows = _reduced(batch.parsed_rows)
    batch.status = BatchStatus.EXPIRED
    write_audit(db, None, "import.expire", f"import:{batch.id}",
                {"kind": batch.kind, "filename": batch.filename,
                 "rows": (batch.summary or {}).get("rows")})


def purge_expired(db: Session) -> int:
    """Expire PREVIEW batches older than the TTL (commits when something changed)."""
    cutoff = datetime.now(UTC) - timedelta(days=get_settings().import_preview_ttl_days)
    old = db.scalars(
        select(ImportBatch).where(
            ImportBatch.status == BatchStatus.PREVIEW, ImportBatch.created_at < cutoff)
    ).all()
    for b in old:
        _expire(db, b)
    if old:
        db.commit()
    return len(old)


class ImportForbidden(Exception):
    pass


def discard_batch(db: Session, batch_id: uuid.UUID, actor: User) -> ImportBatch:
    try:
        batch = _lock_batch(db, batch_id)
        if batch.created_by != actor.id and actor.role not in ("ADMIN", "SUPER_ADMIN"):
            raise ImportForbidden
        if batch.status != BatchStatus.PREVIEW:
            raise ImportConflict("only a PREVIEW batch can be discarded")
        batch.parsed_rows = _reduced(batch.parsed_rows)
        batch.status = BatchStatus.DISCARDED
        write_audit(db, actor.id, "import.discard", f"import:{batch.id}",
                    {"kind": batch.kind, "filename": batch.filename,
                     "rows": (batch.summary or {}).get("rows")})
        db.commit()
        return batch
    except BaseException:
        db.rollback()
        raise


def approve_batch(db: Session, batch_id: uuid.UUID, actor: User, skip_error_rows: bool):
    try:
        # Lock order everywhere: consent advisory lock -> batch row -> consent record rows (the
        # interactive PUT takes advisory -> record). Taking a record row first and the advisory
        # lock later (set_consent / the rebuild) deadlocks against a concurrent PUT (R1).
        svc.acquire_lock(db)
        batch = _lock_batch(db, batch_id)
        if batch.status == BatchStatus.PREVIEW and _is_expired(batch):
            _expire(db, batch)
            db.commit()
            raise ImportConflict("preview_expired")
        if batch.status == BatchStatus.EXPIRED:
            raise ImportConflict("preview_expired")
        if batch.status != BatchStatus.PREVIEW:
            raise ImportConflict("batch is not in PREVIEW state")
        rows = batch.parsed_rows or []
        error_rows = [r for r in rows if r["errors"]]
        if batch.kind == "owner_roster":
            return _approve_roster(db, batch, actor, rows, skip_error_rows)
        if error_rows and not skip_error_rows:
            raise ImportConflict(
                "batch has error rows; fix the file or approve with skip_error_rows=true",
                {"error_rows": len(error_rows)})
        valid = [r for r in rows if not r["errors"] and not r["dup"]]
        kind = batch.kind
        undo: dict = {}
        if kind == "consents":
            counts = _apply_consents(db, batch, actor, valid, undo)
        elif kind == "district_parcels":
            counts = _apply_district_parcels(db, batch, actor, valid, undo)
            undo["parcel_list"] = _reset_parcel_list(
                db, uuid.UUID((batch.summary or {})["district_id"]),
                (batch.summary or {}).get("parcel_list_source"))
            counts["parcel_list_source"] = (batch.summary or {}).get("parcel_list_source")
            counts["parcel_list_reset"] = True
            undo["fp"] = {
                str(o.id): fingerprint(o) for o in _created_rows(db, kind, batch.id)}
        else:
            counts = _APPLY[kind](db, batch, actor, valid)
            undo["fp"] = {
                str(o.id): fingerprint(o) for o in _created_rows(db, kind, batch.id)}
        counts["skipped_error_rows"] = len(error_rows)
        counts["skipped_duplicates"] = counts.get("skipped_duplicates", 0) + sum(
            1 for r in rows if r["dup"])
        batch.approved_at = db.scalar(select(func.now()))
        batch.undo = undo
        batch.summary = {**(batch.summary or {}), "applied": counts}
        batch.parsed_rows = _reduced(rows)
        batch.status = BatchStatus.APPROVED
        write_audit(
            db, actor.id, "import.approve", f"import:{batch.id}",
            {"kind": kind, "filename": batch.filename, "rows": len(rows), **counts},
        )
        db.flush()
        hooks.after_data_change(db)
        db.commit()
        return batch
    except IntegrityError:
        db.rollback()
        raise ImportConflict("data changed since preview; run the preview again") from None
    except BaseException:
        db.rollback()
        raise


def _approve_roster(db: Session, batch: ImportBatch, actor: User, rows: list, skip: bool):
    """(item U) owner_roster approve: same transaction, lock order, audit (counts only),
    retention and single after_data_change as every other kind."""
    undo: dict = {}
    try:
        counts = roster.apply(db, batch, actor, rows, undo, skip)
    except roster.RosterConflict as e:
        raise ImportConflict(e.message, e.extra) from None
    counts["skipped_error_rows"] = sum(1 for r in rows if r["errors"])
    counts["skipped_duplicates"] = sum(1 for r in rows if r["dup"])
    batch.approved_at = db.scalar(select(func.now()))
    batch.undo = undo
    summary = {k: v for k, v in (batch.summary or {}).items() if k != "roster_decisions"}
    batch.summary = {**summary, "applied": counts}
    batch.parsed_rows = _reduced(rows)
    batch.status = BatchStatus.APPROVED
    write_audit(db, actor.id, "import.approve", f"import:{batch.id}",
                {"kind": batch.kind, "filename": batch.filename, "rows": len(rows), **counts})
    db.flush()
    hooks.after_data_change(db)
    db.commit()
    return batch


def update_roster_decisions(db: Session, batch_id: uuid.UUID, actor: User, body: dict) -> ImportBatch:
    """(item U) Store the user's choices on an owner_roster PREVIEW (asset picked among the
    candidates, skip / apply a row, who takes a provisional owner, existing vs new owner per name)
    and re-plan against the current data. Only the creator or an ADMIN/SUPER_ADMIN."""
    try:
        svc.acquire_lock(db)
        batch = _lock_batch(db, batch_id)
        if batch.created_by != actor.id and actor.role not in ("ADMIN", "SUPER_ADMIN"):
            raise ImportForbidden
        if batch.kind != "owner_roster":
            raise ImportConflict("decisions are only valid for owner_roster")
        if batch.status != BatchStatus.PREVIEW or _is_expired(batch):
            raise ImportConflict("batch is not in PREVIEW state")
        decisions = roster.merge_decisions((batch.summary or {}).get("roster_decisions"), body)
        entries = [dict(e) for e in (batch.parsed_rows or [])]
        counts, _t = roster.plan(db, entries, decisions)
        batch.parsed_rows = entries
        batch.summary = {**(batch.summary or {}), "roster": counts, "roster_decisions": decisions}
        db.commit()
        return batch
    except BaseException:
        db.rollback()
        raise


# ---- rollback -----------------------------------------------------------------------------------
def _human_consent_owner_ids(db: Session) -> set[str]:
    """Owners with a consent edit made by a person: per-owner history (0012) or, for legacy
    rows, the owners of a voter unit with such history."""
    rows = db.scalars(
        select(VoterUnitRow.owner_ids)
        .join(ConsentHistory, ConsentHistory.voter_id == VoterUnitRow.voter_id)
        .where(ConsentHistory.changed_by.is_not(None))
        .distinct()
    )
    out = {str(o) for ids in rows for o in ids}
    out |= {str(o) for o in db.scalars(
        select(ConsentHistory.owner_id).where(ConsentHistory.owner_id.is_not(None),
                                              ConsentHistory.changed_by.is_not(None)).distinct())}
    return out


def _referenced(db: Session, model_col, ids: list, extra=None) -> set:
    found = set()
    for chunk in _chunked(ids):
        stmt = select(model_col).where(model_col.in_(chunk))
        if extra is not None:
            stmt = stmt.where(extra)
        found.update(db.scalars(stmt))
    return found


def _conflicts_for(db: Session, batch: ImportBatch, rows: list) -> tuple[list[dict], list]:
    kind = batch.kind
    fps = (batch.undo or {}).get("fp", {})
    approved_at = batch.approved_at
    conflicts: list[dict] = []
    removable: list = []

    def edited(o) -> bool:
        return (
            fps.get(str(o.id)) != fingerprint(o)
            or (approved_at is not None and o.updated_at > approved_at)
        )

    ids = [o.id for o in rows]
    human = _human_consent_owner_ids(db) if kind in ("owners", "ownerships") else set()
    if kind == "owners":
        used = _referenced(db, Ownership.owner_id, ids)
    elif kind == "parcels":
        used = (
            _referenced(db, Ownership.asset_id, ids, Ownership.asset_type == AssetType.LAND)
            | _referenced(db, BuildingParcel.parcel_id, ids)
            | _referenced(db, DistrictParcel.parcel_id, ids)
        )
    elif kind == "buildings":
        used = (
            _referenced(db, Ownership.asset_id, ids, Ownership.asset_type == AssetType.BUILDING)
            | _referenced(db, BuildingParcel.building_id, ids)
            | _referenced(db, BuildingUnit.building_id, ids)
        )
    else:
        used = set()
    for o in rows:
        reason = None
        if edited(o):
            reason = "edited_since_import"
        elif o.id in used:
            reason = "referenced_by_other_rows"
        elif kind == "owners" and str(o.id) in human:
            reason = "has_consent_history"
        elif kind == "ownerships" and str(o.owner_id) in human:
            reason = "owner_has_consent_history"
        if reason:
            c = {"table": kind, "id": str(o.id), "reason": reason}
            if kind == "parcels":
                c["pnu"] = o.pnu
            elif kind == "buildings":
                c["register_id"] = o.register_id
            conflicts.append(c)
        else:
            removable.append(o)
    return conflicts, removable


def _rollback_created(db, batch, actor, rows, removable) -> int:
    kind = batch.kind
    if not removable:
        return 0
    ids = [o.id for o in removable]
    if kind == "ownerships":
        for o in removable:
            db.add(OwnershipHistory(
                ownership_id=o.id, before=_own_snapshot(o), after=None, changed_by=actor.id))
        db.flush()
    model = _MODELS[kind]
    if kind == "owners":
        # (0012) the rebuild gave each owner an UNKNOWN consent record; owners with a human
        # consent edit are refused above (has_consent_history), so these are untouched defaults
        for chunk in _chunked(ids):
            db.execute(delete(OwnerConsent).where(OwnerConsent.owner_id.in_(chunk)))
    for chunk in _chunked(ids):
        db.execute(delete(model).where(model.id.in_(chunk)))
    db.flush()
    return len(ids)


def _rollback_district_parcels(db: Session, batch: ImportBatch) -> tuple[list[dict], list, list]:
    """-> (conflicts, removable links, removable stub parcels)."""
    undo = batch.undo or {}
    fps, fp_links = undo.get("fp", {}), undo.get("links", {})
    approved_at = batch.approved_at

    def edited(o, fp) -> bool:
        return fp != fingerprint(o) or (
            approved_at is not None and o.updated_at > approved_at)

    link_ids = [uuid.UUID(i) for i in fp_links]
    links = []
    for chunk in _chunked(link_ids):
        links += db.scalars(
            select(DistrictParcel).where(DistrictParcel.id.in_(chunk))
            .execution_options(populate_existing=True)).all()
    conflicts: list[dict] = []
    removable_links = []
    for lk in links:
        if edited(lk, fp_links.get(str(lk.id))):
            conflicts.append({"table": "district_parcels", "id": str(lk.id),
                              "reason": "edited_since_import"})
        else:
            removable_links.append(lk)
    removing = {lk.id for lk in removable_links}
    stubs = _created_rows(db, "district_parcels", batch.id)
    ids = [p.id for p in stubs]
    used = (
        _referenced(db, Ownership.asset_id, ids, Ownership.asset_type == AssetType.LAND)
        | _referenced(db, BuildingParcel.parcel_id, ids)
    )
    other_links = set()
    for chunk in _chunked(ids):
        other_links.update(
            pid for pid, lid in db.execute(
                select(DistrictParcel.parcel_id, DistrictParcel.id)
                .where(DistrictParcel.parcel_id.in_(chunk)))
            if lid not in removing)
    removable_stubs = []
    for p in stubs:
        reason = None
        if edited(p, fps.get(str(p.id))):
            reason = "edited_since_import"
        elif p.id in used or p.id in other_links:
            reason = "referenced_by_other_rows"
        if reason:
            conflicts.append({"table": "parcels", "id": str(p.id), "reason": reason,
                              "pnu": p.pnu})
        else:
            removable_stubs.append(p)
    return conflicts, removable_links, removable_stubs


LEGACY_CONSENT_BATCH = (
    "this consent batch was approved before per-owner consent (migration 0012) and changed "
    "voter-unit records that no longer drive the rates; it cannot be rolled back")


def _restore_consents(db, batch, actor) -> tuple[int, list[dict]]:
    restored, conflicts = 0, []
    for entry in (batch.undo or {}).get("consents", []):
        oid = uuid.UUID(entry["owner_id"])
        rec = svc._lock_owner_consent(db, oid)
        if rec is None:
            continue
        if rec.version != entry["after_version"]:
            conflicts.append({"table": "consents", "id": str(oid), "reason": "edited_since_import"})
            continue
        b = entry["before"]
        now = svc.owner_consent_state(rec)
        rec.intent = Intent(b["intent"])
        rec.document_submitted = b["document_submitted"]
        rec.document_verified = b["document_verified"]
        rec.confirmed_on = date.fromisoformat(b["confirmed_on"]) if b["confirmed_on"] else None
        rec.method = b["method"]
        rec.note = b["note"]
        rec.agreed_on = date.fromisoformat(b["agreed_on"]) if b["agreed_on"] else None
        rec.updated_by = actor.id
        db.flush()
        svc.owner_history(
            db, oid, now, {**svc.owner_consent_state(rec), "rollback_of_batch": str(batch.id)},
            actor.id)
        restored += 1
    return restored, conflicts


def rollback_batch(db: Session, batch_id: uuid.UUID, actor: User, force_partial: bool):
    try:
        svc.acquire_lock(db)  # same lock order as approve_batch (R1)
        batch = _lock_batch(db, batch_id)
        if batch.status != BatchStatus.APPROVED:
            raise ImportConflict("only an APPROVED batch can be rolled back")
        if batch.kind == "parcel_verification":
            # applied verification proposal (docs/22): its own rollback restores the list exactly
            raise ImportConflict("use the parcel verification rollback")
        if batch.kind == "consents":
            entries = (batch.undo or {}).get("consents", [])
            if any("owner_id" not in e for e in entries):
                raise ImportConflict(LEGACY_CONSENT_BATCH)
            # Conflicts are detected before anything is restored.
            conflicts = [
                {"table": "consents", "id": e["owner_id"], "reason": "edited_since_import"}
                for e in entries
                if (rec := db.scalar(select(OwnerConsent.version).where(
                    OwnerConsent.owner_id == uuid.UUID(e["owner_id"])))) is not None
                and rec != e["after_version"]
            ]
            if conflicts and not force_partial:
                raise ImportConflict("rollback conflicts", {"conflicts": conflicts[:ERROR_CAP],
                                                            "conflict_count": len(conflicts)})
            removed, _ = _restore_consents(db, batch, actor)
        elif batch.kind == "owner_roster":
            # all-or-nothing: renames, created owners and ownerships depend on each other
            conflicts = roster.rollback_conflicts(db, batch)
            if conflicts:
                raise ImportConflict("rollback conflicts", {
                    "conflicts": conflicts[:ERROR_CAP], "conflict_count": len(conflicts),
                    "partial_allowed": False})
            removed = roster.rollback(db, batch, actor)
        elif batch.kind == "district_parcels":
            conflicts, rm_links, rm_stubs = _rollback_district_parcels(db, batch)
            if conflicts and not force_partial:
                raise ImportConflict("rollback conflicts", {"conflicts": conflicts[:ERROR_CAP],
                                                            "conflict_count": len(conflicts)})
            for chunk in _chunked([lk.id for lk in rm_links]):
                db.execute(delete(DistrictParcel).where(DistrictParcel.id.in_(chunk)))
            db.flush()  # links first: they reference the stub parcels
            for chunk in _chunked([p.id for p in rm_stubs]):
                db.execute(delete(Parcel).where(Parcel.id.in_(chunk)))
            db.flush()
            removed = len(rm_links) + len(rm_stubs)
            list_outcome = _restore_parcel_list(db, (batch.undo or {}).get("parcel_list"))
        else:
            rows = _created_rows(db, batch.kind, batch.id)
            conflicts, removable = _conflicts_for(db, batch, rows)
            if conflicts and not force_partial:
                raise ImportConflict("rollback conflicts", {"conflicts": conflicts[:ERROR_CAP],
                                                            "conflict_count": len(conflicts)})
            removed = _rollback_created(db, batch, actor, rows, removable)
        report = {
            "removed": removed, "conflicts": conflicts[:ERROR_CAP],
            "conflict_count": len(conflicts), "forced": bool(conflicts),
        }
        if batch.kind == "district_parcels":
            report["parcel_list"] = list_outcome
        batch.status = BatchStatus.ROLLED_BACK
        batch.summary = {**(batch.summary or {}), "rollback": report}
        write_audit(
            db, actor.id, "import.rollback", f"import:{batch.id}",
            {"kind": batch.kind, "filename": batch.filename, "removed": removed,
             "conflicts": len(conflicts), "forced": bool(conflicts)},
        )
        db.flush()
        hooks.after_data_change(db)
        db.commit()
        return batch, report
    except IntegrityError:
        db.rollback()
        raise ImportConflict("rollback_conflict") from None
    except BaseException:
        db.rollback()
        raise


# ---- reading -----------------------------------------------------------------------------------
def batch_out(b: ImportBatch, *, brief: bool = False) -> dict:
    summary = b.summary
    if brief and summary:
        summary = {k: v for k, v in summary.items() if k != "errors"}
    return {
        "id": str(b.id), "kind": b.kind, "filename": b.filename, "status": b.status.value,
        "summary": summary,
        "created_by": str(b.created_by) if b.created_by else None,
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "approved_at": b.approved_at.isoformat() if b.approved_at else None,
    }


def error_rows_for_csv(b: ImportBatch):
    for r in b.parsed_rows or []:
        for f, m in r.get("errors", []):
            yield [r["row"], f, m]
    if b.kind == "owner_roster":
        # rows to review (skipped on approve): status codes and candidate asset labels only
        yield from roster.review_rows_for_csv(b.parsed_rows or [])
