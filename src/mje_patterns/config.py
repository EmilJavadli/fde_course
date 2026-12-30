"""Application settings, read from environment variables (prefix MJE_).

Single source of truth for all settings. Secrets have no defaults,
are hidden when printed, and are checked when the app starts.
"""
import hmac
from functools import lru_cache
from pathlib import Path
from typing import Literal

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

    # --- environment ---
    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # --- analysis ---
    min_occurrences: int = Field(default=10, ge=2)

    # --- uploads and files ---
    max_upload_bytes: int = Field(default=10_000_000, ge=1)  # 10 MB upload limit
    data_dir: Path = Path("data")

    # --- outbound HTTP ---
    request_timeout_s: float = Field(default=10.0, gt=0, le=60)

    # --- secrets ---
    api_keys: SecretStr  # REQUIRED. Comma-separated keys clients may send, e.g. "new-key,old-key"
    webhook_secret: SecretStr  # REQUIRED. Shared secret for webhook signatures
    llm_api_key: SecretStr | None = None
    database_url: SecretStr = SecretStr("sqlite:///./data/mje.db")  # local default; prod must override

    # --- file intake ---
    intake_backend: Literal["local", "blob"] = "local"
    intake_format: str = "sap_pl"  # a key of formats.FORMATS
    blob_connection_string: SecretStr | None = None
    blob_container: str = Field(default="intake", pattern=r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")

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
        if self.database_url.get_secret_value().startswith("sqlite"):
            raise ValueError("prod must use a real database, not SQLite")
        if len(self.webhook_secret.get_secret_value()) < 32:
            raise ValueError("prod webhook secret must be at least 32 characters")
        if self.intake_backend != "blob":
            raise ValueError("prod must use blob storage for the intake, not local folders")
        return self

    @model_validator(mode="after")
    def blob_needs_connection_string(self) -> "Settings":
        if self.intake_backend == "blob" and self.blob_connection_string is None:
            raise ValueError("intake_backend=blob requires MJE_BLOB_CONNECTION_STRING")
        return self

    def api_key_list(self) -> list[str]:
        return [k.strip() for k in self.api_keys.get_secret_value().split(",")]

    def is_valid_api_key(self, candidate: str) -> bool:
        matches = [hmac.compare_digest(candidate.encode(), k.encode()) for k in self.api_key_list()]
        return any(matches)

    def webhook_secret_bytes(self) -> bytes:
        return self.webhook_secret.get_secret_value().encode()

    def safe_summary(self) -> dict:
        return {
            "app_env": self.app_env,
            "log_level": self.log_level,
            "min_occurrences": self.min_occurrences,
            "max_upload_bytes": self.max_upload_bytes,
            "data_dir": str(self.data_dir),
            "request_timeout_s": self.request_timeout_s,
            "api_keys": f"{len(self.api_key_list())} key(s) configured",
            "webhook_secret": "set",
            "llm_api_key": "set" if self.llm_api_key else "not set",
            "database_url": "set",
            "intake_backend": self.intake_backend,
            "intake_format": self.intake_format,
            "blob_container": self.blob_container,
            "blob_connection_string": "set" if self.blob_connection_string else "not set",
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()