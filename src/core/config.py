from functools import lru_cache

from pydantic import model_validator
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
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # =========================
    # Database Settings
    # =========================
    database_url: str

    # =========================
    # CORS Settings
    # =========================
    backend_cors_origins: str = (
        "http://localhost:3000,http://localhost:8000"
    )

    # =========================
    # Logging Settings
    # =========================
    log_level: str = "INFO"

    @model_validator(mode="after")
    def validate_production_settings(self):
        if self.environment.lower() == "production":
            if self.debug:
                raise ValueError("DEBUG must be false in production.")
            if len(self.secret_key) < 32 or self.secret_key == "your-secret-key":
                raise ValueError("Production SECRET_KEY must be at least 32 characters.")
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """
    Return a cached Settings instance.
    """

    return Settings()  # type: ignore[call-arg]


settings = get_settings()