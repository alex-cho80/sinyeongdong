"""Regression tests for input that used to produce HTTP 500 (found by the injection sweep)."""
import pytest

from tests.security.test_pii_exposure import _login, world  # noqa: F401


def test_audit_log_filter_by_unknown_actor_is_empty_not_500(sclient, make_user, full_login):
    """Was: `WHERE false()` (func.false) -> psycopg SyntaxError -> 500."""
    _login(sclient, make_user, full_login, "SUPER_ADMIN", "rb")
    r = sclient.get("/api/super/audit-logs", params={"actor": "nobody@example.org"})
    assert r.status_code == 200 and r.json() == {"items": [], "total": 0}
    r = sclient.get("/api/super/audit-logs", params={"actor": "rb-actor@example.com"})
    assert r.status_code == 200


@pytest.mark.parametrize("path,param", [
    ("/api/admin/people/owners", "q"), ("/api/admin/assets/parcels", "q"),
    ("/api/admin/assets/buildings", "q"), ("/api/super/audit-logs", "action"),
    ("/api/super/audit-logs", "target"), ("/api/super/audit-logs", "actor"),
    ("/api/admin/history/consents", "voter_id"), ("/api/admin/history/consents", "changed_by"),
])
def test_nul_byte_in_text_filters_is_a_client_error(sclient, make_user, full_login, path, param):
    """Was: psycopg DataError (NUL in text) -> 500."""
    _login(sclient, make_user, full_login, "SUPER_ADMIN", "nul")
    r = sclient.get(path, params={param: "a\x00b"})
    assert r.status_code in (200, 422), (path, param, r.status_code)
    assert "Traceback" not in r.text and "psycopg" not in r.text


@pytest.mark.parametrize("path", ["/api/admin/people/owners", "/api/admin/assets/parcels",
                                  "/api/admin/consents", "/api/super/audit-logs"])
def test_absurd_page_numbers_are_a_client_error(sclient, make_user, full_login, path):
    """A page so large that OFFSET overflows bigint must not 500."""
    _login(sclient, make_user, full_login, "SUPER_ADMIN", "pg")
    for page in (10**15, 10**30):
        r = sclient.get(path, params={"page": page, "page_size": 200})
        assert r.status_code in (200, 422), (path, page, r.status_code)
        assert "psycopg" not in r.text and "Traceback" not in r.text


# ---- SEC3: DataError -> 422 only for read parameters and targeted value errors ---------------
def _handler():
    from app.errors import _data_error_handler

    return _data_error_handler


def _req(method):
    from starlette.requests import Request

    return Request({"type": "http", "method": method, "path": "/api/admin/x", "headers": [],
                    "query_string": b""})


def _data_error(orig):
    from sqlalchemy.exc import DataError

    return DataError("stmt", {}, orig)


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_write_path_dataerror_is_a_500_not_a_client_error(anyio_backend, caplog):
    from psycopg import errors as pg

    generic = _data_error(pg.DataError("unexpected"))
    r = await _handler()(_req("POST"), generic)
    assert r.status_code == 500 and b"unexpected" not in r.body
    assert "DataError on POST" in caplog.text
    # the same error on a read/list request is a bad parameter
    assert (await _handler()(_req("GET"), generic)).status_code == 422
    # targeted value errors stay 422 on writes (the client's value cannot be stored)
    overflow = _data_error(pg.NumericValueOutOfRange("out of range"))
    assert (await _handler()(_req("PUT"), overflow)).status_code == 422
    nul = _data_error(ValueError("PostgreSQL text fields cannot contain NUL (0x00) bytes"))
    assert (await _handler()(_req("POST"), nul)).status_code == 422


def test_nul_byte_in_a_write_body_is_a_client_error(sclient, make_user, full_login):
    _login(sclient, make_user, full_login, "SUPER_ADMIN", "nulw")
    from tests.security.conftest import PASSWORD  # noqa: F401

    csrf = sclient.get("/api/auth/me").json()["csrf_token"]
    r = sclient.post("/api/admin/people/owners", headers={"X-CSRF-Token": csrf},
                     json={"kind": "PRIVATE", "display_name": "a\x00b"})
    assert r.status_code == 422 and "psycopg" not in r.text
