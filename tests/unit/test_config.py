import pytest
from pydantic import ValidationError

from insightflow.config import Settings


def test_settings_rejects_non_positive_agent_steps() -> None:
    with pytest.raises(ValidationError, match="agent_max_steps"):
        Settings(
            database_url="postgresql+asyncpg://u:p@db/app",
            redis_url="redis://redis/0",
            agent_max_steps=0,
        )


def test_settings_uses_safe_agent_defaults() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
    )

    assert settings.agent_max_steps == 6
    assert settings.model_timeout_seconds == 30.0
    assert settings.langfuse_enabled is False

