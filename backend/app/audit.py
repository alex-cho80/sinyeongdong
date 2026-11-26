import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog

_FORBIDDEN = ("password", "passwd", "totp", "code", "token", "secret", "csrf", "cookie")
DETAIL_VALUE_MAX = 200


def is_sensitive_key(key: object) -> bool:
    return any(f in str(key).lower() for f in _FORBIDDEN)


def _check(detail: object) -> None:
    if isinstance(detail, dict):
        for k, v in detail.items():
            if is_sensitive_key(k):
                raise ValueError(f"audit detail must not contain sensitive key {k!r}")
            _check(v)
    elif isinstance(detail, (list, tuple)):
        for v in detail:
            _check(v)


def sanitize_detail(detail: object) -> object:
    """For display: drop sensitive keys (also in rows older than the write-time
    filter) and cut every string value to DETAIL_VALUE_MAX characters."""
    if isinstance(detail, dict):
        return {k: sanitize_detail(v) for k, v in detail.items() if not is_sensitive_key(k)}
    if isinstance(detail, (list, tuple)):
        return [sanitize_detail(v) for v in detail]
    if isinstance(detail, str):
        return detail[:DETAIL_VALUE_MAX]
    return detail


def write_audit(
    db: Session, actor_id: uuid.UUID | None, action: str, target: str, detail: dict
) -> None:
    """Append an audit row (flushed, not committed; the caller owns the transaction)."""
    _check(detail)
    db.add(
        AuditLog(actor_id=actor_id, action=action, target=target[:200], detail=detail)
    )
    db.flush()
