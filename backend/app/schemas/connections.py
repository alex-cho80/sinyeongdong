import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.models import ServiceKind


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_kind: ServiceKind
    provider: str | None = Field(default=None, max_length=100)
    service_name: str = Field(min_length=1, max_length=100)
    dataset_ref: str | None = Field(default=None, max_length=200)
    endpoint: str | None = Field(default=None, max_length=500)
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=2000)
    # validated by the endpoint against a per-kind allow-list (422 invalid_extra_params)
    extra_params: dict[str, Any] | None = None
    enabled: bool = False


class ConnectionUpdate(BaseModel):
    """Partial update; omitting ``api_key`` keeps the stored key."""

    model_config = ConfigDict(extra="forbid")

    service_kind: ServiceKind | None = None
    provider: str | None = Field(default=None, max_length=100)
    service_name: str | None = Field(default=None, min_length=1, max_length=100)
    dataset_ref: str | None = Field(default=None, max_length=200)
    endpoint: str | None = Field(default=None, max_length=500)
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=2000)
    extra_params: dict[str, Any] | None = None


class EnabledBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class ConnectionOut(BaseModel):
    id: uuid.UUID
    service_kind: str
    provider: str | None
    service_name: str
    dataset_ref: str | None
    endpoint: str | None
    key_masked: str | None
    has_key: bool
    extra_params: dict[str, str]  # non-secret settings (e.g. V-World domain)
    status: str
    last_test_at: datetime | None
    last_test_ok: bool | None
    last_test_message: str | None
    enabled: bool
    created_at: datetime
    updated_at: datetime


class TestResultOut(BaseModel):
    __test__ = False

    ok: bool
    message: str
    latency_ms: int


class SyncLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    connection_id: uuid.UUID
    started_at: datetime
    finished_at: datetime | None
    ok: bool | None
    fetched: int
    error: str | None
    diff: dict[str, Any] | None
