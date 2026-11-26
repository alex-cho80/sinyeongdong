"""Shared list-endpoint plumbing: q search, sort whitelist, paging."""

from collections.abc import Sequence

from fastapi import HTTPException
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session


def escape_like(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_clause(q: str | None, columns: Sequence):
    """ILIKE over columns with bound parameters; user wildcards are escaped."""
    if not q:
        return None
    pattern = f"%{escape_like(q)}%"
    return or_(*[c.ilike(pattern, escape="\\") for c in columns])


def paginate(
    db: Session,
    stmt: Select,
    *,
    id_col,
    sortable: dict,
    sort: str | None,
    default_sort,
    page: int,
    page_size: int,
):
    """Returns (rows, total). Unknown sort key -> 422."""
    if sort:
        desc = sort.startswith("-")
        key = sort.lstrip("-")
        col = sortable.get(key)
        if col is None:
            raise HTTPException(status_code=422, detail="invalid sort")
        order = [col.desc() if desc else col.asc()]
    else:
        order = [default_sort]
    order.append(id_col)  # stable tiebreak
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.scalars(stmt.order_by(*order).limit(page_size).offset((page - 1) * page_size)).all()
    return rows, total
