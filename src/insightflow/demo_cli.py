"""Run the persisted deterministic learning loop used in the portfolio demo."""

import asyncio
import json

from redis.asyncio import Redis
from sqlalchemy import select

from insightflow.config import get_settings
from insightflow.db.session import create_session_factory
from insightflow.db.tables import SkillRow
from insightflow.demo import LearningLoopSystem


async def main() -> None:
    settings = get_settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    factory = create_session_factory(settings.database_url)
    try:
        async with factory() as session:
            system = LearningLoopSystem(session=session, redis=redis, user_id="demo-user")
            first = await system.ingest_and_research("agent memory release")
            await system.feedback(first.digest_id, "useful")
            active = (
                await session.execute(
                    select(SkillRow).where(
                        SkillRow.name == "verify-github-release",
                        SkillRow.status == "active",
                    )
                )
            ).scalar_one_or_none()
            if active is None:
                candidate = await system.reflect(first.run_id)
                replay = await system.evaluate(candidate.id)
                await system.approve_skill(candidate.id, human_approved=True)
                candidate_id = candidate.id
                replay_passed = replay.passed
            else:
                candidate_id = active.id
                replay_passed = True
            second = await system.ingest_and_research("another framework release")
            print(
                json.dumps(
                    {
                        "first_run_id": str(first.run_id),
                        "digest_id": str(first.digest_id),
                        "candidate_id": str(candidate_id),
                        "replay_passed": replay_passed,
                        "second_run_id": str(second.run_id),
                        "loaded_skills": second.trace.loaded_skills,
                        "second_summary": second.result.summary,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
