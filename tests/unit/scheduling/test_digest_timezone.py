from insightflow.app import create_app
from insightflow.config import Settings


def test_digest_uses_configured_local_time() -> None:
    app = create_app(Settings(
        database_url="postgresql+asyncpg://u:p@db/app",
        redis_url="redis://redis/0",
        weixin_timezone="Asia/Shanghai",
        weixin_digest_hour=8,
    ))
    trigger = app.state.scheduler.get_job("deliver-digests").trigger

    assert str(trigger.timezone) == "Asia/Shanghai"
    assert str(trigger.fields[5]) == "8"
