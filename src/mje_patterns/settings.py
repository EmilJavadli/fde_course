from functools import lru_cache
from pathlib import Path
from typing import Literal
import hmac

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

WEAK_KEYS = {"dev-key", "test-key", "changeme", "secret"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MJE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- config: not secret, differs per environment ---
    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    data_dir: Path = Path("data")
    request_timeout_s: float = Field(default=10.0, gt=0, le=60)

    # --- secrets: required, no defaults, hidden when printed ---
    api_keys: SecretStr  # comma-separated, e.g. "new-key,old-key"
    webhook_secret: SecretStr

    @field_validator("api_keys")
    @classmethod
    def at_least_one_key(cls, value: SecretStr) -> SecretStr:
        keys = [k.strip() for k in value.get_secret_value().split(",")]
        if not any(keys):
            raise ValueError("at least one API key is required")
        if "" in keys:
            raise ValueError("empty API key in list (check for stray commas)")
        return value

    @model_validator(mode="after")
    def strong_secrets_in_prod(self) -> "Settings":
        if self.app_env != "prod":
            return self
        for key in self.api_key_list():
            if key in WEAK_KEYS or len(key) < 32:
                raise ValueError("prod API keys must be at least 32 characters and not a dev value")
        if len(self.webhook_secret.get_secret_value()) < 32:
            raise ValueError("prod webhook secret must be at least 32 characters")
        return self

    def api_key_list(self) -> list:
        return [k.strip() for k in self.api_keys.get_secret_value().split(",")]

    def is_valid_api_key(self, candidate: str) -> bool:
        matches = [hmac.compare_digest(candidate.encode(), k.encode()) for k in self.api_key_list()]
        return any(matches)

    def safe_summary(self) -> dict:
        return {
            "app_env": self.app_env,
            "log_level": self.log_level,
            "data_dir": str(self.data_dir),
            "request_timeout_s": self.request_timeout_s,
            "api_keys": f"{len(self.api_key_list())} key(s) configured",
            "webhook_secret": "set",
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()