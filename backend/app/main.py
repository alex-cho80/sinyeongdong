from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session

app = FastAPI(title="Consent Management")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/health/db")
def health_db(session: Session = Depends(get_session)) -> dict:
    session.execute(text("SELECT 1"))
    postgis = session.execute(text("SELECT PostGIS_Version()")).scalar() is not None
    return {"db": "ok", "postgis": postgis}
