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
    bamboohr_oauth_client_id: str | None = Field(
        default=None, validation_alias="BAMBOOHR_OAUTH_CLIENT_ID"
    )
    bamboohr_oauth_client_secret: str | None = Field(
        default=None, validation_alias="BAMBOOHR_OAUTH_CLIENT_SECRET"
    )
    bamboohr_oauth_redirect_uri: str | None = Field(
        default=None, validation_alias="BAMBOOHR_OAUTH_REDIRECT_URI"
    )
    outposthr_integration_secret: str | None = Field(
        default=None, validation_alias="OUTPOSTHR_INTEGRATION_SECRET"
    )
    db_pool_max: int = Field(default=10, ge=1, le=100, validation_alias="DB_POOL_MAX")
    log_level: str = Field(default="info", validation_alias="LOG_LEVEL")
    job_scrape_max_queries: int = Field(
        default=2, ge=1, le=5, validation_alias="JOB_SCRAPE_MAX_QUERIES"
    )
    job_scrape_max_locations: int = Field(
        default=2, ge=1, le=5, validation_alias="JOB_SCRAPE_MAX_LOCATIONS"
    )
    job_scrape_pages_per_query: int = Field(
        default=3, ge=1, le=5, validation_alias="JOB_SCRAPE_PAGES_PER_QUERY"
    )
    job_scrape_max_pages_per_query: int = Field(
        default=10, ge=1, le=20, validation_alias="JOB_SCRAPE_MAX_PAGES_PER_QUERY"
    )
    job_scrape_detail_concurrency: int = Field(
        default=2, ge=1, le=5, validation_alias="JOB_SCRAPE_DETAIL_CONCURRENCY"
    )
    job_scrape_cooldown_seconds: int = Field(
        default=180, ge=0, le=86400, validation_alias="JOB_SCRAPE_COOLDOWN_SECONDS"
    )
    job_scrape_cache_seconds: int = Field(
        default=180, ge=0, le=86400, validation_alias="JOB_SCRAPE_CACHE_SECONDS"
    )
    job_scrape_min_delay_seconds: float = Field(
        default=1.5, ge=0, le=30, validation_alias="JOB_SCRAPE_MIN_DELAY_SECONDS"
    )
    job_scrape_max_delay_seconds: float = Field(
        default=3.5, ge=0, le=60, validation_alias="JOB_SCRAPE_MAX_DELAY_SECONDS"
    )
    job_scrape_playwright_enabled: bool = Field(
        default=True, validation_alias="JOB_SCRAPE_PLAYWRIGHT_ENABLED"
    )
    resume_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=1024,
        le=50 * 1024 * 1024,
        validation_alias="RESUME_MAX_BYTES",
    )
    auth_token_secret: str = Field(
        default="outposthr_local_development_secret_32_bytes",
        min_length=32,
        validation_alias="AUTH_TOKEN_SECRET",
    )
    auth_session_ttl_seconds: int = Field(
        default=60 * 60 * 24 * 7,
        ge=300,
        validation_alias="AUTH_SESSION_TTL_SECONDS",
    )
    auth_secure_cookies: bool = Field(
        default=False, validation_alias="AUTH_SECURE_COOKIES"
    )
    frontend_oauth_success_url: str = Field(
        default="http://localhost:3000/auth/callback",
        validation_alias="FRONTEND_OAUTH_SUCCESS_URL",
    )
    google_client_id: str | None = Field(
        default=None, validation_alias="GOOGLE_CLIENT_ID"
    )
    google_client_secret: str | None = Field(
        default=None, validation_alias="GOOGLE_CLIENT_SECRET"
    )
    google_redirect_uri: str | None = Field(
        default=None, validation_alias="GOOGLE_REDIRECT_URI"
    )
    github_client_id: str | None = Field(
        default=None, validation_alias="GITHUB_CLIENT_ID"
    )
    github_client_secret: str | None = Field(
        default=None, validation_alias="GITHUB_CLIENT_SECRET"
    )
    github_redirect_uri: str | None = Field(
        default=None, validation_alias="GITHUB_REDIRECT_URI"
    )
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
    fit_scoring_strong_threshold: int = Field(
        default=75,
        ge=1,
        le=100,
        validation_alias="FIT_SCORING_STRONG_THRESHOLD",
    )
    fit_scoring_tailor_threshold: int = Field(
        default=50,
        ge=0,
        le=99,
        validation_alias="FIT_SCORING_TAILOR_THRESHOLD",
    )
    fit_scoring_auto_enabled: bool = Field(
        default=True, validation_alias="FIT_SCORING_AUTO_ENABLED"
    )
    fit_scoring_worker_interval_seconds: float = Field(
        default=2.0,
        ge=0.5,
        le=60,
        validation_alias="FIT_SCORING_WORKER_INTERVAL_SECONDS",
    )
    fit_scoring_worker_batch_size: int = Field(
        default=2,
        ge=1,
        le=10,
        validation_alias="FIT_SCORING_WORKER_BATCH_SIZE",
    )
    fit_scoring_max_attempts: int = Field(
        default=3,
        ge=1,
        le=10,
        validation_alias="FIT_SCORING_MAX_ATTEMPTS",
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
    category_classification_timeout_seconds: int = Field(
        default=12,
        ge=3,
        le=60,
        validation_alias="CATEGORY_CLASSIFICATION_TIMEOUT_SECONDS",
    )
    latex_compiler: str = Field(
        default="tectonic",
        min_length=1,
        validation_alias="LATEX_COMPILER",
    )
    pdf_renderer: str = Field(
        default="auto",
        min_length=1,
        validation_alias="PDF_RENDERER",
    )
    latex_compile_timeout_seconds: int = Field(
        default=60,
        ge=5,
        le=180,
        validation_alias="LATEX_COMPILE_TIMEOUT_SECONDS",
    )

    model_config = SettingsConfigDict(
        env_file=BACKEND_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    @model_validator(mode="after")
    def validate_oauth_provider_settings(self):
        if self.job_scrape_max_delay_seconds < self.job_scrape_min_delay_seconds:
            raise ValueError(
                "JOB_SCRAPE_MAX_DELAY_SECONDS must be greater than or equal to "
                "JOB_SCRAPE_MIN_DELAY_SECONDS"
            )
        if self.job_scrape_max_pages_per_query < self.job_scrape_pages_per_query:
            raise ValueError(
                "JOB_SCRAPE_MAX_PAGES_PER_QUERY must be greater than or equal to "
                "JOB_SCRAPE_PAGES_PER_QUERY"
            )
        if self.fit_scoring_tailor_threshold >= self.fit_scoring_strong_threshold:
            raise ValueError(
                "FIT_SCORING_TAILOR_THRESHOLD must be less than "
                "FIT_SCORING_STRONG_THRESHOLD"
            )
        for provider in ("google", "github"):
            values = (
                getattr(self, f"{provider}_client_id"),
                getattr(self, f"{provider}_client_secret"),
                getattr(self, f"{provider}_redirect_uri"),
            )
            if any(values) and not all(values):
                raise ValueError(
                    f"{provider.title()} OAuth requires client ID, client secret, and redirect URI"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
