from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError


async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """422 without `input`/`ctx`: request bodies may carry passwords, TOTP codes, API keys."""
    detail = [
        {"type": e.get("type"), "loc": list(e.get("loc", ())), "msg": e.get("msg")}
        for e in exc.errors()
    ]
    return JSONResponse(status_code=422, content=jsonable_encoder({"detail": detail}))


async def _data_error_handler(_: Request, exc: DataError) -> JSONResponse:
    """Values PostgreSQL cannot store (NUL bytes in text, bigint overflow from a huge page
    number, ...) are client errors, never a 500 with a stack trace. Nothing is echoed."""
    return JSONResponse(status_code=422, content={"detail": "invalid input value"})


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(DataError, _data_error_handler)
