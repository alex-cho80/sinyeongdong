"""Shared list-endpoint plumbing: q search, sort whitelist, paging."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session


def escape_like(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_clause(q: str | None, columns: Sequence):
    """ILIKE over columns with bound parameters; user wildcards are escaped."""
    if not q:
        return None
    pattern = f"%{escape_like(q)}%"
    return or_(*[c.ilike(pattern, escape="\\") for c in columns])


# ---- 지번 (lot) search ------------------------------------------------------------------
_ADMIN_SUFFIX = ("시", "도", "구", "군", "동", "가", "리", "읍", "면")
_LOT_TAIL = re.compile(r"(?:^|\s)(?P<san>산\s*)?(?P<main>\d{1,4})(?:\s*[-\s]\s*(?P<sub>\d{1,4}))?\s*(?:번지)?$")


@dataclass(frozen=True)
class LotQuery:
    main: int
    sub: int | None
    mountain: bool
    dong: str | None


def parse_lot(q: str | None) -> LotQuery | None:
    """'214-23', '214 23', '214-23번지', '신영동 214-23', '종로구 구기동 27-10', '214', '산5' -> a lot.
    Anything before the number must look like administrative names (…시/구/동/가/리/읍/면);
    otherwise (e.g. '가빌라 101') it is not a lot query."""
    s = " ".join((q or "").replace("번지", " 번지").split())
    m = _LOT_TAIL.search(s)
    if not m:
        return None
    pre = s[: m.start()].split()
    if any(not t.endswith(_ADMIN_SUFFIX) for t in pre):
        return None
    dong = next((t for t in reversed(pre) if t.endswith(("동", "가", "리", "읍", "면"))), None)
    return LotQuery(int(m.group("main")), int(m.group("sub")) if m.group("sub") else None,
                    bool(m.group("san")), dong)


def lot_condition(lot: LotQuery, pnu_col, address_col):
    """Exact on the PNU's digits (19 = 법정동10 + 산1 + 본번4 + 부번4): 214 never matches 2140 and
    213-2 never matches 213-20. 본번 only -> any 부번. 산 -> 임야대장 lots only. The 동 name filters by
    the parcel address (no 법정동 name table here)."""
    conds = [func.substr(pnu_col, 12, 4) == f"{lot.main:04d}"]
    if lot.sub is not None:
        conds.append(func.substr(pnu_col, 16, 4) == f"{lot.sub:04d}")
    if lot.mountain:
        conds.append(func.substr(pnu_col, 11, 1) == "2")
    if lot.dong:
        conds.append(address_col.ilike(f"%{escape_like(lot.dong)}%", escape="\\"))
    return and_(*conds)


def place_clause(q: str | None, pnu_col, address_col):
    """A parcel matches q as a lot (exact digits) when q reads as one, else by its address text."""
    if not q:
        return None
    lot = parse_lot(q)
    if lot is not None:
        return lot_condition(lot, pnu_col, address_col)
    return address_col.ilike(f"%{escape_like(q)}%", escape="\\")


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
