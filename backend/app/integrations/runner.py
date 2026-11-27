"""Sync runner: paginate an adapter, upsert parcels/buildings, record a change diff.

Design choices (see task report):
- Each page is fetched in full (with retry) and then upserted and committed on its own, so a
  failure on page N keeps pages 1..N-1. Such a run is logged ``ok=False`` with
  ``diff.partial = True``.
- Rows whose ``source`` is MANUAL/IMPORT are never overwritten by API/MOCK values: empty
  fields may be filled, differing values are recorded as conflicts and left alone.
- The run's source is forced (MOCK for MOCK connections, API otherwise); DTO ``source`` is
  ignored. A MOCK run never touches non-MOCK rows.
- The confirmed ``housing_type`` and all ownership/owner rows are never touched; every
  building created or merged gets its ``housing_type_suggested``/basis/warnings/
  ``name_hint_villa`` recomputed (Task 9B).
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.domain.housing import apply_suggestion, suggest_for_building
from app.integrations import net
from app.integrations.base import (
    AdapterError,
    BuildingDTO,
    ConnectionConfig,
    Page,
    ParcelDTO,
    PublicDataAdapter,
    TransientAdapterError,
)
from app.integrations.redact import describe_error
from app.integrations.templates import connection_params
from app.models import (
    ApiConnection,
    ApiSyncLog,
    Building,
    BuildingParcel,
    Parcel,
    ServiceKind,
    Source,
)
from app.security.crypto import decrypt
from app.services import hooks

logger = logging.getLogger(__name__)

MAX_SAMPLES = 50
_PROTECTED = (Source.MANUAL, Source.IMPORT)
PARCEL_FIELDS = ("address", "jimok", "area_m2")
BUILDING_FIELDS = (
    "mgmt_bld_no", "name", "main_use_name", "etc_use_text", "floors",
    "total_floor_area_m2", "household_count", "dwelling_count",
)


class SyncInProgressError(Exception):
    pass


def sync_lock_key(connection_id: uuid.UUID) -> int:
    digest = hashlib.sha256(b"api-sync:" + connection_id.bytes).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@contextmanager
def sync_guard(db: Session, connection_id: uuid.UUID) -> Iterator[None]:
    """Postgres session-level advisory lock: one sync per connection at a time.

    The lock lives on a dedicated DB connection (not the request session's, which the
    pool may swap between commits) and is always released before that connection returns
    to the pool; if the release cannot be confirmed the connection is discarded.
    """
    key = sync_lock_key(connection_id)
    lock_conn = db.get_bind().engine.connect()
    try:
        got = lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar()
        lock_conn.commit()
        if not got:
            raise SyncInProgressError()
        try:
            yield
        finally:
            try:
                released = lock_conn.execute(
                    text("SELECT pg_advisory_unlock(:k)"), {"k": key}
                ).scalar()
                lock_conn.commit()
                if not released:
                    lock_conn.invalidate()
            except Exception:
                lock_conn.invalidate()
    finally:
        lock_conn.close()


def _norm(v):
    if isinstance(v, Decimal):
        return v.quantize(Decimal("0.01"))
    return v


class _Stats:
    def __init__(self) -> None:
        zero = lambda: {"created": 0, "updated": 0, "unchanged": 0, "conflicts": 0}  # noqa: E731
        self.by_kind = {"parcels": zero(), "buildings": zero()}
        self.duplicates = 0
        self.invalid = 0
        self.links_created = 0
        self.unlinked = 0
        self.samples: list[dict] = []
        self.seen_parcels: set[str] = set()
        self.seen_buildings: set[str] = set()
        self.fetched = 0

    def record(self, kind: str, key: str, change: str, fields: list[str] | None = None) -> None:
        if change != "unchanged" and len(self.samples) < MAX_SAMPLES:
            self.samples.append(
                {"kind": kind, "key": key, "change": change, "fields": sorted(fields or [])}
            )

    def changed_rows(self) -> int:
        return sum(v["created"] + v["updated"] for v in self.by_kind.values())

    def diff(self, partial: bool) -> dict:
        total = {
            k: sum(v[k] for v in self.by_kind.values())
            for k in ("created", "updated", "unchanged", "conflicts")
        }
        return {
            **total,
            "duplicates": self.duplicates,
            "invalid": self.invalid,
            "links_created": self.links_created,
            "unlinked": self.unlinked,
            "partial": partial,
            **self.by_kind,
            "samples": self.samples,
        }


def _merge(
    row, dto, fields: tuple[str, ...], src: Source
) -> tuple[list[str], list[str], bool]:
    """Apply DTO values to an existing row. Returns (changed, conflicts, protected).

    ``src`` is the run's source (MOCK for MOCK connections, API otherwise), never the DTO's.
    MANUAL/IMPORT rows are protected from API runs (empty fields may be filled); a MOCK run
    protects every non-MOCK row completely (no fill, no source switch).
    """
    mock_run = src == Source.MOCK
    protected = row.source != src and (mock_run or row.source in _PROTECTED)
    changed: list[str] = []
    conflicts: list[str] = []
    for f in fields:
        new, old = _norm(getattr(dto, f)), _norm(getattr(row, f))
        if new is None or new == old:
            continue  # an absent API value never erases stored data
        if protected and (old is not None or mock_run):
            conflicts.append(f)
            continue
        setattr(row, f, new)
        changed.append(f)
    if not protected and row.source != src:
        row.source = src
        changed.append("source")
    return changed, conflicts, protected


def _tally(st: _Stats, kind: str, key: str, changed: list[str], conflicts: list[str]) -> None:
    bucket = st.by_kind[kind]
    if conflicts:
        bucket["conflicts"] += len(conflicts)
        st.record(kind, key, "conflict", conflicts)
    if changed:
        bucket["updated"] += 1
        st.record(kind, key, "updated", changed)
    elif not conflicts:
        bucket["unchanged"] += 1


def _upsert_parcels(db: Session, items: list[ParcelDTO], st: _Stats, src: Source) -> None:
    for dto in items:
        if not (len(dto.pnu) == 19 and dto.pnu.isdigit()):
            st.invalid += 1
            continue
        if dto.pnu in st.seen_parcels:
            st.duplicates += 1
            continue
        st.seen_parcels.add(dto.pnu)
        row = db.scalar(select(Parcel).where(Parcel.pnu == dto.pnu))
        if row is None:
            db.add(
                Parcel(
                    pnu=dto.pnu, address=dto.address, jimok=dto.jimok,
                    area_m2=_norm(dto.area_m2), source=src,
                )
            )
            st.by_kind["parcels"]["created"] += 1
            st.record("parcels", dto.pnu, "created")
        else:
            changed, conflicts, _ = _merge(row, dto, PARCEL_FIELDS, src)
            _tally(st, "parcels", dto.pnu, changed, conflicts)
    db.flush()


def _upsert_buildings(
    db: Session, items: list[BuildingDTO], st: _Stats, src: Source
) -> None:
    for dto in items:
        if not dto.register_id or len(dto.register_id) > 64:
            st.invalid += 1
            continue
        if dto.register_id in st.seen_buildings:
            st.duplicates += 1
            continue
        st.seen_buildings.add(dto.register_id)
        row = db.scalar(select(Building).where(Building.register_id == dto.register_id))
        protected = False
        if row is None:
            row = Building(
                register_id=dto.register_id, source=src,
                **{f: _norm(getattr(dto, f)) for f in BUILDING_FIELDS},
            )
            row.name_source = "REGISTER" if row.name else None
            db.add(row)
            db.flush()
            st.by_kind["buildings"]["created"] += 1
            st.record("buildings", dto.register_id, "created")
        else:
            if row.name_source == "MANUAL":
                dto = replace(dto, name=None)  # an admin-typed name is never overwritten
            changed, conflicts, protected = _merge(row, dto, BUILDING_FIELDS, src)
            if "name" in changed:
                row.name_source = "REGISTER"
            _tally(st, "buildings", dto.register_id, changed, conflicts)
        # Suggestion fields only (never the confirmed housing_type), from the row's
        # current values so MANUAL/IMPORT values win over conflicting API values.
        apply_suggestion(row, *suggest_for_building(row))
        if protected:
            continue  # do not alter the parcel links of a manually curated building
        for pnu in dict.fromkeys(dto.parcel_pnus):
            parcel_id = db.scalar(select(Parcel.id).where(Parcel.pnu == pnu))
            if parcel_id is None:
                st.unlinked += 1
                continue
            exists = db.scalar(
                select(BuildingParcel.id).where(
                    BuildingParcel.building_id == row.id, BuildingParcel.parcel_id == parcel_id
                )
            )
            if exists is None:
                db.add(BuildingParcel(building_id=row.id, parcel_id=parcel_id))
                st.links_created += 1
    db.flush()


def run_sync(
    db: Session,
    connection_id: uuid.UUID,
    adapter: PublicDataAdapter,
    *,
    max_retries: int = 3,
    base_delay_s: float = 0.5,
    timeout_s: float = 10,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.monotonic,
    max_runtime_s: float = 300,
    page_size: int = 100,
) -> ApiSyncLog:
    conn = db.get(ApiConnection, connection_id)
    if conn is None:
        raise LookupError("connection not found")
    log = ApiSyncLog(
        connection_id=conn.id, started_at=datetime.now(UTC), ok=None, fetched=0
    )
    db.add(log)
    db.commit()  # the log row must survive any later rollback
    log_id = log.id

    st = _Stats()
    secrets: list[str] = []
    error: str | None = None
    try:
        key = decrypt(conn.key_encrypted) if conn.key_encrypted else ""
        secrets.append(key)
        if conn.service_kind != ServiceKind.MOCK:
            net.validate_outbound_url(conn.endpoint or "")
        cfg = ConnectionConfig(
            provider=conn.provider or "",
            endpoint=conn.endpoint or "",
            api_key=key,
            params=connection_params(conn, timeout_s),
        )
        run_source = Source.MOCK if conn.service_kind == ServiceKind.MOCK else Source.API
        deadline = now() + max_runtime_s

        def fetch(fn, page: int) -> Page:
            attempt = 0
            while True:
                if now() > deadline:
                    raise AdapterError("sync_deadline_exceeded")
                try:
                    return fn(cfg, page, page_size)
                except TransientAdapterError:
                    if attempt >= max_retries:
                        raise
                    sleep(base_delay_s * (2**attempt))
                    attempt += 1

        for fn, upsert in (
            (adapter.fetch_parcels, _upsert_parcels),
            (adapter.fetch_buildings, _upsert_buildings),
        ):
            page: int | None = 1
            while page is not None:
                result = fetch(fn, page)
                st.fetched += len(result.items)
                upsert(db, result.items, st, run_source)
                db.commit()  # keep every completed page
                page = result.next_page
    except Exception as e:  # noqa: BLE001 - every failure must be logged, never raised
        db.rollback()
        error = describe_error(e, secrets)
        logger.warning("sync failed connection=%s error_type=%s", connection_id, type(e).__name__)

    ok = error is None
    recalc_failed = False
    if ok or st.changed_rows() > 0:  # committed rows change the unverified count
        try:
            hooks.after_data_change(db)  # rebuild too: new building-parcel links change the scope
            db.commit()
        except Exception as e:  # noqa: BLE001
            db.rollback()
            recalc_failed = True
            logger.warning("recalculate after sync failed: %s", type(e).__name__)

    diff = st.diff(partial=(not ok) and st.changed_rows() > 0)
    if recalc_failed:
        diff["recalculate_failed"] = True
    log = db.get(ApiSyncLog, log_id)
    log.finished_at = datetime.now(UTC)
    log.ok = ok
    log.fetched = st.fetched
    log.error = error
    log.diff = diff
    db.commit()
    return log
