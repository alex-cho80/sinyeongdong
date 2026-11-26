"""Seed the throwaway e2e database. Runs inside the backend image (see docker-compose.yml).

* creates the `*_e2e` database if missing (never touches the dev database),
* applies migrations to it,
* upserts ONE throwaway SUPER_ADMIN with a known password and TOTP secret so the
  Playwright test can compute valid codes.

Refuses to run unless DATABASE_URL points at a database whose name ends in `_e2e`.
Test-only credentials: this stack publishes no ports and is started only by the
`e2e` compose profile.
"""

import os
import subprocess
import sys

import psycopg
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

url = make_url(os.environ["DATABASE_URL"])
if not (url.database or "").endswith("_e2e"):
    sys.exit(f"refusing to seed non-e2e database {url.database!r}")

email = os.environ["E2E_EMAIL"].strip().lower()
password = os.environ["E2E_PASSWORD"]
totp_secret = os.environ["E2E_TOTP_SECRET"]

# 1. database
with psycopg.connect(
    host=url.host, port=url.port or 5432, user=url.username, password=url.password,
    dbname="postgres", autocommit=True,
) as conn:
    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (url.database,)).fetchone()
    if not exists:
        conn.execute(f'CREATE DATABASE "{url.database}"')

# 2. schema
subprocess.run(["alembic", "upgrade", "head"], check=True)

# 3. user (import after env is final so settings pick up the e2e DATABASE_URL)
from app.db import get_engine  # noqa: E402
from app.models import User  # noqa: E402
from app.security.crypto import encrypt_mfa_secret  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402

with sessionmaker(bind=get_engine())() as db:
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, role="SUPER_ADMIN", active=True, password_hash="x")
        db.add(user)
    user.password_hash = hash_password(password)
    user.mfa_secret_encrypted = encrypt_mfa_secret(totp_secret)
    user.mfa_enrolled = True
    user.active = True
    db.commit()
print(f"e2e seed ready: {email} in {url.database}")
