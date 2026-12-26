from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application configuration loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Twiggy Genie API"
    app_version: str = "0.1.0"
    app_env: str = "development"
    base_url: str = "http://127.0.0.1:8000"

    host: str = "127.0.0.1"
    port: int = 8000

    # Database (Supabase PostgreSQL URL in production, SQLite fallback for local/tests)
    database_url: str = f"sqlite:///{(BASE_DIR / 'twiggy_genie.db').as_posix()}"

    # JWT Auth (HS256)
    jwt_secret: str = "change-me-in-production-twiggy-genie-secret-key"
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "twiggy-genie"
    jwt_audience: str = "twiggy-genie-api"
    jwt_expire_minutes: int = 60 * 24

    # Cookie settings
    auth_cookie_name: str = "twiggy_access_token"

    # LLM / Agent
    gemini_api_key: str = ""

    # Dataset
    dataset_dir: Path = BASE_DIR / "dataset" / "twiggy_genie_v1"

    # Commerce / Safety Guardrails
    high_value_threshold: int = 2000
    confirmation_ttl_minutes: int = 5
    avg_delivery_speed_kmph: float = 25.0
    cors_origins: list[str] = ["*"]

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Normalize Postgres connection URLs for SQLAlchemy + psycopg v3."""
        if not isinstance(value, str):
            return value
        if value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql+psycopg://", 1)
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def debug(self) -> bool:
        return not self.is_production

    @property
    def cookie_secure(self) -> bool:
        return self.is_production

    @property
    def restaurants_file(self) -> Path:
        return self.dataset_dir / "restaurants.json"

    @property
    def dishes_file(self) -> Path:
        return self.dataset_dir / "dishes.json"

    @property
    def intents_file(self) -> Path:
        return self.dataset_dir / "intents.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
