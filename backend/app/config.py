from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Fails CLOSED: anything but an explicit "dev"/"test" is treated as production
    # (no /docs or /openapi.json, strict secret checks).
    app_env: str = "production"
    database_url: str = "postgresql+psycopg://consent:consent@db:5432/consent"
    app_secret_key: str | None = None
    connection_enc_key: str | None = None
    public_min_cell: int = 5
    # GitHub Pages snapshot only: 0 = safe default max(PUBLIC_MIN_CELL, 5); >= 1 = an explicit operator
    # decision (1 = publish every count, no small-cell hiding). Never set by default.
    pages_min_cell: int = 0
    # Public summary: process cache TTL (also bounds how precisely a single change can be
    # timed, see D1), and the per-client limit counted on cache MISSES only.
    public_cache_seconds: int = 60
    public_rate_limit: int = 60
    public_rate_window_s: int = 60
    # (M) when a cell is hidden, publish a banded LOWER BOUND of the 의사 확인 기준 rate
    # ("85% 이상", multiples of 5) computed from public numbers only. Off by default (docs/12 §3a).
    public_rate_band_enabled: bool = False
    # Addresses whose X-Forwarded-For uvicorn honours (the Next proxy only; never "*").
    # uvicorn reads the same FORWARDED_ALLOW_IPS variable (--forwarded-allow-ips).
    forwarded_allow_ips: str = "127.0.0.1"
    session_ttl_minutes: int = 60
    # Password-only (MFA pending) sessions expire quickly.
    pending_session_ttl_minutes: int = 5
    import_preview_ttl_days: int = 7
    # When false every /api/admin/gis/* route answers 404.
    feature_map: bool = True
    # (docs/21) GitHub Pages publishing of the public snapshot. Non-secret target; the token is
    # stored Fernet-encrypted by POST /api/admin/publish/token, or (fallback) GITHUB_PAGES_TOKEN.
    # The token is never returned by any API, logged or audited.
    pages_repo: str = "alex-cho80/sinyeongdong"
    pages_branch: str = "gh-pages"
    pages_path: str = "public-data/summary.json"
    github_pages_token: str = ""  # empty = not set (optional; never a required secret)

    @model_validator(mode="after")
    def _no_wildcard_proxy(self) -> "Settings":
        if "*" in (self.forwarded_allow_ips or ""):
            raise ValueError("forwarded_allow_ips must list the proxy address(es), never '*'")
        return self

    @model_validator(mode="after")
    def _require_secrets(self) -> "Settings":
        if self.app_env != "test":
            missing = [
                n
                for n in ("app_secret_key", "connection_enc_key")
                if not getattr(self, n)
            ]
            if missing:
                raise ValueError(f"missing required settings: {', '.join(missing)}")
            # .env.example ships "change-me..." placeholders: never run with them.
            placeholders = [
                n
                for n in ("app_secret_key", "connection_enc_key")
                if str(getattr(self, n)).lower().startswith("change-me")
            ]
            if placeholders:
                raise ValueError(
                    f"placeholder value left in settings: {', '.join(placeholders)}"
                )
            if self.app_env not in ("dev", "test") and len(self.app_secret_key or "") < 32:
                raise ValueError("app_secret_key must be at least 32 characters")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
