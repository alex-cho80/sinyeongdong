from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

H = "X-CSRF-Token"
SECRET = "MyCurrentSecret!"


def _assert_clean(r, *secrets):
    assert r.status_code == 422
    for err in r.json()["detail"]:
        assert set(err) == {"type", "loc", "msg"}, err
    for s in secrets:
        assert s not in r.text


def test_change_password_same_password_422_has_no_input(sclient, make_user, full_login):
    pw = SECRET + "xx"
    u = make_user("v1@example.com", password=pw)
    csrf = full_login(u, pw)
    r = sclient.post(
        "/api/auth/change-password",
        json={"current_password": pw, "new_password": pw},
        headers={H: csrf},
    )
    _assert_clean(r, pw)


def test_super_users_short_password_422_has_no_input(sclient, make_user, full_login):
    csrf = full_login(make_user("v2@example.com", role="SUPER_ADMIN"))
    r = sclient.post(
        "/api/super/users",
        json={"email": "n@example.com", "role": "ADMIN", "password": "shortpw"},
        headers={H: csrf},
    )
    _assert_clean(r, "shortpw")


def test_login_missing_email_422_has_no_input(sclient):
    r = sclient.post("/api/auth/login", json={"password": "hunter2-hunter2"})
    _assert_clean(r, "hunter2-hunter2")


def test_verify_overlong_code_422_has_no_input(sclient, make_user):
    u = make_user("v3@example.com")
    csrf = sclient.post(
        "/api/auth/login", json={"email": u.email, "password": "correct-horse-battery"}
    ).json()["csrf_token"]
    code = "1234567890123456789"
    r = sclient.post("/api/auth/mfa/verify", json={"code": code}, headers={H: csrf})
    _assert_clean(r, code)


def test_handler_is_app_wide_on_unrelated_route():
    from app.errors import register_error_handlers

    app = FastAPI()
    register_error_handlers(app)

    @app.get("/x")
    def x(n: int) -> dict:
        return {"n": n}

    r = TestClient(app).get("/x", params={"n": "api-key-123"})
    _assert_clean(r, "api-key-123")


def test_main_app_registers_handler():
    from app.main import app

    assert RequestValidationError in app.exception_handlers
