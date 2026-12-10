"""Application configuration loaded from environment variables."""

from functools import lru_cache
import json
from pathlib import Path
import secrets
from typing import List, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BASE_DIR / "medisync.db"


class Settings(BaseSettings):
    """Centralized application settings."""

    app_name: str = "MediSync AI"
    app_version: str = "0.2.0"
    app_env: Literal["development", "test", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"
    cors_origins: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    seed_on_startup: bool = False
    secret_key: str = ""
    demo_user_password: str | None = None
    access_token_expire_minutes: int = 120
    login_rate_limit_per_minute: int = 5
    login_ip_rate_limit_per_minute: int = 20
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    ai_assistant_enabled: bool = True
    ai_assistant_timeout_seconds: float = 20.0
    ai_assistant_max_history_turns: int = 8
    ai_assistant_max_message_chars: int = 1200
    ai_assistant_rate_limit_per_minute: int = 30

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: object) -> object:
        """Normalize legacy postgres:// URLs (e.g. Render) to postgresql://."""
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("postgres://"):
                return "postgresql://" + stripped[len("postgres://") :]
            return stripped
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        """Accept either a JSON array or a comma-separated list of origin URLs."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list.")
                return [str(item).strip().rstrip("/") for item in parsed if str(item).strip()]
            return [item.strip().rstrip("/") for item in stripped.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip().rstrip("/") for item in value if str(item).strip()]
        return value

    @model_validator(mode="after")
    def validate_security_configuration(self) -> "Settings":
        if self.app_env == "production":
            normalized_secret = self.secret_key.strip()
            if (
                len(normalized_secret) < 32
                or "change_me" in normalized_secret.lower()
                or "placeholder" in normalized_secret.lower()
            ):
                raise ValueError(
                    "Production requires a SECRET_KEY with at least 32 characters."
                )
            if self.seed_on_startup:
                raise ValueError("Synthetic data seeding must be disabled in production.")
            if any(origin == "*" for origin in self.cors_origins):
                raise ValueError("Wildcard CORS origins ('*') are not allowed in production.")
        elif not self.secret_key.strip():
            self.secret_key = secrets.token_urlsafe(32)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
