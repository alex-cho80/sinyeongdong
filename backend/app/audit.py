import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog

_FORBIDDEN = ("password", "passwd", "totp", "code", "token", "secret", "csrf", "cookie")


def _check(detail: object) -> None:
    if isinstance(detail, dict):
        for k, v in detail.items():
            if any(f in str(k).lower() for f in _FORBIDDEN):
                raise ValueError(f"audit detail must not contain sensitive key {k!r}")
            _check(v)
    elif isinstance(detail, (list, tuple)):
        for v in detail:
            _check(v)


def write_audit(
    db: Session, actor_id: uuid.UUID | None, action: str, target: str, detail: dict
) -> None:
    """Append an audit row (flushed, not committed; the caller owns the transaction)."""
    _check(detail)
    db.add(
        AuditLog(actor_id=actor_id, action=action, target=target[:200], detail=detail)
    )
    db.flush()
