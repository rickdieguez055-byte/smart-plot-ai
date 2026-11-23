"""Application configuration using Pydantic Settings."""
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "SmartPlot-AI"
    APP_ENV: str = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    DEBUG: bool = False
    SOLVER_TIMEOUT_SECONDS: float = 10.0
    ALLOWED_ORIGINS: List[str] = ["*"]
    INTERNAL_API_KEY: str = "smartplot-internal-dev-key"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
