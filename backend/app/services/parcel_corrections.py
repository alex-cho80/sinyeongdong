"""Explicit, reversible APPLY step of the parcel verification (docs/22 §6).

``verify_parcels`` (read-only) stores a PROPOSAL with its sha256. Only ``apply_proposal`` changes
data, and only when given that exact hash, inside ONE transaction under the district-sync advisory
lock (the caller takes it and commits):

* remove   — FILE_ONLY parcels whose "no record" was DEFINITIVE in BOTH 토지대장 and 연속지적도 (a
             valid empty answer, asked twice; never an error/timeout) and that carry NO ownership,
             voter unit (consent) or building link. Removal = the district_parcels row is unlinked;
             the parcel row itself is kept. Anything with data goes to ``hold`` (human decision).
* add_buildings — register buildings standing on an IN-SCOPE lot that our DB lacks: fetched again
             from 건축HUB and written by the district sync's own upserts (source API, 호 included);
             created rows carry the apply batch id.
* add_lots — lots OUTSIDE the list that the register links to our lots (부속지번): they change the
             구역 scope, which is defined by the 추진위 file/map — applied only when explicitly
             ticked (default: none). A ticked lot is linked as a PNU stub (attributes by the sync).

Everything done is recorded in an import_batches row (kind ``parcel_verification``) and
``rollback_apply`` restores the previous state exactly (refusing, with a conflict list, when a
created row has since received data). Voter units are rebuilt once (``hooks.after_data_change``).
Audit rows carry counts and PNU lists only.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.integrations.bld_hub import pnu_to_query
from app.integrations.runner import _Stats, _upsert_buildings
from app.models import (
    BatchStatus,
    Building,
    BuildingParcel,
    BuildingUnit,
    DistrictParcel,
    ImportBatch,
    Ownership,
    Parcel,
    ParcelVerificationRun,
    Source,
    VoterUnitRow,
)
from app.services import hooks
from app.services.sync_service import SyncReport, _all_pages, _upsert_units

BATCH_KIND = "parcel_verification"


class ProposalError(Exception):
    def __init__(self, status: int, code: str, extra: dict | None = None) -> None:
        super().__init__(code)
        self.status, self.code, self.extra = status, code, extra or {}


# ---- proposal ----------------------------------------------------------------------------------
def parcel_data_reasons(db: Session, parcel_id: uuid.UUID) -> list[str]:
    """Why removing this parcel from the list would destroy/hide data (empty = nothing)."""
    out = []
    if db.scalar(select(Ownership.id).where(Ownership.asset_id == parcel_id).limit(1)):
        out.append("has_ownership")
    if db.scalar(select(VoterUnitRow.id).where(
            VoterUnitRow.asset_ids.contains([f"LAND:{parcel_id}"])).limit(1)):
        out.append("has_voter_unit_or_consent")
    if db.scalar(select(BuildingParcel.id).where(BuildingParcel.parcel_id == parcel_id).limit(1)):
        out.append("has_building_link")
    return out


def proposal_hash(run_id: str, proposal: dict) -> str:
    core = {"run_id": run_id, "remove": [x["pnu"] for x in proposal["remove"]],
            "add_buildings": [[x["pnu"], x["register_id"]] for x in proposal["add_buildings"]],
            "add_lots": [x["pnu"] for x in proposal["add_lots"]]}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()


def build_proposal(db: Session, district_id: uuid.UUID, results: list[dict],
                   api_only: list[dict]) -> dict:
    from app.services.parcel_verification import FILE_ONLY, NOT_FOUND

    ids = dict(db.execute(select(Parcel.pnu, Parcel.id).join(
        DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == district_id)).all())
    remove, hold = [], []
    for r in results:
        land, cad = r["checks"]["land"], r["checks"]["cadastre"]
        nf = [c for c in (land, cad) if c["status"] == NOT_FOUND]
        if not nf:
            continue
        item = {"pnu": r["pnu"], "jibun": r["jibun"], "hints": r.get("hints") or []}
        reasons = []
        if r["verdict"] != FILE_ONLY:
            reasons.append("single_source_not_found")  # the other source has it / was unknown
        elif not (land.get("confirmed") and cad.get("confirmed")):
            reasons.append("not_found_not_definitive")
        pid = ids.get(r["pnu"])
        if pid is not None:
            reasons += parcel_data_reasons(db, pid)
        if reasons:
            hold.append({**item, "reasons": reasons})
        elif pid is not None:
            remove.append(item)
    in_list = set(ids)
    add_b = [{"pnu": a["pnu"], "jibun": a.get("jibun"), "register_id": a["register_id"],
              "main_pnu": a.get("from_pnu") or a["pnu"]}
             for a in api_only if a["kind"] == "building" and a["pnu"] in in_list]
    add_l = {}
    for a in api_only:
        if a["kind"] == "lot" and a["pnu"] not in in_list:
            x = add_l.setdefault(a["pnu"], {"pnu": a["pnu"], "jibun": a.get("jibun"),
                                            "register_ids": [], "from_pnus": []})
            x["register_ids"] = sorted({*x["register_ids"], a["register_id"]})
            x["from_pnus"] = sorted({*x["from_pnus"], a["from_pnu"]})
    return {"remove": sorted(remove, key=lambda x: x["pnu"]),
            "hold": sorted(hold, key=lambda x: x["pnu"]),
            "add_buildings": sorted(add_b, key=lambda x: (x["pnu"], x["register_id"])),
            "add_lots": [add_l[k] for k in sorted(add_l)]}


# ---- apply -------------------------------------------------------------------------------------
def _ids(db: Session, stmt) -> set[uuid.UUID]:
    return set(db.scalars(stmt))


def _fetch_register(db: Session, ctx, main_pnus: list[str]) -> dict[str, tuple[list, dict, list]]:
    """lot -> (titles, attached {rid: [pnu]}, 전유공용 rows) from 건축HUB; any failure aborts."""
    from app.services.parcel_verification import _Ctx  # noqa: F401 (type only)

    src = ctx.sources["BUILDING_REGISTER"]
    if src.cfg is None or src.disabled:
        raise ProposalError(503, "building_register_unavailable", {"error": src.error})
    out = {}
    for pnu in main_pnus:
        q = pnu_to_query(pnu)
        args = (q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"])
        try:
            titles, t1 = _all_pages(ctx.call, src, src.adapter.fetch_title, args)
            att_rows, t2 = _all_pages(ctx.call, src, src.adapter.fetch_attached_jibun, args) if titles else ([], False)
            units, t3 = ([], False)
            if any(t.collective for t in titles) and hasattr(src.adapter, "fetch_expos_area"):
                units, t3 = _all_pages(ctx.call, src, src.adapter.fetch_expos_area, args)
        except Exception as e:  # noqa: BLE001 - never apply on a partial register answer
            raise ProposalError(503, "building_register_failed", {"pnu": pnu, "error": ctx.error_text(e)}) from None
        if t1 or t2 or t3:
            raise ProposalError(503, "building_register_truncated", {"pnu": pnu})
        att: dict[str, list[str]] = {}
        for a in att_rows:
            if a.attached_pnu:
                att.setdefault(a.register_id, []).append(a.attached_pnu)
        out[pnu] = (titles, att, units)
    return out


def apply_proposal(
    db: Session, run_id: uuid.UUID, given_hash: str, actor_id: uuid.UUID | None, *,
    add_lots: list[str] | tuple[str, ...] = (), via: str = "api", adapters: dict | None = None,
    sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.monotonic,
    timeout_s: float = 10,
) -> dict:
    from app.services.parcel_verification import _Ctx, _open_sources

    run = db.scalars(select(ParcelVerificationRun).where(ParcelVerificationRun.id == run_id)
                     .with_for_update()).first()
    if run is None or run.proposal is None:
        raise ProposalError(404, "proposal_not_found")
    if not given_hash or given_hash != run.proposal_hash:
        raise ProposalError(409, "proposal_hash_mismatch")
    if run.applied_batch_id is not None:
        return {"already_applied": True, "batch_id": str(run.applied_batch_id)}
    prop = run.proposal
    offered = {x["pnu"] for x in prop["add_lots"]}
    unknown = sorted(set(add_lots) - offered)
    if unknown:
        raise ProposalError(422, "lot_not_in_proposal", {"pnus": unknown})
    district_id = run.district_id
    batch = ImportBatch(kind=BATCH_KIND, filename=None, status=BatchStatus.APPROVED,
                        approved_at=datetime.now(UTC), created_by=actor_id,
                        summary={"run_id": str(run.id), "district_id": str(district_id)})
    db.add(batch)
    db.flush()
    undo: dict = {"unlinked": [], "lots": [], "buildings": [], "links": [], "units": [],
                  "no_building_at": {}}
    done = {"removed": [], "held": [], "skipped": [], "added_lots": [], "added_buildings": [],
            "missing_in_register_now": []}

    # 1. removals (re-checked now: data may have arrived since the run)
    for item in prop["remove"]:
        row = db.execute(select(DistrictParcel, Parcel).join(Parcel, Parcel.id == DistrictParcel.parcel_id)
                         .where(DistrictParcel.district_id == district_id, Parcel.pnu == item["pnu"])).first()
        if row is None:
            done["skipped"].append({"pnu": item["pnu"], "reason": "not_in_list_anymore"})
            continue
        dp, parcel = row
        reasons = parcel_data_reasons(db, parcel.id)
        if reasons:
            done["held"].append({"pnu": item["pnu"], "reasons": reasons})
            continue
        undo["unlinked"].append({
            "id": str(dp.id), "district_id": str(dp.district_id), "parcel_id": str(dp.parcel_id),
            "included_area_m2": None if dp.included_area_m2 is None else str(dp.included_area_m2),
            "created_at": dp.created_at.isoformat() if dp.created_at else None})
        db.delete(dp)
        done["removed"].append(item["pnu"])
    db.flush()

    # 2. ticked lots outside the list (scope change, explicit only)
    for pnu in sorted(set(add_lots)):
        parcel = db.scalar(select(Parcel).where(Parcel.pnu == pnu))
        created = parcel is None
        if created:
            parcel = Parcel(pnu=pnu, source=Source.API, import_batch_id=batch.id)
            db.add(parcel)
            db.flush()
        if db.scalar(select(DistrictParcel.id).where(DistrictParcel.district_id == district_id,
                                                     DistrictParcel.parcel_id == parcel.id)):
            done["skipped"].append({"pnu": pnu, "reason": "already_in_list"})
            continue
        dp = DistrictParcel(district_id=district_id, parcel_id=parcel.id)
        db.add(dp)
        db.flush()
        undo["lots"].append({"district_parcel_id": str(dp.id), "parcel_id": str(parcel.id),
                             "parcel_created": created})
        done["added_lots"].append(pnu)

    # 3. register buildings on in-scope lots (sync upsert rules, source API, 호 included)
    wanted: dict[str, set[str]] = {}
    for x in prop["add_buildings"]:
        wanted.setdefault(x["main_pnu"], set()).add(x["register_id"])
    if wanted:
        ctx = _Ctx(secrets=[], sleep=sleep, now=now, deadline=now() + 1800, max_retries=3,
                   base_delay_s=2.0, jitter=lambda: 0.0)
        _open_sources(db, ctx, adapters, timeout_s)
        reg = _fetch_register(db, ctx, sorted(wanted))
        st = _Stats()
        rep = SyncReport(district_id=str(district_id))
        for main_pnu, rids in sorted(wanted.items()):
            titles, att, units = reg[main_pnu]
            pick = [t for t in titles if t.register_id in rids]
            done["missing_in_register_now"] += sorted(rids - {t.register_id for t in pick})
            if not pick:
                continue
            existing = _ids(db, select(Building.id).where(Building.register_id.in_([t.register_id for t in pick])))
            dtos = [replace(t, parcel_pnus=tuple(dict.fromkeys(
                (*t.parcel_pnus, main_pnu, *att.get(t.register_id, ()))))) for t in pick]
            b_ids_stmt = select(Building.id).where(Building.register_id.in_([t.register_id for t in pick]))
            links_before = _ids(db, select(BuildingParcel.id).where(BuildingParcel.building_id.in_(b_ids_stmt)))
            units_before = _ids(db, select(BuildingUnit.id).where(BuildingUnit.building_id.in_(b_ids_stmt)))
            st.seen_buildings = set()
            _upsert_buildings(db, dtos, st, Source.API)
            collective = [t for t in pick if t.collective]
            if collective and units:
                _upsert_units(db, units, collective, set(), rep, {})
            db.flush()
            for b in db.scalars(select(Building).where(Building.register_id.in_([t.register_id for t in pick]))):
                if b.id not in existing:
                    b.import_batch_id = batch.id
                    undo["buildings"].append(str(b.id))
            new_links = _ids(db, select(BuildingParcel.id).where(BuildingParcel.building_id.in_(b_ids_stmt))) - links_before
            new_units = _ids(db, select(BuildingUnit.id).where(BuildingUnit.building_id.in_(b_ids_stmt))) - units_before
            undo["links"] += [str(i) for i in new_links]
            undo["units"] += [str(i) for i in new_units]
            for u in db.scalars(select(BuildingUnit).where(BuildingUnit.id.in_(new_units))) if new_units else []:
                u.import_batch_id = batch.id
            for pid in db.scalars(select(BuildingParcel.parcel_id).where(BuildingParcel.id.in_(new_links))) if new_links else []:
                p = db.get(Parcel, pid)
                if p.no_building_at is not None and str(p.id) not in undo["no_building_at"]:
                    undo["no_building_at"][str(p.id)] = p.no_building_at.isoformat()
                    p.no_building_at = None
            done["added_buildings"] += [t.register_id for t in pick if db.scalar(
                select(Building.id).where(Building.register_id == t.register_id))]
    db.flush()

    batch.undo = undo
    counts = {k: len(v) for k, v in done.items()}
    batch.summary = {**batch.summary, "applied": counts}
    run.applied_batch_id = batch.id
    hooks.after_data_change(db)
    write_audit(db, actor_id, "parcels.verify.apply", f"district:{district_id}", {
        "via": via, "run_id": str(run.id), "batch_id": str(batch.id), **counts,
        "removed_pnus": done["removed"], "added_lot_pnus": done["added_lots"],
        "added_register_ids": done["added_buildings"],
        "held_pnus": [h["pnu"] for h in done["held"]]})
    db.flush()
    return {"already_applied": False, "batch_id": str(batch.id), **done}


# ---- rollback ----------------------------------------------------------------------------------
def rollback_apply(db: Session, batch_id: uuid.UUID, actor_id: uuid.UUID | None, *,
                   via: str = "api") -> dict:
    batch = db.scalars(select(ImportBatch).where(ImportBatch.id == batch_id).with_for_update()).first()
    if batch is None or batch.kind != BATCH_KIND:
        raise ProposalError(404, "batch_not_found")
    if batch.status != BatchStatus.APPROVED:
        raise ProposalError(409, "batch_not_applied")
    undo = batch.undo or {}
    uid = lambda xs: [uuid.UUID(x) for x in xs]  # noqa: E731
    conflicts = []
    for i in uid(undo.get("units", [])):
        if db.scalar(select(Ownership.id).where(Ownership.asset_id == i).limit(1)):
            conflicts.append({"table": "building_units", "id": str(i), "reason": "has_ownership"})
    for i in uid(undo.get("buildings", [])):
        if db.scalar(select(Ownership.id).where(Ownership.asset_id == i).limit(1)):
            conflicts.append({"table": "buildings", "id": str(i), "reason": "has_ownership"})
    ours = set(undo.get("links", []))
    for x in undo.get("lots", []):
        if not x["parcel_created"]:
            continue
        pid = uuid.UUID(x["parcel_id"])
        reasons = [r for r in parcel_data_reasons(db, pid) if r != "has_building_link"]
        foreign = {str(i) for i in db.scalars(select(BuildingParcel.id).where(
            BuildingParcel.parcel_id == pid))} - ours
        if reasons or foreign:
            conflicts.append({"table": "parcels", "id": x["parcel_id"], "reason": "has_data"})
    if conflicts:
        raise ProposalError(409, "rollback_conflicts", {"conflicts": conflicts[:50]})
    if undo.get("units"):
        db.execute(delete(BuildingUnit).where(BuildingUnit.id.in_(uid(undo["units"]))))
    if undo.get("links"):
        db.execute(delete(BuildingParcel).where(BuildingParcel.id.in_(uid(undo["links"]))))
    if undo.get("buildings"):
        db.execute(delete(BuildingParcel).where(BuildingParcel.building_id.in_(uid(undo["buildings"]))))
        db.execute(delete(Building).where(Building.id.in_(uid(undo["buildings"]))))
    for pid, at in (undo.get("no_building_at") or {}).items():
        p = db.get(Parcel, uuid.UUID(pid))
        if p is not None and p.no_building_at is None:
            p.no_building_at = datetime.fromisoformat(at)
    for x in undo.get("lots", []):
        db.execute(delete(DistrictParcel).where(DistrictParcel.id == uuid.UUID(x["district_parcel_id"])))
        if x["parcel_created"]:
            db.flush()
            db.execute(delete(Parcel).where(Parcel.id == uuid.UUID(x["parcel_id"])))
    restored = 0
    for x in undo.get("unlinked", []):
        if db.scalar(select(DistrictParcel.id).where(
                DistrictParcel.district_id == uuid.UUID(x["district_id"]),
                DistrictParcel.parcel_id == uuid.UUID(x["parcel_id"]))):
            continue  # linked again meanwhile (e.g. re-import): nothing to restore
        dp = DistrictParcel(id=uuid.UUID(x["id"]), district_id=uuid.UUID(x["district_id"]),
                            parcel_id=uuid.UUID(x["parcel_id"]),
                            included_area_m2=None if x["included_area_m2"] is None else Decimal(x["included_area_m2"]))
        if x.get("created_at"):
            dp.created_at = datetime.fromisoformat(x["created_at"])
        db.add(dp)
        restored += 1
    db.flush()
    batch.status = BatchStatus.ROLLED_BACK
    run = db.scalar(select(ParcelVerificationRun).where(ParcelVerificationRun.applied_batch_id == batch.id))
    hooks.after_data_change(db)
    counts = {"restored_links": restored, "removed_units": len(undo.get("units", [])),
              "removed_buildings": len(undo.get("buildings", [])),
              "removed_lot_links": len(undo.get("lots", []))}
    write_audit(db, actor_id, "parcels.verify.rollback", f"batch:{batch.id}", {
        "via": via, "run_id": str(run.id) if run else None, **counts})
    db.flush()
    return {"batch_id": str(batch.id), **counts}
