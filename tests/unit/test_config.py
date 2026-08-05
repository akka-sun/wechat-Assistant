import pytest
from pydantic import ValidationError

from insightflow.config import Settings


def test_settings_rejects_non_positive_agent_steps() -> None:
    with pytest.raises(ValidationError, match="agent_max_steps"):
        Settings(
            _env_file=None,
            database_url="postgresql+asyncpg://u:p@db/app",
            redis_url="redis://redis/0",
            agent_max_steps=0,
        )


def test_settings_uses_safe_agent_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "LANGFUSE_ENABLED",
        "LANGFUSE_INCLUDE_CONTENT",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "LANGFUSE_BASE_URL",
        "LANGFUSE_ENVIRONMENT",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
        weixin_enabled=False,
    )

    assert settings.agent_max_steps == 6
    assert settings.model_timeout_seconds == 30.0
    assert settings.langfuse_enabled is False
    assert settings.langfuse_include_content is False
    assert settings.langfuse_base_url == "https://cloud.langfuse.com"
    assert settings.langfuse_environment == "development"
    assert settings.weixin_enabled is False
    assert settings.weixin_base_url == "https://ilinkai.weixin.qq.com"
    assert settings.weixin_timezone == "Asia/Shanghai"
    assert settings.weixin_digest_hour == 9
    assert settings.weixin_poll_timeout_seconds == 35.0
    assert settings.web_search_arxiv_categories == ["cs.AI", "cs.CL"]
    assert settings.web_search_rss_urls == []
    assert not hasattr(settings, "web_search_github_repositories")


def test_settings_rejects_invalid_weixin_digest_hour() -> None:
    with pytest.raises(ValidationError, match="weixin_digest_hour"):
        Settings(
            _env_file=None,
            database_url="postgresql+asyncpg://u:p@db/app",
            redis_url="redis://redis/0",
            weixin_digest_hour=24,
        )


def test_enabled_langfuse_requires_both_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError, match="Langfuse credentials"):
        Settings(
            _env_file=None,
            database_url="postgresql+asyncpg://u:p@db/app",
            redis_url="redis://redis/0",
            langfuse_enabled=True,
        )


def test_langfuse_full_content_can_be_enabled_explicitly() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
        langfuse_include_content=True,
    )

    assert settings.langfuse_include_content is True
