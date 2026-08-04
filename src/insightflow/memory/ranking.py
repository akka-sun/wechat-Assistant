import re
from datetime import UTC, datetime

from insightflow.memory.models import Memory, RankedMemory

TOKEN_PATTERN = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)


def _tokens(text: str) -> set[str]:
    return {token.casefold() for token in TOKEN_PATTERN.findall(text)}


def _text_relevance(query: str, text: str) -> float:
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    return len(query_tokens & _tokens(text)) / len(query_tokens)


def _recency(updated_at: datetime, now: datetime) -> float:
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    age_days = max(0.0, (now - updated_at).total_seconds() / 86_400)
    return max(0.0, 1.0 - age_days / 30.0)


def rank_memories(
    memories: list[Memory], query: str, now: datetime | None = None
) -> list[RankedMemory]:
    """Rank only governed active memories; candidates never reach the Agent."""
    current_time = now or datetime.now(UTC)
    ranked = []
    for memory in memories:
        if memory.status != "active":
            continue
        usage = min(1.0, max(0, int(memory.content.get("usage_count", 0))) / 10)
        score = (
            0.45 * _text_relevance(query, str(memory.content.get("text", "")))
            + 0.30 * memory.confidence
            + 0.15 * _recency(memory.updated_at, current_time)
            + 0.10 * usage
        )
        ranked.append(RankedMemory(memory=memory, score=round(score, 6)))
    return sorted(ranked, key=lambda item: (item.score, item.memory.updated_at), reverse=True)
