"""Helpers shared by the history / audit-log readers."""
import uuid
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User

KST = timezone(timedelta(hours=9))  # dates in filters are Korean calendar days


def day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=KST)


def date_range(column, date_from: date | None, date_to: date | None) -> list:
    """[date_from 00:00 KST, date_to + 1 day 00:00 KST) as WHERE clauses."""
    out = []
    if date_from is not None:
        out.append(column >= day_start(date_from))
    if date_to is not None:
        out.append(column < day_start(date_to + timedelta(days=1)))
    return out


def user_id_by_email(db: Session, email: str) -> uuid.UUID | None:
    return db.scalar(select(User.id).where(User.email == email.strip().lower()))


def emails(db: Session, ids: set) -> dict:
    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.email).where(User.id.in_(ids))).all())
