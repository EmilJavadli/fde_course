"""Application settings, read from environment variables (prefix MJE_)."""
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MJE_", env_file=".env", extra="ignore")

    min_occurrences: int = Field(default=10, ge=2)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    llm_api_key: SecretStr | None = None
    api_key: SecretStr | None = None          # NEW: key that clients must send
    max_upload_bytes: int = Field(default=10_000_000, ge=1)     # NEW: 10 MB upload limit
    webhook_secret: SecretStr | None = None      # NEW: shared secret for webhook signatures


@lru_cache
def get_settings() -> Settings:
    return Settings()