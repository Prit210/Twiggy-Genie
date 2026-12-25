from functools import lru_cache
from pathlib import Path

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
    debug: bool = True

    host: str = "127.0.0.1"
    port: int = 8000

    # Storage & Dataset
    database_url: str = f"sqlite:///{(BASE_DIR / 'twiggy_genie.db').as_posix()}"
    dataset_dir: Path = BASE_DIR / "dataset" / "twiggy_genie_v1"

    # Commerce / Safety Defaults
    high_value_order_threshold: int = 2000
    avg_delivery_speed_kmph: float = 25.0
    cors_origins: list[str] = ["*"]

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
