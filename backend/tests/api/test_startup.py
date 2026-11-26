import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture
def fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_startup_fails_without_secrets(monkeypatch, fresh_settings):
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setenv("APP_SECRET_KEY", "")
    monkeypatch.setenv("CONNECTION_ENC_KEY", "")
    with pytest.raises(ValueError, match="app_secret_key"):
        with TestClient(app):
            pass


def test_startup_ok_in_test_env_without_secrets(monkeypatch, fresh_settings):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APP_SECRET_KEY", "")
    monkeypatch.setenv("CONNECTION_ENC_KEY", "")
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
