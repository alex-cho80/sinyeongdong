"""Export reports (CSV / XLSX).

Rules enforced here:
- text cells that start with ``= + - @ TAB CR`` get a leading single quote
  (spreadsheet formula injection), in both formats;
- owner contact is never selected (only ``Owner.id`` / ``display_name``);
- output goes to a spooled temp file in bounded memory; the caller streams it.
"""
from __future__ import annotations

import csv
import io
import tempfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal
from typing import IO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.models import (
    AssetType,
    Building,
    BuildingUnit,
    Owner,
    OwnerConsent,
    Ownership,
    Parcel,
    VoterUnitRow,
)
from app.models.assets import HousingType
from app.services import consent_service as svc
from app.services import data_checks
from app.services.scope import scope_sql

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
CHUNK = 1000
SPOOL_MAX = 2 * 1024 * 1024

REPORTS = ("parcels", "buildings", "voter_units", "consents", "calculation", "data_gaps")
# Reports that contain owner names (ADMIN / SUPER_ADMIN only).
NAME_REPORTS = frozenset({"voter_units", "consents"})
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_MIME = "text/csv; charset=utf-8"


_LEADING_WS = " \u00a0\u200b\u200c\u200d\u2060\ufeff\t\r\n"


def safe_cell(v):
    """Neutralise spreadsheet formulas in text; other types pass through.

    Illegal/control characters are stripped FIRST, then the prefix check looks
    past leading whitespace (so "\n=1+1" or " @x" are caught too).
    """
    if not isinstance(v, str):
        return v
    v = ILLEGAL_CHARACTERS_RE.sub("", v)
    if v.startswith(FORMULA_PREFIXES) or v.lstrip(_LEADING_WS).startswith(FORMULA_PREFIXES):
        return "'" + v
    return v


def _plain(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


Report = tuple[list[str], Iterable[list]]


def _stream(db: Session, stmt) -> Iterator:
    return iter(db.execute(stmt.execution_options(yield_per=CHUNK)))


def _owner_names(db: Session) -> dict[str, str]:
    # Display name only: contact columns are never selected.
    return {str(i): n for i, n in db.execute(select(Owner.id, Owner.display_name))}


def _names_of(names: dict[str, str], ids) -> str:
    return "; ".join(sorted(names.get(str(o), "") for o in ids))


def _parcels(db: Session) -> Report:
    # in_scope: same rule as the calculation (app.services.scope)
    stmt = select(Parcel.pnu, Parcel.address, Parcel.jimok, Parcel.area_m2, Parcel.source,
                  scope_sql(db).parcel()).order_by(Parcel.pnu)
    return (
        ["pnu", "address", "jimok", "area_m2", "source", "in_scope"],
        ([r[0], r[1], r[2], r[3], r[4].value, bool(r[5])] for r in _stream(db, stmt)),
    )


def _buildings(db: Session) -> Report:
    stmt = select(
        Building.register_id, Building.mgmt_bld_no, Building.name, Building.main_use_name,
        Building.etc_use_text, Building.floors, Building.total_floor_area_m2,
        Building.household_count, Building.dwelling_count, Building.housing_type, Building.source,
        scope_sql(db).building(),
    ).order_by(Building.register_id)
    head = ["register_id", "mgmt_bld_no", "name", "main_use_name", "etc_use_text", "floors",
            "total_floor_area_m2", "household_count", "dwelling_count", "housing_type", "source",
            "in_scope"]
    return head, (
        [*r[:9], r[9].value, r[10].value, bool(r[11])] for r in _stream(db, stmt)
    )


def _voter_units(db: Session) -> Report:
    names = _owner_names(db)
    stmt = (select(VoterUnitRow)
            .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None))
            .order_by(VoterUnitRow.population, VoterUnitRow.voter_id))
    head = ["voter_id", "population", "owner_names", "owner_count", "asset_count", "excluded",
            "reasons", "result", "agree_count", "verified_agree_count", "official",
            "policy_version"]

    def rows():
        for (u,) in _stream(db, stmt):
            yield [u.voter_id, u.population, _names_of(names, u.owner_ids), len(u.owner_ids),
                   len(u.asset_ids), u.excluded, "; ".join(u.reasons or []), u.result,
                   u.agree_count, u.verified_agree_count, u.official, u.policy_version]

    return head, rows()


def _consents(db: Session) -> Report:
    """(0012) one row per OWNER consent, with the active units (both populations) it counts in."""
    units: dict[str, list[str]] = {}
    for vid, owners in db.execute(
        select(VoterUnitRow.voter_id, VoterUnitRow.owner_ids)
        .where(VoterUnitRow.active.is_(True), VoterUnitRow.population.is_not(None))
    ):
        for o in owners:
            units.setdefault(o, []).append(vid)
    stmt = (
        select(OwnerConsent, Owner.display_name)
        .join(Owner, Owner.id == OwnerConsent.owner_id)
        .order_by(Owner.display_name, OwnerConsent.owner_id)
    )
    head = ["owner_id", "owner_name", "building_units", "land_units", "intent",
            "document_submitted", "document_verified", "confirmed_on", "method", "agreed_on",
            "version"]

    def rows():
        for rec, name in _stream(db, stmt):
            vids = sorted(units.get(str(rec.owner_id), []))
            yield [str(rec.owner_id), name,
                   "; ".join(v for v in vids if v.startswith("B-")),
                   "; ".join(v for v in vids if v.startswith("L-")),
                   svc.Intent(rec.intent).value, rec.document_submitted, rec.document_verified,
                   rec.confirmed_on, rec.method, rec.agreed_on, rec.version]

    return head, rows()


_RATE_ROWS = ("denominator", "voter_units", "excluded_units", "intent_agree", "intent_rate_float",
              "official_agree", "official_rate_float", "agree_unverified", "provisional",
              "target_reached", "additional_needed", "joint_units", "joint_partial")


def _calculation(db: Session) -> Report:
    s = svc.summary_of(svc.latest_snapshot(db))
    out: list[list] = []
    if s is not None:
        for k in ("snapshot_id", "as_of", "policy_version", "provisional"):
            out.append([k, s.get(k)])
        # (0012) 건물 동의율 / 토지 동의율, each on its own rows; never a combined rate
        for prefix, key in (("building", "building_rate"), ("land", "land_rate")):
            rate = s.get(key)
            if rate is None:  # outdated snapshot: no current figure
                out.append([f"{prefix}.available", False])
                continue
            for k in _RATE_ROWS:
                out.append([f"{prefix}.{k}", rate.get(k)])
            t = rate.get("target")
            out.append([f"{prefix}.target", f"{t['num']}/{t['den']} {t['op']}" if t else None])
            it = rate.get("interim_target")  # (0017) BUILDING only, only when the policy has one
            if it:
                out.append([f"{prefix}.interim_target", f"{it['num']}/{it['den']} {it['op']}"])
                for k in ("interim_target_reached", "interim_additional_needed"):
                    out.append([f"{prefix}.{k}", rate.get(k)])
            for k, v in sorted((rate.get("counts_by_result") or {}).items()):
                out.append([f"{prefix}.counts_by_result.{k}", v])
            out.append([f"{prefix}.reasons", "; ".join(rate.get("reasons") or [])])
        out.append(["reasons", "; ".join(s.get("reasons") or [])])
        out.append(["blockers", "; ".join(s.get("blockers") or [])])
        snap = svc.latest_snapshot(db)
        info = svc.official_list_of((snap.result or {}).get("data_source") if snap else None)
        for k in ("present", "source", "status", "confirmed_at"):
            out.append([f"official_list.{k}", info.get(k)])
    # spec 7 items 2-3 (live, same scope); empty value = unknown, never 0
    for k, v in data_checks.area_metrics(db).items():
        out.append([f"area.{k}", v])
    return ["item", "value"], out


def _data_gaps(db: Session) -> Report:
    """Same gaps and the same scope as the provisional rule / 데이터 검증 screen."""
    s = scope_sql(db)
    lots = data_checks.land_counts_building_lots(db)  # (0013) same rule as the calculation
    ub = aliased(Building)
    unverified = (
        select(
            Ownership.asset_type, Parcel.pnu, Building.register_id, ub.register_id,
            BuildingUnit.dong, BuildingUnit.ho, Ownership.share_num, Ownership.share_den,
        )
        .outerjoin(Parcel, (Ownership.asset_type == AssetType.LAND) & (Parcel.id == Ownership.asset_id))
        .outerjoin(Building, (Ownership.asset_type == AssetType.BUILDING) & (Building.id == Ownership.asset_id))
        .outerjoin(BuildingUnit, (Ownership.asset_type == AssetType.UNIT) & (BuildingUnit.id == Ownership.asset_id))
        .outerjoin(ub, ub.id == BuildingUnit.building_id)
        .where(data_checks.unverified_ownerships_where(lots, data_checks.public_owners_excluded(db)), s.ownership())
        .order_by(Ownership.created_at, Ownership.id)
    )
    orphan = (select(Parcel.pnu).where(data_checks.orphan_parcels_where(lots), s.parcel())
              .order_by(Parcel.pnu))
    lonely = (
        select(Building.register_id)
        .where(data_checks.buildings_without_ownership_where(), s.building())
        .order_by(Building.register_id)
    )
    units = (
        select(Building.register_id, BuildingUnit.dong, BuildingUnit.ho)
        .join(Building, Building.id == BuildingUnit.building_id)
        .where(data_checks.units_without_ownership_where(), s.unit())
        .order_by(Building.register_id, BuildingUnit.dong, BuildingUnit.ho, BuildingUnit.id)
    )
    unclassified = (
        select(Building.register_id)
        .where(Building.housing_type == HousingType.UNCLASSIFIED, s.building())
        .order_by(Building.register_id)
    )

    blockers = data_checks.blocker_codes(db, s)

    def rows():
        for code in blockers:
            yield [code, "", "", "result stays provisional"]
        for at, pnu, reg, ureg, dong, ho, num, den in _stream(db, unverified):
            at = AssetType(at)
            key = pnu if at is AssetType.LAND else reg if at is AssetType.BUILDING else (
                f"{ureg}/{dong or ''}/{ho or ''}"
            )
            yield ["UNVERIFIED_OWNERSHIP", at.value, key, f"share {num}/{den}"]
        for (pnu,) in _stream(db, orphan):
            yield ["PARCEL_WITHOUT_OWNERSHIP", "LAND", pnu, "no ownership recorded"]
        for (reg,) in _stream(db, lonely):
            yield ["BUILDING_WITHOUT_OWNERSHIP", "BUILDING", reg, "no units and no building ownership"]
        for reg, dong, ho in _stream(db, units):
            yield ["UNIT_WITHOUT_OWNERSHIP", "UNIT", f"{reg}/{dong or ''}/{ho or ''}", "no ownership recorded"]
        for (reg,) in _stream(db, unclassified):
            yield ["BUILDING_UNCLASSIFIED", "BUILDING", reg, "housing type not classified"]

    return ["type", "asset_type", "key", "detail"], rows()


_BUILDERS = {
    "parcels": _parcels,
    "buildings": _buildings,
    "voter_units": _voter_units,
    "consents": _consents,
    "calculation": _calculation,
    "data_gaps": _data_gaps,
}


def write_csv(header: list[str], rows: Iterable[list]) -> tuple[IO[bytes], int]:
    spool = tempfile.SpooledTemporaryFile(max_size=SPOOL_MAX)  # noqa: SIM115
    text = io.TextIOWrapper(spool, encoding="utf-8-sig", newline="")
    w = csv.writer(text)
    w.writerow([safe_cell(h) for h in header])
    n = 0
    for row in rows:
        w.writerow([_plain(safe_cell(c)) for c in row])
        n += 1
    text.flush()
    text.detach()
    spool.seek(0)
    return spool, n


def _xcell(ws, v):
    v = safe_cell(v)
    if isinstance(v, str):
        c = WriteOnlyCell(ws, value=v)
        c.data_type = "s"  # never let openpyxl infer a formula
        return c
    if isinstance(v, (int, float, Decimal, bool, date, datetime)) or v is None:
        return v
    return _xcell(ws, str(v))


def write_xlsx(header: list[str], rows: Iterable[list]) -> tuple[IO[bytes], int]:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("export")
    ws.append([_xcell(ws, h) for h in header])
    n = 0
    for row in rows:
        ws.append([_xcell(ws, c) for c in row])
        n += 1
    spool = tempfile.SpooledTemporaryFile(max_size=SPOOL_MAX)  # noqa: SIM115
    wb.save(spool)
    spool.seek(0)
    return spool, n


def build_export(db: Session, report: str, fmt: str) -> tuple[IO[bytes], int]:
    header, rows = _BUILDERS[report](db)
    writer = write_csv if fmt == "csv" else write_xlsx
    return writer(header, rows)


def stream_file(f: IO[bytes]) -> Iterator[bytes]:
    """Yield a spooled file in 64 KB chunks and close it afterwards."""
    try:
        while chunk := f.read(64 * 1024):
            yield chunk
    finally:
        f.close()
