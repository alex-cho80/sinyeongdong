from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    database_url: str = "postgresql+psycopg://consent:consent@db:5432/consent"
    app_secret_key: str | None = None
    connection_enc_key: str | None = None
    public_min_cell: int = 5
    session_ttl_minutes: int = 60
    import_preview_ttl_days: int = 7
    # When false every /api/admin/gis/* route answers 404.
    feature_map: bool = True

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
