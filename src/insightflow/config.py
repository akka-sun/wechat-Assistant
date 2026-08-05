from functools import lru_cache

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated process configuration loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str
    agent_max_steps: int = Field(default=6, ge=1, le=12)
    model_timeout_seconds: float = Field(default=30.0, gt=0)
    model_base_url: str = "https://api.openai.com/v1"
    model_name: str = "gpt-4.1-mini"
    model_api_key: SecretStr | None = None
    summary_model_base_url: str | None = None
    summary_model_name: str | None = None
    summary_model_api_key: SecretStr | None = None
    web_search_rss_urls: list[str] = Field(default_factory=list)
    web_search_arxiv_categories: list[str] = Field(
        default_factory=lambda: ["cs.AI", "cs.CL"]
    )
    github_token: SecretStr | None = None
    wecom_webhook_url: str | None = None
    wecom_admin_user_ids: list[str] = Field(default_factory=list)
    wecom_callback_secret: SecretStr | None = Field(default=None, min_length=32)
    langfuse_enabled: bool = False
    langfuse_include_content: bool = False
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
    langfuse_environment: str = Field(
        default="development", pattern=r"^[a-z0-9_-]{1,40}$"
    )
    weixin_enabled: bool = False
    weixin_base_url: str = "https://ilinkai.weixin.qq.com"
    weixin_account_id: str | None = None
    weixin_token: SecretStr | None = None
    weixin_owner_id: str | None = None
    weixin_data_dir: str = "/data/weixin"
    weixin_digest_hour: int = Field(default=9, ge=0, le=23)
    weixin_timezone: str = "Asia/Shanghai"
    weixin_poll_timeout_seconds: float = Field(default=35.0, gt=0)

    @model_validator(mode="after")
    def require_langfuse_credentials_when_enabled(self) -> "Settings":
        if self.langfuse_environment.startswith("langfuse"):
            raise ValueError("Langfuse environment must not start with 'langfuse'")
        public_key = (
            self.langfuse_public_key.get_secret_value() if self.langfuse_public_key else ""
        )
        secret_key = (
            self.langfuse_secret_key.get_secret_value() if self.langfuse_secret_key else ""
        )
        if self.langfuse_enabled and (not public_key or not secret_key):
            raise ValueError("Langfuse credentials are required when enabled")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return one immutable-by-convention settings object per process."""

    return Settings()  # type: ignore[call-arg]
