"""공개 화면 갱신: publish the anonymous public summary to GitHub Pages (docs/21).

- ADMIN / SUPER_ADMIN, full (MFA) session, CSRF on every POST, every step audited.
- Two steps: ``POST /preview`` (dry run: the exact JSON, its sha256, refusals) and
  ``POST /publish`` with the preview's ``generated_at`` + ``sha256`` (explicit confirm).
- The GitHub token is write-only: ``POST /token`` (SUPER_ADMIN) stores it Fernet-encrypted in an
  ``api_connections`` row of kind GITHUB_PAGES; no endpoint ever returns it (only ``token_source``).
"""
from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.db import get_session
from app.integrations import github_pages
from app.models import ApiConnection, ServiceKind, User
from app.security.crypto import encrypt
from app.security.rbac import Role, require_role
from app.services import pages_publish as pp

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/publish", tags=["admin-publish"])

OPERATE = require_role(Role.ADMIN, Role.SUPER_ADMIN)
SUPER = require_role(Role.SUPER_ADMIN)

_publish_lock = threading.Lock()


class ConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generated_at: str = Field(max_length=40)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class TokenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # a fine-grained PAT (Contents: write on the one repository); never echoed back
    token: SecretStr = Field(min_length=20, max_length=400)


def _target_view() -> dict:
    t = pp.target()
    return {"repo": t.repo, "branch": t.branch, "path": t.path}


def _status(db: Session) -> dict:
    return {
        "target": _target_view(),
        "token_configured": pp.token_source(db) is not None,
        "token_source": pp.token_source(db),
        "min_cell": pp.pages_min_cell(),
        "last_published": pp.last_published(db),
        "breaker": github_pages.breaker.state(),
    }


@router.get("/status")
def publish_status(_: User = Depends(OPERATE), db: Session = Depends(get_session)) -> dict:
    return _status(db)


@router.post("/preview")
def publish_preview(actor: User = Depends(OPERATE), db: Session = Depends(get_session)) -> dict:
    """Dry run: nothing leaves the server. Returns the exact bytes that a confirm would publish."""
    doc, refusals = pp.build_document(db, datetime.now(UTC))
    content = pp.serialize(doc)
    digest = pp.sha256_of(content)
    write_audit(db, actor.id, pp.AUDIT_PREVIEW, "pages:preview",
                {"sha256": digest, "refusals": refusals, "generated_at": doc["generated_at"]})
    db.commit()
    return {
        "generated_at": doc["generated_at"],
        "sha256": digest,
        "content": content.decode("utf-8"),
        "publishable": not refusals,
        "refusals": refusals,
        "target": _target_view(),
        "min_cell": pp.pages_min_cell(),
    }


def _fail(db: Session, actor: User, status: int, code: str, extra: dict | None = None) -> HTTPException:
    write_audit(db, actor.id, pp.AUDIT_PUBLISH, "pages:publish",
                {"ok": False, "error": code, **(extra or {})})
    db.commit()
    return HTTPException(status_code=status, detail=code)


@router.post("")
def publish(body: ConfirmBody, actor: User = Depends(OPERATE),
            db: Session = Depends(get_session)) -> dict:
    if not _publish_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="publish_in_progress")
    try:
        now = datetime.now(UTC)
        try:
            generated_at = pp.parse_confirmed_generated_at(body.generated_at, now)
        except ValueError as e:
            raise _fail(db, actor, 409, str(e)) from None
        doc, refusals = pp.build_document(db, generated_at)
        if refusals:
            raise _fail(db, actor, 422, refusals[0], {"refusals": refusals})
        content = pp.serialize(doc)
        digest = pp.sha256_of(content)
        if digest != body.sha256:
            # the data (or the snapshot) changed since the dry run: look at it again
            raise _fail(db, actor, 409, "preview_stale")
        try:
            token = pp.resolve_token(db)
            result = github_pages.publish_file(
                pp.target(), token, content,
                f"공개 화면 갱신 {doc['generated_at']} (sha256 {digest[:12]})")
        except github_pages.GithubPublishError as e:
            status = {"token_not_configured": 409, "stored_token_unreadable": 422,
                      "circuit_open": 503}.get(e.code, 502)
            logger.warning("pages publish failed: %s", e.code)  # the code only, never a token
            raise _fail(db, actor, status, e.code, {"sha256": digest}) from None
        write_audit(db, actor.id, pp.AUDIT_PUBLISH, "pages:publish", {
            "ok": True, "sha256": digest, "generated_at": doc["generated_at"],
            "unchanged": result.unchanged, "commit": (result.commit_sha or "")[:12] or None,
        })
        db.commit()
        return {"ok": True, "unchanged": result.unchanged, "sha256": digest,
                "generated_at": doc["generated_at"], "commit": result.commit_sha,
                "status": _status(db)}
    finally:
        _publish_lock.release()


@router.post("/token")
def set_token(body: TokenBody, actor: User = Depends(SUPER),
              db: Session = Depends(get_session)) -> dict:
    """Store (or replace) the GitHub token, Fernet-encrypted. The response never contains it."""
    row = pp.token_row(db)
    plain = body.token.get_secret_value().strip()
    if row is None:
        row = ApiConnection(service_kind=ServiceKind.GITHUB_PAGES, provider="github",
                            service_name="GitHub Pages 공개", endpoint=github_pages.API_BASE,
                            enabled=True)
        db.add(row)
    row.key_encrypted = encrypt(plain)
    row.status = "UNTESTED"
    db.flush()
    write_audit(db, actor.id, pp.AUDIT_TOKEN, "pages:token", {"stored": True})
    db.commit()
    return _status(db)


@router.delete("/token")
def delete_token(actor: User = Depends(SUPER), db: Session = Depends(get_session)) -> dict:
    row = pp.token_row(db)
    if row is not None:
        db.delete(row)
        db.flush()
    write_audit(db, actor.id, pp.AUDIT_TOKEN, "pages:token", {"stored": False})
    db.commit()
    return _status(db)
