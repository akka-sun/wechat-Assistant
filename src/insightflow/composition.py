from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from insightflow.channels.weixin.conversations import ConversationRepository
from insightflow.collectors.arxiv import ArxivCollector
from insightflow.collectors.base import Collector
from insightflow.collectors.rss import RSSCollector
from insightflow.config import Settings
from insightflow.db.repositories.context_artifacts import ContextArtifactRepository
from insightflow.db.tables import EvidenceRow
from insightflow.domain.models import AgentRequest, AgentResult
from insightflow.memory.curator import MemoryCurator
from insightflow.memory.repository import MemoryRepository
from insightflow.observability.factory import build_observability_sink
from insightflow.observability.postgres_sink import PostgresEventSink
from insightflow.runtime.context import ContextManager
from insightflow.runtime.loop import AgentRuntime
from insightflow.runtime.messages import Role
from insightflow.runtime.openai_model import OpenAICompatibleModel
from insightflow.runtime.summary import ModelSummaryAdapter
from insightflow.runtime.tools import ToolRegistry
from insightflow.skills.catalog import SkillCatalog
from insightflow.skills.repository import SkillRepository
from insightflow.tools.collector_web_search import CollectorWebSearch
from insightflow.tools.memory_tools import build_memory_tools
from insightflow.tools.models import EvidenceRecord
from insightflow.tools.search_github_repositories import (
    GitHubRepositorySearch,
    build_search_github_repositories_tool,
)
from insightflow.tools.search_items import build_search_items_tool
from insightflow.tools.search_web import build_search_web_tool
from insightflow.tools.skill_tools import build_skill_tools


def is_explicit_preference(text: str) -> bool:
    normalized = text.casefold()
    return any(marker in normalized for marker in ("以后", "记住", "我偏好", "i prefer"))


def is_new_conversation_command(text: str) -> bool:
    return text.strip() == "/新对话"


def render_agent_result(result: AgentResult) -> str:
    claims = "\n".join(
        f"- {claim.text}（置信度 {claim.confidence:.0%}）" for claim in result.claims
    )
    return f"## {result.title}\n\n{result.summary}" + (f"\n\n{claims}" if claims else "")


class ResearchDependencies:
    def __init__(
        self,
        session: AsyncSession,
        user_id: str,
        trace_id: str,
        web_search: CollectorWebSearch,
        github_search: GitHubRepositorySearch,
    ) -> None:
        self._session = session
        self._user_id = user_id
        self.memory = MemoryCurator(MemoryRepository(session))
        self.skills = SkillCatalog(SkillRepository(session), trace_id)
        self._web_search = web_search
        self.github_search = github_search

    async def search_items(
        self, query: str, topic: str | None, limit: int
    ) -> list[EvidenceRecord]:
        terms = [term for term in query.split() if len(term) > 1][:5]
        filters = [EvidenceRow.excerpt.ilike(f"%{term}%") for term in terms]
        statement = select(EvidenceRow).order_by(EvidenceRow.published_at.desc()).limit(limit)
        if filters:
            statement = statement.where(or_(*filters))
        rows = (await self._session.execute(statement)).scalars()
        return [
            EvidenceRecord(
                id=str(row.id), url=row.url, excerpt=row.excerpt,
                published_at=row.published_at, source_kind=row.source_kind,
            )
            for row in rows
        ]

    async def search_web(self, query: str, limit: int) -> list[EvidenceRecord]:
        return await self._web_search.search_web(query, limit)

    async def recall_memory(self, user_id: str, query: str, limit: int) -> list[dict]:
        return await self.memory.recall_memory(user_id, query, limit)

    async def save_candidate_memory(
        self, user_id: str, content: str, evidence_ids: list[str], status: str
    ) -> dict:
        return await self.memory.save_candidate_memory(user_id, content, evidence_ids, status)

    async def list_skills(self):
        return await self.skills.list_skills()

    async def load_skill(self, name: str):
        return await self.skills.load_skill(name)


def _model(
    http: httpx.AsyncClient,
    base_url: str,
    name: str,
    api_key: str,
) -> OpenAICompatibleModel:
    return OpenAICompatibleModel(
        client=http, base_url=base_url, api_key=api_key, model_name=name
    )


def build_live_collectors(settings: Settings, http: httpx.AsyncClient) -> list[Collector]:
    collectors: list[Collector] = [
        ArxivCollector(http, category) for category in settings.web_search_arxiv_categories
    ]
    collectors.extend(
        RSSCollector(http, url, f"rss:{index}")
        for index, url in enumerate(settings.web_search_rss_urls, start=1)
    )
    return collectors


def build_conversation_tool_registry(
    dependencies: Any,
    *,
    trace_id: str,
    event_sink: Any | None = None,
) -> ToolRegistry:
    registry = ToolRegistry(event_sink=event_sink, trace_id=trace_id)
    registry.register(build_search_items_tool(dependencies))
    registry.register(build_search_web_tool(dependencies))
    registry.register(build_search_github_repositories_tool(dependencies.github_search))
    for tool in build_memory_tools(dependencies):
        registry.register(tool)
    for tool in build_skill_tools(dependencies):
        registry.register(tool)
    return registry


def build_conversation_handler(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    http: httpx.AsyncClient,
    account_id: str,
) -> Callable[[str, str, str], Any]:
    if settings.model_api_key is None:
        raise ValueError("MODEL_API_KEY is required when the personal WeChat channel is enabled")
    main_model = _model(
        http,
        settings.model_base_url,
        settings.model_name,
        settings.model_api_key.get_secret_value(),
    )
    summary_model = main_model
    if settings.summary_model_name or settings.summary_model_api_key:
        summary_model = _model(
            http,
            settings.summary_model_base_url or settings.model_base_url,
            settings.summary_model_name or settings.model_name,
            (
                settings.summary_model_api_key.get_secret_value()
                if settings.summary_model_api_key
                else settings.model_api_key.get_secret_value()
            ),
        )
    web_search = CollectorWebSearch(build_live_collectors(settings, http))
    github_search = GitHubRepositorySearch(
        http,
        settings.github_token.get_secret_value() if settings.github_token else None,
    )

    async def handle(user_id: str, text: str, trace_id: str) -> str:
        async with session_factory() as session:
            conversations = ConversationRepository(session)
            if is_new_conversation_command(text):
                await conversations.start_new(account_id, user_id)
                return "已开启新对话。长期记忆仍然保留。"
            conversation = await conversations.get_or_create(account_id, user_id)
            history = await conversations.history(conversation.id)
            await conversations.append_message(
                conversation.id, Role.USER, text, trace_id
            )
            dependencies = ResearchDependencies(
                session, user_id, trace_id, web_search, github_search
            )
            memories = await dependencies.memory.recall_memory(user_id, text, 5)
            skills = [
                item.model_dump(mode="json")
                for item in await dependencies.skills.list_active()
            ]
            if is_explicit_preference(text):
                candidate = await dependencies.memory.propose(
                    user_id, text, [trace_id], "explicit_user", conflict_key="chat_preference"
                )
                await dependencies.memory.activate(candidate.id)
                memories = await dependencies.memory.recall_memory(user_id, text, 5)

            sink = build_observability_sink(PostgresEventSink(session), settings)
            registry = build_conversation_tool_registry(
                dependencies, trace_id=trace_id, event_sink=sink
            )
            context = ContextManager(
                summary_model=ModelSummaryAdapter(summary_model),
                artifact_store=ContextArtifactRepository(session),
            )
            request = AgentRequest(run_id=trace_id, user_id=user_id, objective=text)
            runtime = AgentRuntime(
                model=main_model,
                tools=registry,
                event_sink=sink,
                context_manager=context,
                max_steps=settings.agent_max_steps,
                timeout_seconds=settings.model_timeout_seconds,
                emit_content=settings.langfuse_include_content,
            )
            result = await runtime.run(
                request, context.build(request, memories, skills, history=history)
            )
            rendered = render_agent_result(result)
            await conversations.append_message(
                conversation.id, Role.ASSISTANT, rendered, trace_id
            )
            return rendered

    return handle
