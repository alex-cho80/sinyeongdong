"""District sync: fill the OFFICIAL 편입 필지 (DistrictParcel rows) from public registers.

Per target PNU (in PNU order):
  1. 토지대장 (LAND_REGISTER)    -> jimok / area / jibun address (fills, never overwrites
                                    MANUAL/IMPORT values; conflicts recorded)
  2. 건축HUB 표제부 + 부속지번   -> Building rows (source API) linked to every lot they stand on
  3. 주소 (ADDRESS)              -> only when the Parcel still has no address; accepted only if
                                    exactly one result is this PNU's lot
The system never discovers zone parcels by address search or radius: no DistrictParcel
rows -> ``no_target_parcels`` and zero outbound calls.

Upserts reuse the runner's rules (``_upsert_parcels``/``_upsert_buildings``), which also
recompute housing-type suggestions. One PNU's failure never aborts the run. Voter units
are rebuilt and rates recalculated ONCE at the end.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime

from sqlalchemy import exists, select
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
from app.integrations.bld_hub import pnu_to_query
from app.integrations.juso import match_address
from app.integrations.redact import describe_error
from app.integrations.registry import get_adapter
from app.integrations.runner import _Stats, _upsert_buildings, _upsert_parcels
from app.integrations.templates import connection_params
from app.models import (
    ApiConnection,
    ApiSyncLog,
    BuildingParcel,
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
PAGE_SIZE = 100
MAX_PAGES = 50  # per lookup; hitting it is reported as ``truncated`` (never silent)
BREAKER_THRESHOLD = 5  # consecutive failed calls -> connection unusable for the run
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
    truncated: list[dict] = field(default_factory=list)  # {pnu, step}: page cap hit
    no_building: list[str] = field(default_factory=list)
    unmatched: list[dict] = field(default_factory=list)  # {pnu, step, reason}
    errors: list[dict] = field(default_factory=list)  # {pnu, step, error} (scrubbed)
    diff: dict = field(default_factory=dict)
    recalculated: bool = False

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
    base_delay_s: float = 0.5,
    timeout_s: float = 10,
    max_runtime_s: float = 1800,
) -> SyncReport:
    if db.get(District, district_id) is None:
        raise LookupError("district not found")
    rep = SyncReport(district_id=str(district_id))
    targets = db.execute(
        select(Parcel.id, Parcel.pnu)
        .join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == district_id)
        .order_by(Parcel.pnu)
    ).all()
    rep.targets = len(targets)
    if not targets:
        rep.status = "no_target_parcels"
        return rep

    secrets: list[str] = []
    conns: dict[ServiceKind, _Conn] = {}
    for kind in KINDS:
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

    def call(c: _Conn, fn, *args):
        """One logical request with retry/backoff on transient errors and a breaker:
        BREAKER_THRESHOLD consecutive failed calls (any error class, retries included)
        make the connection Fatal for the rest of the run; any success resets it."""
        attempt = 0
        while True:
            if c.disabled:
                raise FatalAdapterError("connection_disabled_for_run")
            if now() > deadline:
                raise AdapterError("sync_deadline_exceeded")
            try:
                out = fn(c.cfg, *args)
            except Exception as e:  # noqa: BLE001 - every failed call counts
                c.consecutive += 1
                if isinstance(e, FatalAdapterError):
                    raise
                if c.consecutive >= BREAKER_THRESHOLD:
                    raise FatalAdapterError(
                        f"circuit_open:{BREAKER_THRESHOLD}_consecutive_failures"
                        f" (last {describe_error(e, secrets)})"
                    ) from None
                if not isinstance(e, TransientAdapterError) or attempt >= max_retries:
                    raise
                sleep(base_delay_s * (2**attempt))
                attempt += 1
                continue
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
        if c and not c.disabled:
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
        if c and not c.disabled:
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

        # 3. address, only when still missing
        c = conns.get(ServiceKind.ADDRESS)
        parcel = db.scalar(select(Parcel).where(Parcel.pnu == pnu))
        keyword = (land_dto.address if land_dto else None) or plat_plc
        if c and not c.disabled and parcel is not None and parcel.address is None and keyword:
            try:
                page = call(c, c.adapter.search, keyword, 1, 20)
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

    # 나대지 marker: a successful lookup with no own register AND no building linked at all
    stamp = datetime.now(UTC)
    for _parcel_id, pnu in targets:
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
    registers_missing = {"BUILDING_REGISTER", "LAND_REGISTER"} & set(rep.missing_connection)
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
