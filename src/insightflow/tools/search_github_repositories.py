from typing import Literal

import httpx
from pydantic import BaseModel, Field

from insightflow.collectors.base import parse_iso_datetime
from insightflow.runtime.tools import ToolSpec
from insightflow.tools.models import EvidenceRecord


class SearchGitHubRepositoriesInput(BaseModel):
    query: str = Field(min_length=1, max_length=256)
    language: str | None = Field(default=None, max_length=64)
    min_stars: int = Field(default=0, ge=0)
    sort: Literal["best-match", "stars", "updated"] = "best-match"
    limit: int = Field(default=5, ge=1, le=10)


class GitHubRepositorySearch:
    def __init__(self, http: httpx.AsyncClient, token: str | None = None) -> None:
        self._http = http
        self._token = token

    async def search(
        self,
        query: str,
        *,
        language: str | None,
        min_stars: int,
        sort: str,
        limit: int,
    ) -> list[EvidenceRecord]:
        qualifiers = [query]
        if language:
            qualifiers.append(f"language:{language}")
        if min_stars:
            qualifiers.append(f"stars:>={min_stars}")
        params = {"q": " ".join(qualifiers), "per_page": str(limit)}
        if sort != "best-match":
            params["sort"] = sort
        headers = {
            "accept": "application/vnd.github+json",
            "x-github-api-version": "2026-03-10",
        }
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        response = await self._http.get(
            "https://api.github.com/search/repositories",
            params=params,
            headers=headers,
            timeout=15,
        )
        response.raise_for_status()
        return [self._evidence(item) for item in response.json().get("items", [])[:limit]]

    @staticmethod
    def _evidence(item: dict) -> EvidenceRecord:
        topics = ", ".join(item.get("topics") or [])
        excerpt = (
            f"{item['full_name']}: {item.get('description') or 'No description'}. "
            f"{item.get('stargazers_count', 0)} stars; "
            f"language={item.get('language') or 'unknown'}; topics={topics or 'none'}."
        )
        return EvidenceRecord(
            id=f"github-repository:{item['id']}",
            url=item["html_url"],
            excerpt=excerpt,
            published_at=parse_iso_datetime(item["updated_at"]),
            source_kind="github",
        )


def build_search_github_repositories_tool(search: GitHubRepositorySearch) -> ToolSpec:
    async def execute(arguments: SearchGitHubRepositoriesInput) -> list[dict]:
        records = await search.search(
            arguments.query,
            language=arguments.language,
            min_stars=arguments.min_stars,
            sort=arguments.sort,
            limit=arguments.limit,
        )
        return [record.model_dump(mode="json") for record in records]

    return ToolSpec(
        name="search_github_repositories",
        description=(
            "Search all public GitHub repositories by topic, language, stars, and recency; "
            "returns normalized repository evidence."
        ),
        input_model=SearchGitHubRepositoriesInput,
        handler=execute,
    )
