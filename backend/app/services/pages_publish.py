"""GitHub Pages snapshot of the public dashboard (docs/21).

The published document is the anonymous public summary (``app.api.public.build_summary``, the
same allow-listed ``PublicSummary`` model) wrapped in a small envelope:

    {"schema_version": 1, "generated_at": ..., "policy": {"approved": .., "provisional": ..},
     "mock_data": false, "summary": {...PublicSummary...}}

Rules that do NOT depend on the operator's .env:
- small-cell suppression is at least ``PAGES_MIN_CELL_FLOOR`` (5): max(PUBLIC_MIN_CELL, 5);
- test (MOCK) data is never published: a summary whose data_source is MOCK or MIXED, or whose
  snapshot has the MOCK_DATA_PRESENT blocker, is refused.

Serialization is canonical (sorted keys, 2-space indent, UTF-8, trailing newline) so the dry run
and the confirmed publish produce byte-identical files: the confirm step sends back the dry run's
``generated_at`` and ``sha256``; the publish rebuilds the document with that ``generated_at`` and
refuses (``preview_stale``) unless the bytes hash to the confirmed value.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.public import build_summary
from app.config import get_settings
from app.integrations import github_pages
from app.models import ApiConnection, AuditLog, ServiceKind
from app.security.crypto import decrypt
from app.services.consent_service import effective_result, latest_snapshot

SCHEMA_VERSION = 1
PAGES_MIN_CELL_FLOOR = 5
PREVIEW_MAX_AGE = timedelta(minutes=15)
MOCK_SOURCES = ("MOCK", "MIXED")
AUDIT_PUBLISH = "pages.publish"
AUDIT_PREVIEW = "pages.preview"
AUDIT_TOKEN = "pages.token"
# keys allowed at the top level of the published document (the summary itself is the
# PublicSummary model, checked by the leak tests)
ENVELOPE_KEYS = frozenset({"schema_version", "generated_at", "policy", "mock_data", "summary"})


def pages_min_cell() -> int:
    explicit = int(get_settings().pages_min_cell)
    if explicit >= 1:  # operator decision (PAGES_MIN_CELL): may go below the 5 floor, e.g. 1 = show every count
        return explicit
    return max(int(get_settings().public_min_cell), PAGES_MIN_CELL_FLOOR)


def floor_minute(t: datetime) -> datetime:
    return t.astimezone(UTC).replace(second=0, microsecond=0)


def build_document(db: Session, generated_at: datetime) -> tuple[dict, list[str]]:
    """(document, refusal codes). An empty refusal list means it may be published."""
    summary = build_summary(db, min_cell=pages_min_cell())
    snap = latest_snapshot(db)
    res = effective_result(snap.result) if snap is not None else {}
    policy = res.get("policy") or {}
    mock = summary["data_source"] in MOCK_SOURCES or "MOCK_DATA_PRESENT" in (res.get("blockers") or [])
    refusals: list[str] = []
    if mock:
        refusals.append("mock_data_present")
    if snap is None:
        refusals.append("no_snapshot")
    doc = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": floor_minute(generated_at).isoformat(),
        "policy": {
            "approved": policy.get("approved") is True,
            # no snapshot = nothing official: provisional
            "provisional": bool(res.get("provisional", True)),
        },
        "mock_data": mock,
        "summary": summary,
    }
    return doc, refusals


def serialize(doc: dict) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def sha256_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def target() -> github_pages.Target:
    s = get_settings()
    return github_pages.Target(repo=s.pages_repo, branch=s.pages_branch, path=s.pages_path)


def token_row(db: Session) -> ApiConnection | None:
    return db.scalars(
        select(ApiConnection)
        .where(ApiConnection.service_kind == ServiceKind.GITHUB_PAGES)
        .order_by(ApiConnection.created_at.desc(), ApiConnection.id)
        .limit(1)
    ).first()


def token_source(db: Session) -> str | None:
    """"STORED" (encrypted in the DB), "ENV" (GITHUB_PAGES_TOKEN) or None. Never the token."""
    row = token_row(db)
    if row is not None and row.key_encrypted:
        return "STORED"
    if get_settings().github_pages_token:
        return "ENV"
    return None


def resolve_token(db: Session) -> str:
    row = token_row(db)
    if row is not None and row.key_encrypted:
        try:
            return decrypt(row.key_encrypted)
        except Exception:  # noqa: BLE001 - rotated/wrong encryption key: never surface details
            raise github_pages.GithubPublishError("stored_token_unreadable") from None
    return get_settings().github_pages_token or ""


def last_published(db: Session) -> dict | None:
    """The latest successful publish (from the audit log): when, and the file's sha256."""
    rows = db.scalars(
        select(AuditLog).where(AuditLog.action == AUDIT_PUBLISH)
        .order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(50)
    )
    for row in rows:
        d = row.detail or {}
        if d.get("ok") is True:
            return {"at": row.at, "sha256": d.get("sha256"), "commit": d.get("commit"),
                    "generated_at": d.get("generated_at"), "unchanged": bool(d.get("unchanged"))}
    return None


def parse_confirmed_generated_at(value: str, now: datetime) -> datetime:
    """The dry run's generated_at, accepted only when it is a whole minute, not in the future and
    at most PREVIEW_MAX_AGE old (a stale preview must be looked at again)."""
    try:
        t = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("invalid_generated_at") from None
    if t.tzinfo is None or t != floor_minute(t):
        raise ValueError("invalid_generated_at")
    if t > now or now - t > PREVIEW_MAX_AGE:
        raise ValueError("preview_stale")
    return t
