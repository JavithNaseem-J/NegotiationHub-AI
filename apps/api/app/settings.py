"""Runtime configuration via pydantic-settings matching .env.example and Vercel env vars."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_env: str = Field(default="development", validation_alias=AliasChoices("APP_ENV", "app_env"))
    database_url: str = Field(
        default="sqlite:///./local_dev.db",
        validation_alias=AliasChoices("DATABASE_URL", "database_url"),
    )
    cerebras_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("CEREBRAS_API_KEY", "cerebras_api_key"),
    )
    cerebras_base_url: str = Field(
        default="https://api.cerebras.ai/v1",
        validation_alias=AliasChoices("CEREBRAS_BASE_URL", "cerebras_base_url"),
    )
    cerebras_model: str = Field(
        default="gpt-oss-120b",
        validation_alias=AliasChoices("CEREBRAS_MODEL", "cerebras_model"),
    )
    llm_mode: Literal["mock", "cerebras"] = Field(
        default="mock",
        validation_alias=AliasChoices("MODEL_MODE", "LLM_MODE", "llm_mode"),
    )
    allowed_origins: str = Field(
        default="http://localhost:5173,http://localhost:5174",
        validation_alias=AliasChoices("ALLOWED_ORIGINS", "allowed_origins"),
    )
    rate_limit_salt: str = Field(
        default="dev-local-salt",
        validation_alias=AliasChoices("IP_HASH_SALT", "RATE_LIMIT_SALT", "rate_limit_salt"),
    )
    ip_limit_per_hour: int = Field(
        default=20,
        validation_alias=AliasChoices(
            "RATE_LIMIT_IP_PER_HOUR", "IP_LIMIT_PER_HOUR", "ip_limit_per_hour"
        ),
    )
    daily_demo_limit: int = Field(
        default=100,
        validation_alias=AliasChoices("DAILY_RUN_QUOTA", "DAILY_DEMO_LIMIT", "daily_demo_limit"),
    )
    max_rounds: int = Field(default=5, ge=1, le=5)
    human_timeout_seconds: int = 180
    cron_secret: str | None = Field(
        default=None,
        validation_alias=AliasChoices("CRON_SECRET", "cron_secret"),
    )
    langfuse_public_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LANGFUSE_PUBLIC_KEY", "langfuse_public_key"),
    )
    langfuse_secret_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LANGFUSE_SECRET_KEY", "langfuse_secret_key"),
    )
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices("LANGFUSE_HOST", "langfuse_host"),
    )
    sentry_dsn: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SENTRY_DSN", "sentry_dsn"),
    )

    def cors_origins(self) -> list[str]:
        """Return explicit trimmed origin allowlist for CORSMiddleware."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


def load_runtime_settings(package_env: Path | None = None) -> Settings:
    """Load runtime Settings, preferring package apps/api/.env when launched from repo root."""
    cwd_env = Path(".env")
    pkg_env = package_env or (Path(__file__).resolve().parents[1] / ".env")
    env_files: Path | tuple[Path, ...] | None = None
    if not cwd_env.is_file() and pkg_env.is_file():
        env_files = pkg_env
    elif cwd_env.is_file() and pkg_env.is_file() and cwd_env.resolve() != pkg_env.resolve():
        env_files = (pkg_env, cwd_env)
    if env_files is None:
        return Settings()

    class _RuntimeSettings(Settings):
        model_config = SettingsConfigDict(
            env_file=env_files,
            env_file_encoding="utf-8",
            extra="ignore",
            populate_by_name=True,
        )

    return _RuntimeSettings()
