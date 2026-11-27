import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import (
    admin_assets,
    admin_standalone,
    admin_connections,
    admin_consents,
    admin_dashboard,
    admin_districts,
    admin_gis,
    admin_exports,
    admin_history,
    admin_housing,
    admin_imports,
    admin_people,
    admin_publish,
    admin_validation,
    admin_verification,
    auth,
    public,
    super_users,
)
from app.config import get_settings
from app.db import get_session
from app.errors import register_error_handlers
from app.security.headers import SecurityHeaders
from app.services.gis_service import MAX_BODY_BYTES
from app.services.import_service import MAX_BYTES
from app.upload_guard import UploadSizeLimit


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_settings()  # fail fast if required secrets are missing outside APP_ENV=test
    yield


def docs_kwargs(app_env: str | None) -> dict:
    """Interactive API docs and the OpenAPI schema enumerate every internal route;
    serve them only when APP_ENV is EXPLICITLY "dev" or "test". Unset, empty or any
    other value (prod, production, staging, typos) turns them off (fails closed)."""
    if app_env in ("dev", "test"):
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


app = FastAPI(
    title="Consent Management", lifespan=lifespan, **docs_kwargs(os.environ.get("APP_ENV"))
)
register_error_handlers(app)
# 64 KB of headroom for multipart framing; the handler enforces the exact 5 MB.
app.add_middleware(UploadSizeLimit, path="/api/admin/imports", max_body=MAX_BYTES + 64 * 1024)
for _gis_path in ("/api/admin/gis/boundary", "/api/admin/gis/parcels-geojson"):
    app.add_middleware(
        UploadSizeLimit, path=_gis_path, max_body=MAX_BODY_BYTES + 64 * 1024,
        message="request body too large (max 10 MB)")
app.add_middleware(SecurityHeaders)  # added last = outermost: covers 413s and errors too
app.include_router(auth.router)
app.include_router(super_users.router)
app.include_router(admin_assets.router)
app.include_router(admin_standalone.router)
app.include_router(admin_connections.router)
app.include_router(admin_people.router)
app.include_router(admin_consents.router)
app.include_router(admin_housing.router)
app.include_router(admin_dashboard.router)
app.include_router(admin_districts.router)
app.include_router(admin_gis.router)
app.include_router(admin_imports.router)
app.include_router(admin_exports.router)
app.include_router(admin_history.router)
app.include_router(admin_validation.router)
app.include_router(admin_publish.router)
app.include_router(admin_verification.router)
app.include_router(public.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/health/db")
def health_db(session: Session = Depends(get_session)) -> dict:
    session.execute(text("SELECT 1"))
    postgis = session.execute(text("SELECT PostGIS_Version()")).scalar() is not None
    return {"db": "ok", "postgis": postgis}
