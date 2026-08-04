from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated process configuration loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str
    agent_max_steps: int = Field(default=6, ge=1, le=12)
    model_timeout_seconds: float = Field(default=30.0, gt=0)
    wecom_webhook_url: str | None = None
    wecom_admin_user_ids: list[str] = Field(default_factory=list)
    wecom_callback_secret: SecretStr | None = Field(default=None, min_length=32)
    langfuse_enabled: bool = False


@lru_cache
def get_settings() -> Settings:
    """Return one immutable-by-convention settings object per process."""

    return Settings()  # type: ignore[call-arg]
