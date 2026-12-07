from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from the .env file.
    """

    # =========================
    # Application Settings
    # =========================
    app_name: str
    app_version: str
    environment: str = "development"
    debug: bool = False

    # =========================
    # Security Settings
    # =========================
    secret_key: str = Field(min_length=1)
    algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)
    auth_requests_per_minute: int = Field(default=20, ge=1)
    auth_total_requests_per_minute: int = Field(default=300, ge=1)
    request_body_limit_bytes: int = Field(default=65536, ge=1024, le=1048576)

    # =========================
    # Database Settings
    # =========================
    database_url: str
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)
    db_pool_timeout_seconds: int = Field(default=5, ge=1)
    db_connect_timeout_seconds: int = Field(default=5, ge=1)
    db_statement_timeout_ms: int = Field(default=10000, ge=1)
    db_lock_timeout_ms: int = Field(default=5000, ge=1)

    # =========================
    # CORS Settings
    # =========================
    backend_cors_origins: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]

    @property
    def production(self) -> bool:
        return self.environment.lower() == "production"

    # =========================
    # Logging Settings
    # =========================
    log_level: str = "INFO"

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        if self.production:
            if self.debug:
                raise ValueError("DEBUG must be false in production.")
            if len(self.secret_key) < 32:
                raise ValueError("Production SECRET_KEY must be at least 32 characters.")
            for origin in self.cors_origins:
                url = urlsplit(origin)
                if url.scheme != "https" or not url.hostname or url.path or url.query or url.fragment or "@" in url.netloc or "*" in origin:
                    raise ValueError("Production CORS origins must be explicit HTTPS origins.")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )


@lru_cache
def get_settings() -> Settings:
    """
    Return a cached Settings instance.
    """

    return Settings()  # type: ignore[call-arg]


settings = get_settings()