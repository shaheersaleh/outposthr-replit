from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DATABASE_ENV_FILES = (
    REPOSITORY_ROOT / "backend" / ".env",
    REPOSITORY_ROOT / "db" / ".env",
)


class DatabaseSettings(BaseSettings):
    database_url: str = Field(validation_alias="DATABASE_URL")

    model_config = SettingsConfigDict(
        # The API and migration tool share DATABASE_URL from backend/.env in
        # local development. A db/.env file, when present, overrides it.
        env_file=DATABASE_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )


@lru_cache
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()
