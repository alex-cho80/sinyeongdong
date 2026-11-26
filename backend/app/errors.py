import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import errors as pg_errors
from sqlalchemy.exc import DataError

logger = logging.getLogger("app.errors")

_READ_METHODS = {"GET", "HEAD", "OPTIONS"}
# DataError causes that are the CLIENT's value (it cannot be stored as sent), on any method.
_CLIENT_VALUE_ERRORS = (
    pg_errors.NumericValueOutOfRange,
    pg_errors.StringDataRightTruncation,
    pg_errors.InvalidTextRepresentation,
    pg_errors.UntranslatableCharacter,
    pg_errors.CharacterNotInRepertoire,
    pg_errors.InvalidDatetimeFormat,
    pg_errors.DatetimeFieldOverflow,
)


async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """422 without `input`/`ctx`: request bodies may carry passwords, TOTP codes, API keys."""
    detail = [
        {"type": e.get("type"), "loc": list(e.get("loc", ())), "msg": e.get("msg")}
        for e in exc.errors()
    ]
    return JSONResponse(status_code=422, content=jsonable_encoder({"detail": detail}))


def _client_value_error(exc: DataError) -> bool:
    orig = getattr(exc, "orig", None)
    if isinstance(orig, _CLIENT_VALUE_ERRORS):
        return True
    # psycopg refuses NUL bytes in text while adapting the parameter (client side)
    return "NUL" in str(orig or exc)


async def _data_error_handler(request: Request, exc: DataError) -> JSONResponse:
    """Read/list parameters PostgreSQL cannot use (NUL bytes in a search text, bigint overflow
    from a huge page number, ...) are client errors (422), never a 500 with a stack trace.
    On WRITE paths only the targeted value errors above are 422; any other DataError there is a
    server bug: logged (type only, never values) and answered 500, not disguised as bad input.
    Nothing is echoed either way."""
    if request.method in _READ_METHODS or _client_value_error(exc):
        return JSONResponse(status_code=422, content={"detail": "invalid input value"})
    logger.error("DataError on %s %s: %s", request.method, request.url.path,
                 type(getattr(exc, "orig", exc)).__name__)
    return JSONResponse(status_code=500, content={"detail": "internal error"})


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(DataError, _data_error_handler)
