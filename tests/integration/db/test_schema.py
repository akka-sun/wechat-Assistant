import os

import pytest
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

EXPECTED_TABLES = {
    "subscriptions",
    "sources",
    "raw_items",
    "event_clusters",
    "evidence",
    "research_runs",
    "claims",
    "digests",
    "feedback",
    "memories",
    "memory_versions",
    "episodes",
    "skills",
    "skill_versions",
    "policy_versions",
    "evaluation_runs",
    "delivery_attempts",
    "runtime_events",
    "context_artifacts",
    "weixin_accounts",
    "weixin_messages",
}


@pytest.mark.asyncio
async def test_migration_creates_required_tables() -> None:
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
    try:
        async with engine.connect() as connection:
            table_names = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
    finally:
        await engine.dispose()

    assert EXPECTED_TABLES <= table_names


@pytest.mark.asyncio
async def test_schema_has_business_unique_constraints() -> None:
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
    try:
        async with engine.connect() as connection:
            constraints = await connection.run_sync(
                lambda sync: {
                    table: {
                        item["name"]
                        for item in inspect(sync).get_unique_constraints(table)
                        if item["name"]
                    }
                    for table in (
                        "raw_items", "skill_versions", "delivery_attempts", "weixin_messages"
                    )
                }
            )
    finally:
        await engine.dispose()

    assert "uq_raw_item_source_external" in constraints["raw_items"]
    assert "uq_skill_name_version" in constraints["skill_versions"]
    assert "uq_delivery_business_key" in constraints["delivery_attempts"]
    assert "uq_weixin_account_message" in constraints["weixin_messages"]
