"""Explicit admin action (D'): 공유지연명정보 reference for every 편입 필지 of a district — COUNTS ONLY.

- V-World ``cnrdlnList`` through the LAND_REGISTER connection (same key + domain), only when its
  last connection test succeeded; never part of the routine district sync.
- Per parcel ALL pages are read; only ``co_owner_count`` (distinct 공유인일련번호) and the
  소유구분 class are kept. Nothing per co-owner is stored, logged or returned; no Owner /
  Ownership row is ever created. "No data" (V-World has no 공유지연명 for the lot) is stored as
  checked (ref_at + source) with NULL count/class — never guessed.
- Transient errors (5xx, non-JSON 200, SYSTEM_ERROR) are retried with backoff (Retry-After
  honoured, capped); the breaker counts failed LOGICAL calls; Fatal (key/quota) stops the run.
- The values are a reference for warnings/hints (data_checks ``co_owner_count_mismatch``,
  ``public_land_private_owner``) and NEVER a calculation input: no recalculation is triggered.
- ``dry_run`` writes nothing but the audit row. Audit carries counts only (no PNU, no codes).
"""
from __future__ import annotations

import time
import uuid
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.integrations import net
from app.integrations.base import ConnectionConfig, FatalAdapterError, TransientAdapterError
from app.integrations.co_owner import CoOwnerAdapter, co_owner_endpoint
from app.integrations.redact import describe_error
from app.integrations.templates import connection_params
from app.models import District, DistrictParcel, Parcel
from app.models.assets import OWNER_REF_SOURCE
from app.security.crypto import decrypt
from app.services.parcel_shapes import _land_connection

BREAKER_THRESHOLD = 5
RETRY_AFTER_CAP_S = 60.0


def fetch_co_owner_refs(
    db: Session,
    district_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    *,
    dry_run: bool = True,
    adapter: CoOwnerAdapter | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.monotonic,
    max_retries: int = 3,
    base_delay_s: float = 2.0,
    timeout_s: float = 10,
    max_runtime_s: float = 1800,
) -> dict:
    if db.get(District, district_id) is None:
        raise LookupError("district not found")
    rep: dict = {
        "district_id": str(district_id), "dry_run": dry_run, "status": "ok", "targets": 0,
        "processed": 0, "found": 0, "no_data": 0, "updated": 0, "would_update": 0,
        "unchanged": 0, "by_class": {}, "unknown_codes": [], "errors": [],
    }
    targets = db.execute(
        select(Parcel.id, Parcel.pnu).join(DistrictParcel, DistrictParcel.parcel_id == Parcel.id)
        .where(DistrictParcel.district_id == district_id).order_by(Parcel.pnu)
    ).all()
    rep["targets"] = len(targets)
    row = _land_connection(db)
    if row is None:
        rep["status"] = "connection_not_ready"
        return rep
    try:
        key = decrypt(row.key_encrypted)
        net.validate_outbound_url(co_owner_endpoint(row.endpoint or ""))
    except Exception as e:  # noqa: BLE001 - unreadable key / unsafe endpoint: nothing is called
        rep["status"] = "connection_not_ready"
        rep["errors"].append({"pnu": None, "error": describe_error(e, [])})
        return rep
    secrets = [key]
    cfg = ConnectionConfig(provider=row.provider or "", endpoint=row.endpoint or "", api_key=key,
                           params=connection_params(row, timeout_s))
    adapter = adapter or CoOwnerAdapter()
    deadline = now() + max_runtime_s
    consecutive = 0
    unknown: set[str] = set()

    for parcel_id, pnu in targets:
        if now() > deadline:
            rep["status"] = "deadline_exceeded"
            break
        rep["processed"] += 1
        attempt = 0
        try:
            while True:
                try:
                    ref = adapter.fetch_co_owners(cfg, pnu)
                    consecutive = 0
                    break
                except Exception as e:
                    if isinstance(e, TransientAdapterError) and attempt < max_retries:
                        delay = base_delay_s * (2 ** attempt)
                        ra = getattr(e, "retry_after", None)
                        if ra:
                            delay = max(delay, min(float(ra), RETRY_AFTER_CAP_S))
                        sleep(delay)  # retries never count toward the breaker
                        attempt += 1
                        continue
                    if not isinstance(e, FatalAdapterError):
                        consecutive += 1  # one failed logical call
                    raise
        except Exception as e:  # noqa: BLE001
            rep["errors"].append({"pnu": pnu, "error": describe_error(e, secrets)})
            if isinstance(e, FatalAdapterError) or consecutive >= BREAKER_THRESHOLD:
                rep["status"] = "stopped"
                break
            continue
        if ref is None:
            rep["no_data"] += 1
            count, cls = None, None
        else:
            rep["found"] += 1
            count, cls = ref.co_owner_count, ref.ownership_class
            rep["by_class"][cls] = rep["by_class"].get(cls, 0) + 1
            if cls == "UNKNOWN":
                unknown.update(ref.raw_codes)  # kept in the report only, for the mapping
        parcel = db.get(Parcel, parcel_id)
        same = (parcel.parcel_owner_ref_source == OWNER_REF_SOURCE
                and parcel.parcel_co_owner_count == count and parcel.parcel_ownership_class == cls)
        if same:
            rep["unchanged"] += 1
        elif dry_run:
            rep["would_update"] += 1
        else:
            rep["updated"] += 1
        if not dry_run:  # also refreshes "checked at" of an unchanged lot
            parcel.parcel_co_owner_count = count
            parcel.parcel_ownership_class = cls
            parcel.parcel_owner_ref_at = func.now()
            parcel.parcel_owner_ref_source = OWNER_REF_SOURCE
            db.flush()

    rep["unknown_codes"] = sorted(unknown)
    if rep["status"] == "ok" and rep["errors"]:
        rep["status"] = "partial"
    write_audit(db, actor_id, "connections.co_owner_ref.fetch", f"district:{district_id}", {
        "dry_run": dry_run, "status": rep["status"], "targets": rep["targets"],
        "processed": rep["processed"], "found": rep["found"], "no_data": rep["no_data"],
        "updated": rep["updated"], "would_update": rep["would_update"],
        "unchanged": rep["unchanged"], "errors": len(rep["errors"]),
    })
    db.flush()
    return rep
