"""Runtime settings, read from environment variables prefixed with RCM_ (or from a .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_SECRETS = {"change-me", "dev-secret", ""}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RCM_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    log_json: bool = False

    data_dir: Path = Path("data")
    raw_data_path: Path = Path("data/raw/approval_data_sent_to_cand.csv")
    clean_data_path: Path = Path("data/processed/claims_clean.parquet")
    registry_dir: Path = Path("models/registry")
    rules_dir: Path = Path("rules")
    reports_dir: Path = Path("docs/reports")

    database_url: str = "sqlite:///./rcm.db"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "change-me"
    hash_secret: str = "change-me"
    cors_origins: list[str] = Field(default_factory=list)

    batch_mode: Literal["inline", "queue"] = "inline"  # inline: API process runs uploads; queue: `make worker` does
    worker_poll_seconds: float = Field(default=2.0, gt=0)
    worker_stale_minutes: int = Field(default=30, ge=1)
    outlier_cut_boost: float = Field(default=0.25, ge=0.0, le=1.0)

    llm_enabled: bool = False
    llm_base_url: str | None = None
    advise_timeout_ms: int = 1500
    alert_webhook_url: str | None = None

    @model_validator(mode="after")
    def _reject_default_secrets_in_prod(self) -> Settings:
        if self.env == "prod":
            for name in ("jwt_secret", "hash_secret"):
                if getattr(self, name) in _DEFAULT_SECRETS:
                    raise ValueError(f"RCM_{name.upper()} must be set to a non-default value in prod")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
