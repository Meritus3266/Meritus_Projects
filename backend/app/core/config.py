from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration loaded from environment variables or a local .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str
    frontend_origin: str = "http://localhost:5173"
    app_timezone: str = "Africa/Lagos"
    request_timeout_seconds: float = 15.0

    # Gemini settings, used by the sentiment worker and by the natural language assistant in the API
    gemini_api_key: str = ""
    gemini_model: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_timeout_seconds: float = 60.0
    review_confidence_threshold: float = Field(default=0.75, ge=0, le=1)
    worker_batch_size: int = Field(default=5, ge=1, le=100)
    worker_poll_seconds: float = Field(default=10.0, ge=0.1)
    worker_lease_seconds: int = Field(default=120, ge=10)
    worker_max_attempts: int = Field(default=5, ge=1)

    # Natural language assistant
    assistant_model: str = ""   # empty means: use GEMINI_MODEL
    assistant_requests_per_minute: int = Field(default=20, ge=1)

    # Reanalysis requests each supervisor may make per minute (every one costs an AI call)
    reanalysis_requests_per_minute: int = Field(default=30, ge=1)

    @property
    def base_url(self) -> str:
        return self.supabase_url.rstrip("/")

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
