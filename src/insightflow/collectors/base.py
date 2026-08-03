from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class CollectedItem:
    source: str
    external_id: str
    canonical_url: str
    title: str
    body: str
    published_at: datetime
    metadata: dict[str, object]


@dataclass(frozen=True, slots=True)
class CollectBatch:
    items: list[CollectedItem]
    next_cursor: str | None


class Collector(Protocol):
    async def collect(self, cursor: str | None) -> CollectBatch: ...


def parse_iso_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(UTC)


def format_cursor(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def newer_than_cursor(published_at: datetime, cursor: str | None) -> bool:
    return cursor is None or published_at > parse_iso_datetime(cursor)

