from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    database_url: str = Field(default="", validation_alias="DATABASE_URL")
    frontend_origin: str = Field(
        default="http://localhost:3000", validation_alias="FRONTEND_ORIGIN"
    )
    outposthr_integration_mode: str = Field(
        default="demo", validation_alias="OUTPOSTHR_INTEGRATION_MODE"
    )
    bamboohr_company_domain: str | None = Field(
        default=None, validation_alias="BAMBOOHR_COMPANY_DOMAIN"
    )
    bamboohr_api_key: str | None = Field(
        default=None, validation_alias="BAMBOOHR_API_KEY"
    )
    outposthr_integration_secret: str | None = Field(
        default=None, validation_alias="OUTPOSTHR_INTEGRATION_SECRET"
    )
    db_pool_max: int = Field(default=10, ge=1, le=100, validation_alias="DB_POOL_MAX")
    log_level: str = Field(default="info", validation_alias="LOG_LEVEL")
    gemini_api_key: str | None = Field(
        default=None, validation_alias="GEMINI_API_KEY"
    )
    gemini_model: str = Field(
        default="gemini-3.5-flash",
        min_length=1,
        validation_alias="GEMINI_MODEL",
    )
    xai_api_key: str | None = Field(default=None, validation_alias="XAI_API_KEY")
    xai_model: str = Field(
        default="grok-4.3",
        min_length=1,
        validation_alias="XAI_MODEL",
    )
    xai_base_url: str = Field(
        default="https://api.x.ai/v1",
        min_length=1,
        validation_alias="XAI_BASE_URL",
    )
    fit_scoring_model: str = Field(
        default="gemini-3.1-flash-lite",
        min_length=1,
        validation_alias="FIT_SCORING_MODEL",
    )
    groq_api_key: str | None = Field(default=None, validation_alias="GROQ_API_KEY")
    groq_model: str = Field(
        default="openai/gpt-oss-120b",
        min_length=1,
        validation_alias="GROQ_MODEL",
    )
    ollama_model: str | None = Field(
        default="llama3:latest",
        validation_alias="OLLAMA_MODEL",
    )
    ollama_base_url: str = Field(
        default="http://127.0.0.1:11434",
        min_length=1,
        validation_alias="OLLAMA_BASE_URL",
    )
    ai_provider_timeout_seconds: int = Field(
        default=30,
        ge=5,
        le=120,
        validation_alias="AI_PROVIDER_TIMEOUT_SECONDS",
    )
    ollama_timeout_seconds: int = Field(
        default=120,
        ge=10,
        le=600,
        validation_alias="OLLAMA_TIMEOUT_SECONDS",
    )

    model_config = SettingsConfigDict(
        env_file=BACKEND_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    @model_validator(mode="after")
    def validate_ai_settings(self):
        if self.ollama_timeout_seconds < self.ai_provider_timeout_seconds:
            raise ValueError(
                "OLLAMA_TIMEOUT_SECONDS must be greater than or equal to "
                "AI_PROVIDER_TIMEOUT_SECONDS"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
