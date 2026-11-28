"""Application configuration loaded from environment variables."""

from __future__ import annotations

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "dev-secret-change-in-production"
_DEV_ENVS = frozenset({"development", "dev", "test", "testing", "local"})
_MIN_JWT_SECRET_LEN = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: str = "sqlite:///./pricewatch_dev.db"

    # JWT auth
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # Telegram (optional)
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # App
    app_env: str = "development"
    log_level: str = "INFO"

    # CORS: comma-separated list of exact frontend origins allowed to call
    # this API. Never "*" in production. Defaults to the Vite dev server.
    cors_origins: str = "http://localhost:5173"

    # API docs (Swagger UI / ReDoc / raw OpenAPI schema) hand an anonymous
    # internet caller a full map of every route and schema. Off by default;
    # opt in for local development with ENABLE_DOCS=1.
    enable_docs: bool = False

    # Manual scrape endpoint (POST /admin/scrape). Disabled while empty; when set,
    # callers must send the same value in the X-Admin-Key header.
    admin_api_key: str = ""

    # Background scheduler. Set SCHEDULER_ENABLED=false on all but one worker.
    scheduler_enabled: bool = True
    scheduler_cron_hour: int = Field(default=2, ge=0, le=23)

    @model_validator(mode="after")
    def _reject_weak_jwt_secret_outside_dev(self) -> Settings:
        if self.app_env.strip().lower() in _DEV_ENVS:
            return self
        weak = (
            self.jwt_secret == DEFAULT_JWT_SECRET
            or self.jwt_secret.startswith("replace-with")
            or len(self.jwt_secret) < _MIN_JWT_SECRET_LEN
        )
        if weak:
            raise ValueError(
                f"JWT_SECRET must be a random value of at least {_MIN_JWT_SECRET_LEN} "
                f"characters when APP_ENV={self.app_env!r}"
            )
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings  # noqa: PLW0603
    if _settings is None:
        _settings = Settings()
    return _settings
