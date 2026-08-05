import httpx
import pytest

from insightflow.tools.search_github_repositories import GitHubRepositorySearch


@pytest.mark.asyncio
async def test_searches_all_public_repositories_with_qualifiers() -> None:
    seen: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen
        seen = request
        return httpx.Response(200, json={"items": [{
            "id": 42,
            "full_name": "org/agent-memory",
            "html_url": "https://github.com/org/agent-memory",
            "description": "Long-term memory for agents",
            "stargazers_count": 1200,
            "language": "Python",
            "topics": ["agent", "memory"],
            "updated_at": "2026-08-05T08:00:00Z",
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        search = GitHubRepositorySearch(http, token="secret")
        results = await search.search(
            "agent memory", language="Python", min_stars=100, sort="stars", limit=5
        )

    assert seen is not None
    assert seen.url.path == "/search/repositories"
    assert seen.url.params["q"] == "agent memory language:Python stars:>=100"
    assert seen.url.params["sort"] == "stars"
    assert seen.headers["authorization"] == "Bearer secret"
    assert results[0].id == "github-repository:42"
    assert "1200 stars" in results[0].excerpt


@pytest.mark.asyncio
async def test_repository_search_rejects_provider_errors() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(403, json={}))
    async with httpx.AsyncClient(transport=transport) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await GitHubRepositorySearch(http).search(
                "agent", language=None, min_stars=0, sort="best-match", limit=5
            )
