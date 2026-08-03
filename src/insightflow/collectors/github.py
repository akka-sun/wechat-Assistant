import httpx

from insightflow.collectors.base import (
    CollectBatch,
    CollectedItem,
    format_cursor,
    newer_than_cursor,
    parse_iso_datetime,
)


class GitHubCollector:
    def __init__(
        self,
        client: httpx.AsyncClient,
        owner: str,
        repo: str,
        token: str | None = None,
    ) -> None:
        self._client = client
        self._owner = owner
        self._repo = repo
        self._token = token

    async def collect(self, cursor: str | None) -> CollectBatch:
        headers = {
            "accept": "application/vnd.github+json",
            "x-github-api-version": "2022-11-28",
        }
        if cursor:
            headers["if-modified-since"] = cursor
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"

        response = await self._client.get(
            f"https://api.github.com/repos/{self._owner}/{self._repo}/releases",
            headers=headers,
            timeout=10.0,
        )
        if response.status_code == 304:
            return CollectBatch(items=[], next_cursor=cursor)
        response.raise_for_status()

        items: list[CollectedItem] = []
        for release in response.json():
            published_value = release.get("published_at")
            if release.get("draft") or not published_value:
                continue
            published = parse_iso_datetime(published_value)
            if not newer_than_cursor(published, cursor):
                continue
            release_id = release.get("id")
            link = release.get("html_url")
            if release_id is None or not link:
                continue
            items.append(
                CollectedItem(
                    source=f"github:{self._owner}/{self._repo}",
                    external_id=f"release:{release_id}",
                    canonical_url=link,
                    title=release.get("name") or release.get("tag_name") or str(release_id),
                    body=release.get("body") or "",
                    published_at=published,
                    metadata={
                        "tag_name": release.get("tag_name", ""),
                        "prerelease": bool(release.get("prerelease")),
                        "author": (release.get("author") or {}).get("login", ""),
                    },
                )
            )

        newest = max((item.published_at for item in items), default=None)
        return CollectBatch(items=items, next_cursor=format_cursor(newest) if newest else cursor)

