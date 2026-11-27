"""District sync: fill the OFFICIAL 편입 필지 (DistrictParcel rows) from public registers.

Per target PNU (in PNU order):
  1. 토지대장 (LAND_REGISTER)    -> jimok / area / jibun address (fills, never overwrites
                                    MANUAL/IMPORT values; conflicts recorded)
  2. 건축HUB 표제부 + 부속지번   -> Building rows (source API) linked to every lot they stand on
  3. 주소 (ADDRESS)              -> only when the Parcel still has no address; accepted only if
                                    exactly one result is this PNU's lot
  2b. 건축HUB 전유공용면적        -> the 호 (BuildingUnit) of 집합 buildings on the lot: only 전유
                                    rows, keyed by the 전유부 register PK (idempotent), mapped to
                                    the lot's single 집합 building or by exact 동명칭; never owners.
                                    세대수 is never changed from the unit count (difference reported)
  4. 건물명 (names)              -> a BLANK, non-manual Building.name is filled from the 주소 API
                                    (a) when a result's building management number equals the
                                    building's mgmt_bld_no exactly (one distinct name) ->
                                    name_source API_ADDRESS; else (b) owner-approved lot rule:
                                    the building is the ONLY building on the lot AND the results
                                    for that exact 본번-부번 carry exactly ONE distinct non-blank
                                    name -> API_ADDRESS_LOT (>=2 names -> left blank, ambiguous)
``steps`` limits a run (e.g. {"names"} re-runs only the name fill, ADDRESS connection only).
The system never discovers zone parcels by address search or radius: no DistrictParcel
rows -> ``no_target_parcels`` and zero outbound calls.

Upserts reuse the runner's rules (``_upsert_parcels``/``_upsert_buildings``), which also
recompute housing-type suggestions. One PNU's failure never aborts the run. Voter units
are rebuilt and rates recalculated ONCE at the end.
"""

from __future__ import annotations

import logging
import random
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.integrations import net
from app.integrations.base import (
    AdapterError,
    BuildingDTO,
    ConnectionConfig,
    FatalAdapterError,
    NoAdapterError,
    ParcelDTO,
    TransientAdapterError,
    UnsafeEndpointError,
)
from app.domain.housing import apply_suggestion, suggest_for_building
from app.integrations.bld_hub import pnu_to_query
from app.integrations.juso import match_address, on_lot
from app.integrations.redact import describe_error
from app.integrations.registry import get_adapter
from app.integrations.runner import _Stats, _upsert_buildings, _upsert_parcels
from app.integrations.templates import connection_params
from app.models import (
    ApiConnection,
    ApiSyncLog,
    Building,
    BuildingParcel,
    BuildingUnit,
    District,
    DistrictParcel,
    Parcel,
    ServiceKind,
    Source,
)
from app.security.crypto import decrypt
from app.services import hooks

logger = logging.getLogger(__name__)

KINDS = (ServiceKind.LAND_REGISTER, ServiceKind.BUILDING_REGISTER, ServiceKind.ADDRESS)
ALL_STEPS = frozenset({"land", "buildings", "units", "address", "names"})
_STEP_KINDS = {
    "land": ServiceKind.LAND_REGISTER, "buildings": ServiceKind.BUILDING_REGISTER,
    "units": ServiceKind.BUILDING_REGISTER, "address": ServiceKind.ADDRESS,
    "names": ServiceKind.ADDRESS,
}
PAGE_SIZE = 100
MAX_PAGES = 50  # per lookup; hitting it is reported as ``truncated`` (never silent)
BREAKER_THRESHOLD = 5  # consecutive failed LOGICAL calls (after retries) -> unusable for the run
# Transient gateway errors (429/5xx, network, 200 non-JSON page) are retried with a jittered
# exponential backoff, separate from the adapters' per-call minimum interval; a Retry-After
# header wins when it is longer (capped).
RETRY_BASE_S = 2.0
RETRY_JITTER = 0.25  # up to +25 %
RETRY_AFTER_CAP_S = 60.0
_LOCK_NS = uuid.UUID("6b0b8e0e-9b1f-4f53-9d7b-0d1c2a3b4c5d")


def district_sync_lock_id() -> uuid.UUID:
    """One lock for all district syncs (they write the same Parcel/Building rows)."""
    return uuid.uuid5(_LOCK_NS, "district-sync")


@dataclass
class SyncReport:
    district_id: str
    status: str = "ok"  # ok | partial | no_target_parcels | deadline_exceeded
    targets: int = 0
    processed: int = 0
    missing_connection: list[str] = field(default_factory=list)
    disabled_connections: list[str] = field(default_factory=list)
    connection_errors: dict[str, str] = field(default_factory=dict)  # kind -> scrubbed reason
    stopped_early: bool = False  # every usable connection was disabled mid-run
    # parcels with at least one step skipped because its connection had stopped (breaker /
    # bad key / quota); re-running the sync continues them (all upserts are idempotent)
    parcels_skipped: int = 0
    rerun_resumes: bool = False
    truncated: list[dict] = field(default_factory=list)  # {pnu, step}: page cap hit
    no_building: list[str] = field(default_factory=list)
    unmatched: list[dict] = field(default_factory=list)  # {pnu, step, reason}
    errors: list[dict] = field(default_factory=list)  # {pnu, step, error} (scrubbed)
    diff: dict = field(default_factory=dict)
    recalculated: bool = False
    steps: list[str] = field(default_factory=lambda: sorted(ALL_STEPS))
    # (B) 호 (전유부) of 집합 buildings
    units: dict = field(default_factory=lambda: {
        "created": 0, "updated": 0, "unchanged": 0, "unmatched": 0, "lots_queried": 0})
    # register 세대수 that differs from the imported 호 count (세대수 is never changed)
    unit_count_mismatch: list[dict] = field(default_factory=list)
    # (A) blank building names filled from the 주소 API: filled = filled_exact (API_ADDRESS)
    # + filled_lot (API_ADDRESS_LOT, lot-unique rule); ambiguous = lot rule applied but the
    # exact lot carried >=2 distinct names (left blank); unmatched = everything else tried.
    names: dict = field(default_factory=lambda: {
        "filled": 0, "filled_exact": 0, "filled_lot": 0, "ambiguous": 0, "unmatched": 0,
        # lot level (per parcel searched in the names step): results of that exact lot found,
        # exactly one / several distinct non-blank names among them
        "lots_searched": 0, "lots_with_results": 0, "lots_with_one_name": 0,
        "lots_with_several_names": 0,
        # buildings left blank because the only name offered was a generic type word (also unmatched)
        "generic_name": 0})

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Conn:
    kind: ServiceKind
    row_id: uuid.UUID
    cfg: ConnectionConfig
    adapter: object
    log_id: uuid.UUID | None = None
    fetched: int = 0
    failures: int = 0
    consecutive: int = 0  # failed calls in a row (breaker)
    first_error: str | None = None
    disabled: bool = False


def _pick_connection(db: Session, kind: ServiceKind) -> ApiConnection | None:
    return db.scalars(
        select(ApiConnection)
        .where(
            ApiConnection.service_kind == kind,
            ApiConnection.enabled.is_(True),
            ApiConnection.key_encrypted.is_not(None),
        )
        .order_by(ApiConnection.updated_at.desc(), ApiConnection.id)
    ).first()


def sync_district(
    db: Session,
    district_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    *,
    adapters: dict | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.monotonic,
    max_retries: int = 3,
    base_delay_s: float = RETRY_BASE_S,
    timeout_s: float = 10,
    max_runtime_s: float = 1800,
    jitter: Callable[[], float] = random.random,
    steps: set[str] | frozenset[str] | None = None,
    parcel_ids: set[uuid.UUID] | None = None,
) -> SyncReport:
    if db.get(District, district_id) is None:
        raise LookupError("district not found")
    steps = frozenset(steps or ALL_STEPS)
    if not steps <= ALL_STEPS:
        raise ValueError("unknown sync step")
    needed = {_STEP_KINDS[s] for s in steps}
    rep = SyncReport(district_id=str(district_id), steps=sorted(steps))
    targets = db.execute(
        select(Parcel.id, Parcel.pnu)
        .join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == district_id)
        .where(Parcel.id.in_(parcel_ids) if parcel_ids is not None else True)
        .order_by(Parcel.pnu)
    ).all()
    rep.targets = len(targets)
    if not targets:
        rep.status = "no_target_parcels"
        return rep

    secrets: list[str] = []
    conns: dict[ServiceKind, _Conn] = {}
    for kind in KINDS:
        if kind not in needed:
            continue
        row = _pick_connection(db, kind)
        if row is None:
            rep.missing_connection.append(kind.value)
            continue
        try:
            key = decrypt(row.key_encrypted)
        except Exception:  # noqa: BLE001 - rotated encryption key: treat as unusable
            rep.missing_connection.append(kind.value)
            rep.errors.append({"pnu": None, "step": kind.value, "error": "stored_key_unreadable"})
            continue
        secrets.append(key)
        try:
            net.validate_outbound_url(row.endpoint or "")
            adapter = (adapters or {}).get(kind) or get_adapter(kind, row.provider)
        except (UnsafeEndpointError, NoAdapterError) as e:
            rep.missing_connection.append(kind.value)
            rep.errors.append({"pnu": None, "step": kind.value, "error": describe_error(e, secrets)})
            continue
        cfg = ConnectionConfig(
            provider=row.provider or "", endpoint=row.endpoint or "", api_key=key,
            params=connection_params(row, timeout_s),
        )
        conns[kind] = _Conn(kind, row.id, cfg, adapter)

    for c in conns.values():  # one log per connection used; survives later rollbacks
        log = ApiSyncLog(connection_id=c.row_id, started_at=datetime.now(UTC), ok=None, fetched=0)
        db.add(log)
        db.flush()
        c.log_id = log.id
    db.commit()

    st = _Stats()
    deadline = now() + max_runtime_s

    def backoff(attempt: int, e: Exception) -> float:
        delay = base_delay_s * (2 ** attempt) * (1 + RETRY_JITTER * jitter())
        ra = getattr(e, "retry_after", None)
        if isinstance(ra, (int, float)) and ra > delay:
            delay = min(float(ra), RETRY_AFTER_CAP_S)
        return delay

    def call(c: _Conn, fn, *args):
        """One LOGICAL request: transient errors are retried (max_retries, jittered backoff,
        Retry-After honoured). Only a logical call that still fails after its retries counts
        toward the breaker: BREAKER_THRESHOLD consecutive failed logical calls make the
        connection Fatal for the rest of the run; any success resets it. Fatal errors (bad
        key, quota) stop at once."""
        attempt = 0
        while True:
            if c.disabled:
                raise FatalAdapterError("connection_disabled_for_run")
            if now() > deadline:
                raise AdapterError("sync_deadline_exceeded")
            try:
                out = fn(c.cfg, *args)
            except Exception as e:  # noqa: BLE001
                if (isinstance(e, TransientAdapterError) and not isinstance(e, FatalAdapterError)
                        and attempt < max_retries):
                    sleep(backoff(attempt, e))
                    attempt += 1
                    continue
                if isinstance(e, FatalAdapterError):
                    raise
                c.consecutive += 1  # one failed logical call
                if c.consecutive >= BREAKER_THRESHOLD:
                    raise FatalAdapterError(
                        f"circuit_open:{BREAKER_THRESHOLD}_consecutive_failures"
                        f" (last {describe_error(e, secrets)})"
                    ) from None
                raise
            c.consecutive = 0
            return out

    def fail(c: _Conn, pnu: str, step: str, e: Exception) -> None:
        msg = describe_error(e, secrets)
        rep.errors.append({"pnu": pnu, "step": step, "error": msg})
        rep.unmatched.append({"pnu": pnu, "step": step, "reason": "lookup_failed"})
        c.failures += 1
        c.first_error = c.first_error or msg
        if isinstance(e, FatalAdapterError) and not c.disabled:
            c.disabled = True  # bad key / quota / breaker: no more calls this run
            rep.disabled_connections.append(c.kind.value)
            rep.connection_errors[c.kind.value] = msg

    def pages(c: _Conn, fn, args: tuple, pnu: str) -> list:
        items, truncated = _all_pages(call, c, fn, args)
        if truncated:
            entry = {"pnu": pnu, "step": c.kind.value}
            if entry not in rep.truncated:
                rep.truncated.append(entry)
        return items

    bare_candidates: list[str] = []  # title lookup succeeded with zero own registers
    units_seen: set[str] = set()  # 전유부 PKs handled this run (a lot may be reached twice)
    mismatch: dict[str, dict] = {}
    names_tried: set[uuid.UUID] = set()
    names_filled: set[uuid.UUID] = set()
    names_lot: set[uuid.UUID] = set()  # subset of names_filled filled by the lot rule
    names_ambiguous: set[uuid.UUID] = set()
    names_generic: set[uuid.UUID] = set()
    for _parcel_id, pnu in targets:
        if conns and all(c.disabled for c in conns.values()):
            rep.stopped_early = True  # nothing usable left: account for the rest, no calls
            rep.unmatched.append({"pnu": pnu, "step": "all", "reason": "connection_disabled"})
            continue
        if now() > deadline:
            rep.status = "deadline_exceeded"
            rep.unmatched.append({"pnu": pnu, "step": "all", "reason": "deadline"})
            continue
        rep.processed += 1
        land_dto: ParcelDTO | None = None
        plat_plc: str | None = None

        # 1. land register
        c = conns.get(ServiceKind.LAND_REGISTER)
        if "land" not in steps:
            pass
        elif c and not c.disabled:
            try:
                land_dto = call(c, c.adapter.fetch_land, pnu)
                if land_dto is None:
                    rep.unmatched.append({"pnu": pnu, "step": "LAND_REGISTER", "reason": "not_found"})
                else:
                    c.fetched += 1
                    _upsert_parcels(db, [land_dto], st, Source.API)
                    db.commit()
            except Exception as e:  # noqa: BLE001
                db.rollback()
                fail(c, pnu, "LAND_REGISTER", e)
        elif c:
            rep.unmatched.append({"pnu": pnu, "step": "LAND_REGISTER", "reason": "connection_disabled"})

        # 2. building register (표제부 + 부속지번)
        c = conns.get(ServiceKind.BUILDING_REGISTER)
        titles: list[BuildingDTO] = []
        if "buildings" not in steps:
            pass
        elif c and not c.disabled:
            try:
                q = pnu_to_query(pnu)
                args = (q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"])
                titles = pages(c, c.adapter.fetch_title, args, pnu)
                extra: dict[str, list[str]] = {}
                if titles:
                    for a in pages(c, c.adapter.fetch_attached_jibun, args, pnu):
                        if a.attached_pnu:
                            extra.setdefault(a.register_id, []).append(a.attached_pnu)
                c.fetched += len(titles)
                dtos: list[BuildingDTO] = [
                    replace(b, parcel_pnus=tuple(dict.fromkeys(
                        (*b.parcel_pnus, pnu, *extra.get(b.register_id, ()))
                    )))
                    for b in titles
                ]
                st.seen_buildings = set()  # a building may be reached from several lots
                _upsert_buildings(db, dtos, st, Source.API)
                plat_plc = next((b.plat_plc for b in titles if b.plat_plc), None)
                if not titles:
                    bare_candidates.append(pnu)
                db.commit()
            except Exception as e:  # noqa: BLE001
                db.rollback()
                fail(c, pnu, "BUILDING_REGISTER", e)
        elif c:
            rep.unmatched.append(
                {"pnu": pnu, "step": "BUILDING_REGISTER", "reason": "connection_disabled"}
            )

        # 2b. 호 (전유부) of 집합 buildings on this lot
        collective = [t for t in titles if t.collective]
        if ("units" in steps and collective and c and not c.disabled
                and hasattr(c.adapter, "fetch_expos_area")):
            rep.units["lots_queried"] += 1
            try:
                q = pnu_to_query(pnu)
                args = (q["sigunguCd"], q["bjdongCd"], q["platGbCd"], q["bun"], q["ji"])
                rows = pages(c, c.adapter.fetch_expos_area, args, pnu)
                c.fetched += len(rows)
                _upsert_units(db, rows, collective, units_seen, rep, mismatch)
                db.commit()
            except Exception as e:  # noqa: BLE001
                db.rollback()
                fail(c, pnu, "UNITS", e)

        # 3. address, only when still missing
        c = conns.get(ServiceKind.ADDRESS)
        parcel = db.scalar(select(Parcel).where(Parcel.pnu == pnu))
        keyword = (land_dto.address if land_dto else None) or plat_plc
        searched: dict[str, list] = {}  # keyword -> results, shared with the names step
        if ("address" in steps and c and not c.disabled and parcel is not None
                and parcel.address is None and keyword):
            try:
                page = call(c, c.adapter.search, keyword, 1, 20)
                searched[keyword] = page.items
                c.fetched += len(page.items)
                hit = match_address(page.items, pnu)
                if hit is None or not hit.jibun_address:
                    rep.unmatched.append({"pnu": pnu, "step": "ADDRESS", "reason": "no_exact_match"})
                else:
                    # the land step already put this PNU in seen_parcels; without this the
                    # address upsert would be dropped as a "duplicate"
                    st.seen_parcels.discard(pnu)
                    _upsert_parcels(
                        db, [ParcelDTO(pnu, hit.jibun_address, None, None, "API")], st, Source.API
                    )
                    db.commit()
            except Exception as e:  # noqa: BLE001
                db.rollback()
                fail(c, pnu, "ADDRESS", e)

        # 4. blank building names (exact management number, else the lot-unique rule)
        if "names" in steps and c and not c.disabled and parcel is not None:
            nameless = [
                b for b in db.scalars(
                    select(Building).join(BuildingParcel, BuildingParcel.building_id == Building.id)
                    .where(BuildingParcel.parcel_id == parcel.id).order_by(Building.register_id))
                if not (b.name or "").strip() and b.name_source != "MANUAL"
                and b.mgmt_bld_no and b.id not in names_filled
            ]
            term = parcel.address or keyword
            if nameless and term:
                try:
                    items = searched.get(term)
                    if items is None:
                        items = call(c, c.adapter.search, term, 1, 20).items
                        c.fetched += len(items)
                    _fill_names(db, nameless, items, pnu, parcel.id, names_tried, names_filled,
                                names_lot, names_ambiguous, names_generic)
                    _count_lot(rep, items, pnu)
                    db.commit()
                except Exception as e:  # noqa: BLE001
                    db.rollback()
                    fail(c, pnu, "NAMES", e)
            elif nameless:
                names_tried.update(b.id for b in nameless)  # nothing to search with

    skipped = {u["pnu"] for u in rep.unmatched if u["reason"] == "connection_disabled"}
    rep.parcels_skipped = len(skipped)
    rep.rerun_resumes = bool(rep.disabled_connections) or rep.status == "deadline_exceeded"
    rep.names["filled"] = len(names_filled)
    rep.names["filled_lot"] = len(names_lot)
    rep.names["filled_exact"] = len(names_filled - names_lot)
    rep.names["ambiguous"] = len(names_ambiguous - names_filled)
    rep.names["unmatched"] = len(names_tried - names_filled - names_ambiguous)
    rep.names["generic_name"] = len(names_generic - names_filled - names_ambiguous)
    rep.unit_count_mismatch = sorted(mismatch.values(), key=lambda m: m["register_id"])

    # 나대지 marker: a successful lookup with no own register AND no building linked at all
    stamp = datetime.now(UTC)
    for _parcel_id, pnu in (targets if "buildings" in steps else []):
        parcel = db.scalar(select(Parcel).where(Parcel.pnu == pnu))
        linked = db.scalar(select(exists().where(BuildingParcel.parcel_id == parcel.id)))
        if linked:
            parcel.no_building_at = None
        elif pnu in bare_candidates:
            parcel.no_building_at = parcel.no_building_at or stamp
            rep.no_building.append(pnu)
    db.commit()

    try:
        hooks.after_data_change(db)
        db.commit()
        rep.recalculated = True
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.warning("recalculate after district sync failed: %s", type(e).__name__)
        rep.errors.append({"pnu": None, "step": "recalculate", "error": type(e).__name__})

    rep.diff = st.diff(partial=False)
    rep.diff.pop("samples", None)
    rep.diff["truncated"] = bool(rep.truncated)
    # Nothing (or no register) could be queried: the run did not do its job, never "ok". A missing
    # ADDRESS connection alone is fine (the address step only fills addresses that are absent).
    # (a names-only run needs just ADDRESS: missing it leaves `conns` empty -> partial)
    registers_missing = (
        {"BUILDING_REGISTER", "LAND_REGISTER"} & {k.value for k in needed}
    ) & set(rep.missing_connection)
    if rep.status == "ok" and (rep.errors or rep.truncated or not conns or registers_missing or any(
        u["reason"] in ("lookup_failed", "connection_disabled") for u in rep.unmatched
    )):
        rep.status = "partial"

    summary = {
        "district_id": rep.district_id, "status": rep.status, "targets": rep.targets,
        "no_building": len(rep.no_building), "unmatched": len(rep.unmatched),
        "errors": len(rep.errors), "missing_connection": rep.missing_connection,
        "stopped_early": rep.stopped_early, "truncated_lookups": len(rep.truncated),
    }
    for c in conns.values():
        log = db.get(ApiSyncLog, c.log_id)
        log.finished_at = datetime.now(UTC)
        log.ok = c.failures == 0
        log.fetched = c.fetched
        # the reason that disabled the connection wins (it is what the admin must fix)
        log.error = rep.connection_errors.get(c.kind.value) or c.first_error
        log.diff = {**summary, "kind": c.kind.value, "failures": c.failures,
                    "disabled": c.disabled,
                    **{k: v for k, v in rep.diff.items() if not isinstance(v, dict)}}
    write_audit(db, actor_id, "district.sync", f"district:{district_id}", summary)
    db.commit()
    return rep


def _upsert_units(db: Session, rows: list, collective: list[BuildingDTO], seen: set[str],
                  rep: SyncReport, mismatch: dict[str, dict]) -> None:
    """전유 rows -> BuildingUnit (source API), keyed by the 전유부 register PK. A 호 is mapped
    to the lot's only 집합 building, else to the one whose 동명칭 equals the row's exactly;
    otherwise it is counted as unmatched (never guessed). Existing units are updated in place
    (동/호 text), a manual unit with the same 동/호 is left alone, nothing is deleted."""
    exclusive: dict[str, object] = {}
    for r in rows:
        if r.exclusive and r.register_unit_id not in exclusive:
            exclusive[r.register_unit_id] = r
    by_dong = {t.dong_name: t for t in collective if t.dong_name}
    touched: dict[str, Building] = {}
    for rid, r in exclusive.items():
        if rid in seen:
            continue
        seen.add(rid)
        target = collective[0] if len(collective) == 1 else by_dong.get(r.dong) if r.dong else None
        b = target and db.scalar(select(Building).where(Building.register_id == target.register_id))
        if b is None:
            rep.units["unmatched"] += 1
            continue
        touched[b.register_id] = b
        dong, ho = (r.dong or None), (r.ho or None)
        u = db.scalar(select(BuildingUnit).where(
            BuildingUnit.building_id == b.id, BuildingUnit.register_unit_id == rid))
        if u is not None:
            if (u.dong, u.ho) != (dong, ho):
                u.dong, u.ho = dong, ho
                rep.units["updated"] += 1
            else:
                rep.units["unchanged"] += 1
            continue
        manual = db.scalar(select(BuildingUnit.id).where(
            BuildingUnit.building_id == b.id, BuildingUnit.register_unit_id.is_(None),
            BuildingUnit.dong.is_not_distinct_from(dong), BuildingUnit.ho.is_not_distinct_from(ho)))
        if manual is not None:
            rep.units["unchanged"] += 1  # same 호 entered by hand: never duplicated
            continue
        db.add(BuildingUnit(building_id=b.id, dong=dong, ho=ho, register_unit_id=rid,
                            source=Source.API))
        rep.units["created"] += 1
    db.flush()
    for rid, b in touched.items():
        n = int(db.scalar(select(func.count(BuildingUnit.id)).where(BuildingUnit.building_id == b.id)) or 0)
        if b.household_count is not None and n != b.household_count:
            mismatch[rid] = {"register_id": rid, "household_count": b.household_count, "units": n}
        else:
            mismatch.pop(rid, None)


def _lot_hits(items: list, pnu: str) -> list:
    """Results that are exactly this PNU's lot (``juso.on_lot``: bdMgtSn PNU, else the lot fields)."""
    return [a for a in items if on_lot(a, pnu)]


# A bdNm that is only a building-type word is not a name (real run: 221-3 got "다세대").
# Only an exact match of the whole (space-stripped) name is rejected; "신영다세대주택" is kept.
GENERIC_NAMES = frozenset({"다세대", "다세대주택", "단독", "단독주택", "다가구", "다가구주택", "연립",
                           "연립주택", "아파트", "주택", "빌라"})


def _is_generic(name: str) -> bool:
    return "".join(name.split()) in GENERIC_NAMES


def _raw_names(results) -> set[str]:
    return {a.building_name.strip()[:200] for a in results if a.building_name and a.building_name.strip()}


def _distinct_names(results) -> set[str]:
    """Distinct non-blank, non-generic 건물명 of these results (no name / a type word never count)."""
    return {n for n in _raw_names(results) if not _is_generic(n)}


def _count_lot(rep: SyncReport, items: list, pnu: str) -> None:
    hits = _lot_hits(items, pnu)
    n = len(_distinct_names(hits))
    rep.names["lots_searched"] += 1
    rep.names["lots_with_results"] += bool(hits)
    rep.names["lots_with_one_name"] += n == 1
    rep.names["lots_with_several_names"] += n > 1


def _set_name(b: Building, name: str, source: str) -> None:
    b.name = name
    b.name_source = source
    apply_suggestion(b, *suggest_for_building(b))  # the name feeds the villa hint


def _fill_names(db: Session, nameless: list[Building], items: list, pnu: str,
                parcel_id: uuid.UUID, tried: set, filled: set, lot: set, ambiguous: set,
                generic: set) -> None:
    # Only blank, non-MANUAL names reach here (the caller filters): MANUAL / REGISTER / IMPORT
    # names are never overwritten.
    on_lot = db.scalar(select(func.count(BuildingParcel.id)).where(BuildingParcel.parcel_id == parcel_id))
    for b in nameless:
        tried.add(b.id)
        exact_hits = [a for a in items if a.building_mgmt_no and a.building_mgmt_no == b.mgmt_bld_no]
        exact = _distinct_names(exact_hits)
        if _raw_names(exact_hits) and not exact:
            generic.add(b.id)  # only a type word was offered: never written
        if len(exact) == 1:
            _set_name(b, exact.pop(), "API_ADDRESS")
            filled.add(b.id)
            continue
        # owner-approved lot rule (2026-11-27): the lot's ONLY building, and exactly one
        # distinct name among results for this exact 본번-부번 (never neighbouring lots)
        if on_lot != 1:
            continue
        hits = _lot_hits(items, pnu)
        lot_names = _distinct_names(hits)
        if _raw_names(hits) and not lot_names:
            generic.add(b.id)
        if len(lot_names) == 1:
            _set_name(b, lot_names.pop(), "API_ADDRESS_LOT")
            filled.add(b.id)
            lot.add(b.id)
        elif len(lot_names) > 1:
            ambiguous.add(b.id)
    db.flush()


def _all_pages(call, c: _Conn, fn, args: tuple) -> tuple[list, bool]:
    """All items of one lookup. Does not trust the requested page size: keeps going while
    the collected count is below the provider's totalCount and the last page was
    non-empty. Returns (items, truncated) — truncated when MAX_PAGES stopped it early."""
    out: list = []
    page, n = 1, 0
    while True:
        res = call(c, fn, *args, page, PAGE_SIZE)
        n += 1
        out += res.items
        if not res.items:
            return out, False
        if res.total is not None:
            more = len(out) < res.total
            nxt = page + 1
        else:
            more = res.next_page is not None
            nxt = res.next_page
        if not more:
            return out, False
        if n >= MAX_PAGES:
            return out, True
        page = nxt
