"""API connection settings. The API key is write-only: it is encrypted at rest and never
returned (only ``key_masked`` / ``has_key``), audited, logged or placed in error text."""

import logging
import re
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.integrations import net
from app.integrations.base import (
    ConnectionConfig,
    NoAdapterError,
    PublicDataAdapter,
    TestResult,
    UnsafeEndpointError,
)
from app.integrations.redact import describe_error, scrub
from app.integrations.registry import get_adapter
from app.integrations.runner import SyncInProgressError, run_sync, sync_guard
from app.integrations.templates import EXTRA_PARAM_KEYS, VERIFIED_TEMPLATES, connection_params
from app.models import ApiConnection, ApiSyncLog, Building, BuildingParcel, ServiceKind, User
from app.services.sync_service import district_sync_lock_id, sync_district
from app.schemas.connections import (
    ConnectionCreate,
    ConnectionOut,
    ConnectionUpdate,
    EnabledBody,
    SyncLogOut,
    TestResultOut,
)
from app.security.crypto import decrypt, encrypt, mask
from app.security.rbac import Role, require_role

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/connections", tags=["admin-connections"])

READ = require_role(
    Role.ADMIN, Role.DATA_ENTRY, Role.CONSENT_REVIEWER, Role.READ_ONLY, Role.SUPER_ADMIN
)
SUPER = require_role(Role.SUPER_ADMIN)
OPERATE = require_role(Role.ADMIN, Role.SUPER_ADMIN)

TEST_TIMEOUT_S = 10
DEFAULT_MOCK_ENDPOINT = "mock://local"
# A dotted hostname with an alphabetic TLD, or exactly the bare name `localhost`
# (case-insensitive): V-World development keys are registered with service URL
# `localhost`. No other single-label name; never a scheme, port, path or credentials.
_HOSTNAME = re.compile(
    r"(?i:localhost)"
    r"|(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}"
)


def _err(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail=code)


def _get(db: Session, connection_id: uuid.UUID) -> ApiConnection:
    conn = db.get(ApiConnection, connection_id)
    # the GitHub Pages token row is managed only by /api/admin/publish/* (docs/21)
    if conn is None or conn.service_kind == ServiceKind.GITHUB_PAGES:
        raise _err(404, "connection_not_found")
    return conn


def _plain_key(conn: ApiConnection) -> str:
    if not conn.key_encrypted:
        return ""
    try:
        return decrypt(conn.key_encrypted)
    except Exception:  # wrong/rotated encryption key: never surface details
        raise _err(422, "stored_key_unreadable") from None


def _out(conn: ApiConnection) -> ConnectionOut:
    masked = None
    if conn.key_encrypted:
        try:
            masked = mask(decrypt(conn.key_encrypted))
        except Exception:
            masked = "****"
    return ConnectionOut(
        id=conn.id, service_kind=conn.service_kind.value, provider=conn.provider,
        service_name=conn.service_name, dataset_ref=conn.dataset_ref, endpoint=conn.endpoint,
        key_masked=masked, has_key=bool(conn.key_encrypted),
        extra_params=dict(conn.extra_params or {}), status=conn.status,
        last_test_at=conn.last_test_at, last_test_ok=conn.last_test_ok,
        last_test_message=conn.last_test_message, enabled=conn.enabled,
        created_at=conn.created_at, updated_at=conn.updated_at,
    )


def _check_endpoint(kind: ServiceKind, endpoint: str | None) -> str:
    """Static validation (no DNS). Returns the endpoint to store."""
    if kind == ServiceKind.GITHUB_PAGES:
        raise _err(422, "use_publish_settings")  # token entry: POST /api/admin/publish/token
    if kind == ServiceKind.MOCK:
        if endpoint in (None, ""):
            return DEFAULT_MOCK_ENDPOINT
        if not endpoint.startswith("mock://") or any(c in endpoint for c in "?#@ "):
            raise _err(422, "invalid_endpoint")
        return endpoint
    if not endpoint:
        raise _err(422, "invalid_endpoint")
    try:
        net.check_url_syntax(endpoint)
    except UnsafeEndpointError:
        raise _err(422, "invalid_endpoint") from None
    parts = urlsplit(endpoint)
    if parts.query or parts.fragment:
        # keys belong in api_key, never in the URL (it is returned in responses)
        raise _err(422, "invalid_endpoint")
    return endpoint


def _check_extra(kind: ServiceKind, extra, keys: list[str]) -> dict:
    """Allow-listed, non-secret provider settings. Only LAND_REGISTER may carry
    ``domain`` (V-World keys are bound to the domain registered with the key): a bare
    hostname, no scheme/path/port, and never containing the API key."""
    if extra is None or extra == {}:
        return {}
    allowed = EXTRA_PARAM_KEYS.get(kind, ())
    if not isinstance(extra, dict) or not set(extra) <= set(allowed):
        raise _err(422, "invalid_extra_params")
    out = {}
    for k, v in extra.items():
        if not isinstance(v, str) or not _HOSTNAME.fullmatch(v.strip()):
            raise _err(422, "invalid_extra_params")
        v = v.strip()
        if any(key and key.strip().lower() in v.lower() for key in keys):
            raise _err(422, "invalid_extra_params")
        out[k] = v
    return out


def _adapter(conn: ApiConnection) -> PublicDataAdapter:
    try:
        return get_adapter(conn.service_kind, conn.provider)
    except NoAdapterError:
        raise _err(422, "no_adapter_for_service_kind") from None


def _check_outbound(conn: ApiConnection) -> None:
    if conn.service_kind == ServiceKind.MOCK:
        return
    try:
        net.validate_outbound_url(conn.endpoint or "")
    except UnsafeEndpointError:
        raise _err(422, "unsafe_endpoint") from None


# ---- reads ---------------------------------------------------------------------
@router.get("/templates")
def list_templates(_: User = Depends(READ)) -> list[dict]:
    """Templates for services verified in docs/04 only (no keys, no unverified entries)."""
    return [t.public() for t in VERIFIED_TEMPLATES]


@router.get("", response_model=list[ConnectionOut])
def list_connections(_: User = Depends(READ), db: Session = Depends(get_session)):
    rows = db.scalars(select(ApiConnection)
                      .where(ApiConnection.service_kind != ServiceKind.GITHUB_PAGES)
                      .order_by(ApiConnection.created_at, ApiConnection.id))
    return [_out(c) for c in rows]


@router.get("/{connection_id}/logs", response_model=list[SyncLogOut])
def list_logs(
    connection_id: uuid.UUID, _: User = Depends(READ), db: Session = Depends(get_session)
):
    _get(db, connection_id)
    return db.scalars(
        select(ApiSyncLog)
        .where(ApiSyncLog.connection_id == connection_id)
        .order_by(ApiSyncLog.started_at.desc(), ApiSyncLog.id)
        .limit(50)
    ).all()


# ---- writes (SUPER_ADMIN) ------------------------------------------------------------
@router.post("", response_model=ConnectionOut, status_code=201)
def create_connection(
    body: ConnectionCreate, actor: User = Depends(SUPER), db: Session = Depends(get_session)
):
    endpoint = _check_endpoint(body.service_kind, body.endpoint)
    if body.service_kind != ServiceKind.MOCK and body.api_key is None:
        raise _err(422, "api_key_required")
    extra = _check_extra(
        body.service_kind, body.extra_params,
        [body.api_key.get_secret_value()] if body.api_key else [],
    )
    conn = ApiConnection(
        service_kind=body.service_kind, provider=body.provider,
        service_name=body.service_name, dataset_ref=body.dataset_ref, endpoint=endpoint,
        key_encrypted=encrypt(body.api_key.get_secret_value()) if body.api_key else None,
        extra_params=extra or None, enabled=body.enabled,
    )
    db.add(conn)
    db.flush()
    write_audit(
        db, actor.id, "connection.create", f"connection:{conn.id}",
        {"service_kind": conn.service_kind.value, "has_key": conn.key_encrypted is not None},
    )
    db.commit()
    return _out(conn)


@router.put("/{connection_id}", response_model=ConnectionOut)
def update_connection(
    connection_id: uuid.UUID,
    body: ConnectionUpdate,
    actor: User = Depends(SUPER),
    db: Session = Depends(get_session),
):
    conn = _get(db, connection_id)
    changes = body.model_dump(exclude_unset=True, exclude={"api_key"})
    if changes.get("service_kind", ...) is None or changes.get("service_name", ...) is None:
        raise _err(422, "invalid_field")
    kind = changes.get("service_kind") or conn.service_kind
    if "endpoint" in changes or "service_kind" in changes:
        changes["endpoint"] = _check_endpoint(kind, changes.get("endpoint", conn.endpoint))
    key_changed = body.api_key is not None
    extra_changed = False
    if "extra_params" in changes or "service_kind" in changes:
        keys = [body.api_key.get_secret_value()] if key_changed else []
        if conn.key_encrypted:
            keys.append(_plain_key(conn))
        new_extra = _check_extra(kind, changes.get("extra_params", conn.extra_params), keys)
        extra_changed = new_extra != (conn.extra_params or {})
        changes["extra_params"] = new_extra or None
    # A stored key must never follow a change of destination: re-enter it.
    # (extra_params.domain is not a destination host: it only resets the test status.)
    destination_changed = any(
        k in changes and changes[k] != getattr(conn, k)
        for k in ("endpoint", "provider", "service_kind")
    )
    if kind != ServiceKind.MOCK and not key_changed and (
        destination_changed or not conn.key_encrypted
    ):
        raise _err(422, "api_key_required")
    for k, v in changes.items():
        setattr(conn, k, v)
    if key_changed:
        conn.key_encrypted = encrypt(body.api_key.get_secret_value())
    if key_changed or destination_changed or extra_changed:
        conn.status = "UNTESTED"
        conn.last_test_at = conn.last_test_ok = conn.last_test_message = None
    db.flush()
    write_audit(
        db, actor.id, "connection.update", f"connection:{conn.id}",
        {"fields": sorted(changes), "key_changed": key_changed},
    )
    db.commit()
    return _out(conn)


# ---- operate (ADMIN+) ------------------------------------------------------------------
@router.patch("/{connection_id}/enabled", response_model=ConnectionOut)
def set_enabled(
    connection_id: uuid.UUID,
    body: EnabledBody,
    actor: User = Depends(OPERATE),
    db: Session = Depends(get_session),
):
    conn = _get(db, connection_id)
    conn.enabled = body.enabled
    db.flush()
    write_audit(
        db, actor.id, "connection.enabled", f"connection:{conn.id}", {"enabled": body.enabled}
    )
    db.commit()
    return _out(conn)


@router.post("/{connection_id}/test", response_model=TestResultOut)
def test_connection(
    connection_id: uuid.UUID, actor: User = Depends(OPERATE), db: Session = Depends(get_session)
):
    conn = _get(db, connection_id)
    adapter = _adapter(conn)
    _check_outbound(conn)
    key = _plain_key(conn)
    cfg = ConnectionConfig(
        provider=conn.provider or "", endpoint=conn.endpoint or "", api_key=key,
        params=connection_params(conn, TEST_TIMEOUT_S),
    )
    t0 = time.monotonic()
    try:
        result = adapter.test_connection(cfg)
    except Exception as e:  # noqa: BLE001
        result = TestResult(False, describe_error(e, [key]), int((time.monotonic() - t0) * 1000))
    message = scrub(result.message, [key])[:500]
    conn.last_test_at = datetime.now(UTC)
    conn.last_test_ok = result.ok
    conn.last_test_message = message
    conn.status = "OK" if result.ok else "FAILED"
    db.flush()
    write_audit(db, actor.id, "connection.test", f"connection:{conn.id}", {"ok": result.ok})
    db.commit()
    return TestResultOut(ok=result.ok, message=message, latency_ms=result.latency_ms)


@router.post("/{connection_id}/sync", response_model=SyncLogOut)
def sync_connection(
    connection_id: uuid.UUID, actor: User = Depends(OPERATE), db: Session = Depends(get_session)
):
    conn = _get(db, connection_id)
    if not conn.enabled:
        raise _err(409, "connection_disabled")
    adapter = _adapter(conn)
    if getattr(adapter, "district_only", False):
        # per-PNU registers: only POST /sync-district/{id} (official target parcels) applies
        raise _err(422, "use_district_sync")
    _check_outbound(conn)
    try:
        with sync_guard(db, conn.id):
            log = run_sync(db, conn.id, adapter)
    except SyncInProgressError:
        raise _err(409, "sync_in_progress") from None
    write_audit(
        db, actor.id, "connection.sync", f"connection:{conn.id}",
        {"ok": log.ok, "fetched": log.fetched, "log_id": str(log.id)},
    )
    db.commit()
    return log


@router.post("/sync-district/{district_id}")
def sync_district_endpoint(
    district_id: uuid.UUID, actor: User = Depends(OPERATE), db: Session = Depends(get_session)
) -> dict:
    """Fill the district's OFFICIAL target parcels (DistrictParcel rows) from the enabled
    ADDRESS / BUILDING_REGISTER / LAND_REGISTER connections. Never discovers parcels."""
    try:
        with sync_guard(db, district_sync_lock_id()):
            report = sync_district(db, district_id, actor.id)
    except SyncInProgressError:
        raise _err(409, "sync_in_progress") from None
    except LookupError:
        raise _err(404, "district_not_found") from None
    return report.to_dict()


@router.post("/fill-building-names/{district_id}")
def fill_building_names_endpoint(
    district_id: uuid.UUID,
    building_id: uuid.UUID | None = None,
    actor: User = Depends(OPERATE),
    db: Session = Depends(get_session),
) -> dict:
    """Re-run only the building-name step (ADDRESS connection): a BLANK, non-manual name is
    filled on an exact building management number match (API_ADDRESS), else by the owner-approved
    lot-unique rule (API_ADDRESS_LOT, docs/04 §1).
    ``building_id`` limits it to that building's listed parcels. Same lock as the sync."""
    parcel_ids = None
    if building_id is not None:
        if db.get(Building, building_id) is None:
            raise _err(404, "building_not_found")
        parcel_ids = set(db.scalars(
            select(BuildingParcel.parcel_id).where(BuildingParcel.building_id == building_id)))
    try:
        with sync_guard(db, district_sync_lock_id()):
            report = sync_district(db, district_id, actor.id, steps={"names"},
                                   parcel_ids=parcel_ids)
    except SyncInProgressError:
        raise _err(409, "sync_in_progress") from None
    except LookupError:
        raise _err(404, "district_not_found") from None
    return report.to_dict()


@router.post("/fetch-co-owner-ref/{district_id}")
def fetch_co_owner_ref_endpoint(
    district_id: uuid.UUID,
    apply: bool = Query(default=False),
    actor: User = Depends(OPERATE),
    db: Session = Depends(get_session),
) -> dict:
    """(D') 공유지연명정보 reference (V-World cnrdlnList, LAND_REGISTER connection tested OK): per
    편입 필지 only the 공유인 count and the 소유구분 class. Dry run unless ``apply=true``. Never
    creates owners, never a calculation input. Audited with counts only. Same lock as the sync."""
    from app.services.co_owner_ref import fetch_co_owner_refs

    try:
        with sync_guard(db, district_sync_lock_id()):
            rep = fetch_co_owner_refs(db, district_id, actor.id, dry_run=not apply)
            db.commit()
    except SyncInProgressError:
        raise _err(409, "sync_in_progress") from None
    except LookupError:
        db.rollback()
        raise _err(404, "district_not_found") from None
    except BaseException:
        db.rollback()
        raise
    return rep
