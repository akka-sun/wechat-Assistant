# InsightFlow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a deployable WeCom information-monitoring agent with a from-scratch Pi-inspired agent loop, evidence-bound outputs, layered memory, and self-summarizing versioned skills.

**Architecture:** Deterministic Python services collect, normalize, deduplicate, schedule, validate, and deliver data. A single minimal agent runtime owns model turns and tool calls; memory and skills are explicit repositories with candidate, evaluation, approval, activation, and rollback gates.

**Tech Stack:** Python 3.11, FastAPI, Pydantic 2, SQLAlchemy 2 async, Alembic, PostgreSQL, Redis, APScheduler, httpx, feedparser, pytest, pytest-asyncio, respx, Docker Compose, optional Langfuse.

## Global Constraints

- Do not use LangGraph, LangChain, CrewAI, MCP, a multi-agent framework, or a workflow DSL.
- Keep one Research Agent; collectors, deduplication, scheduling, validation, persistence, and delivery remain deterministic code.
- Keep `src/insightflow/runtime/loop.py` at or below 300 physical lines.
- Default `max_steps` is exactly `6`.
- The agent has exactly six tools: `search_items`, `search_web`, `recall_memory`, `save_candidate_memory`, `list_skills`, and `load_skill`.
- WeCom delivery and arbitrary database/file writes are never agent-callable tools.
- Candidate memories and skills cannot affect production until their gates pass.
- Skills contain only metadata plus `Procedure`, `Pitfalls`, and `Verification`; they cannot contain scripts or expand tool permissions.
- PostgreSQL full-text/tag retrieval is the first implementation; do not add pgvector.
- Langfuse is optional; disabling it must not disable local event persistence.
- All external I/O is async, bounded by timeouts, and covered by deterministic fakes in tests.
- Every task follows red-green-refactor and ends with a focused commit.

---

## Target File Map

```text
.
├── pyproject.toml
├── .env.example
├── docker-compose.yml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/0001_initial.py
├── src/insightflow/
│   ├── app.py                    # FastAPI composition root
│   ├── config.py                 # validated environment settings
│   ├── api/                      # health, subscriptions, feedback, WeCom callbacks
│   ├── domain/                   # Pydantic domain contracts and enums
│   ├── db/                       # SQLAlchemy base, session, ORM rows, repositories
│   ├── collectors/               # RSS, GitHub, arXiv adapters
│   ├── pipeline/                 # normalization, deduplication, research orchestration
│   ├── runtime/                  # model port, context, tools, events, agent loop
│   ├── tools/                    # six domain tool implementations
│   ├── memory/                   # recall, ranking, candidate curation
│   ├── skills/                   # schema, catalog, reflector, evaluation, lifecycle
│   ├── feedback/                 # preference updates
│   ├── delivery/                 # WeCom rendering and idempotent sending
│   ├── scheduling/               # APScheduler jobs and Redis locks
│   ├── observability/            # PostgreSQL and optional Langfuse event sinks
│   └── evaluation/               # metrics and replay runner
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── e2e/
│   ├── fixtures/
│   └── fakes/
└── evals/cases.jsonl
```

## Task 1: Bootstrap the Application and Configuration

**Files:**
- Create: `pyproject.toml`
- Create: `.env.example`
- Create: `src/insightflow/__init__.py`
- Create: `src/insightflow/config.py`
- Create: `src/insightflow/app.py`
- Create: `tests/unit/test_config.py`
- Create: `tests/integration/test_health.py`

**Interfaces:**
- Produces: `Settings`, `get_settings() -> Settings`, `create_app(settings: Settings | None = None) -> FastAPI`.
- Later tasks receive settings through constructor arguments; they must not read environment variables directly.

- [ ] **Step 1: Write failing configuration and health tests**

```python
# tests/unit/test_config.py
from insightflow.config import Settings

def test_settings_rejects_non_positive_agent_steps():
    try:
        Settings(database_url="postgresql+asyncpg://u:p@db/app", redis_url="redis://redis/0", agent_max_steps=0)
    except ValueError as exc:
        assert "agent_max_steps" in str(exc)
    else:
        raise AssertionError("expected validation error")

# tests/integration/test_health.py
from fastapi.testclient import TestClient
from insightflow.app import create_app
from insightflow.config import Settings

def test_health_returns_service_name():
    settings = Settings(database_url="postgresql+asyncpg://u:p@db/app", redis_url="redis://redis/0")
    response = TestClient(create_app(settings)).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "insightflow"}
```

- [ ] **Step 2: Run the tests and verify import failure**

Run: `python -m pytest tests/unit/test_config.py tests/integration/test_health.py -q`

Expected: FAIL because `insightflow.config` and `insightflow.app` do not exist.

- [ ] **Step 3: Add package metadata and minimal implementation**

```toml
# pyproject.toml
[project]
name = "insightflow"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
  "fastapi>=0.115,<1",
  "uvicorn[standard]>=0.34,<1",
  "pydantic>=2.10,<3",
  "pydantic-settings>=2.7,<3",
  "sqlalchemy[asyncio]>=2.0,<3",
  "asyncpg>=0.30,<1",
  "alembic>=1.14,<2",
  "redis>=5.2,<7",
  "apscheduler>=3.11,<4",
  "httpx>=0.28,<1",
  "feedparser>=6.0,<7",
]

[project.optional-dependencies]
dev = ["pytest>=8.3,<9", "pytest-asyncio>=0.25,<1", "respx>=0.22,<1", "ruff>=0.9,<1"]

[tool.pytest.ini_options]
pythonpath = ["src"]
asyncio_mode = "auto"
```

```python
# src/insightflow/config.py
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    redis_url: str
    agent_max_steps: int = Field(default=6, ge=1, le=12)
    model_timeout_seconds: float = Field(default=30.0, gt=0)
    wecom_webhook_url: str | None = None
    langfuse_enabled: bool = False

@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
```

```python
# src/insightflow/app.py
from fastapi import FastAPI
from insightflow.config import Settings, get_settings

def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="InsightFlow")
    app.state.settings = settings or get_settings()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "insightflow"}

    return app
```

Run Uvicorn in factory mode with `uvicorn insightflow.app:create_app --factory`; this avoids constructing settings during module import and keeps tests independent from a developer's environment.

- [ ] **Step 4: Install and run tests**

Run: `python -m pip install -e ".[dev]" && python -m pytest tests/unit/test_config.py tests/integration/test_health.py -q`

Expected: `2 passed`.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml .env.example src tests
git commit -m "chore: bootstrap InsightFlow service"
```

## Task 2: Define Domain Contracts and Database Schema

**Files:**
- Create: `src/insightflow/domain/models.py`
- Create: `src/insightflow/db/base.py`
- Create: `src/insightflow/db/session.py`
- Create: `src/insightflow/db/tables.py`
- Create: `alembic.ini`
- Create: `alembic/env.py`
- Create: `alembic/versions/0001_initial.py`
- Create: `src/insightflow/api/subscriptions.py`
- Create: `tests/unit/domain/test_models.py`
- Create: `tests/integration/db/test_schema.py`
- Create: `tests/integration/api/test_subscriptions.py`

**Interfaces:**
- Produces: enums `ItemKind`, `MemoryStatus`, `SkillStatus`, `FeedbackKind`; models `RawItem`, `Evidence`, `Claim`, `Digest`, `AgentRequest`, `AgentResult`; `create_session_factory(database_url)`.
- All timestamps are timezone-aware UTC and all public identifiers are UUID strings.

- [ ] **Step 1: Write failing domain validation tests**

```python
from datetime import UTC, datetime
from pydantic import ValidationError
from insightflow.domain.models import Claim, Evidence

def test_claim_requires_evidence_for_verified_state():
    try:
        Claim(text="A released v2", confidence=0.9, verified=True, evidence_ids=[])
    except ValidationError as exc:
        assert "evidence_ids" in str(exc)
    else:
        raise AssertionError("verified claim accepted without evidence")

def test_evidence_requires_http_url():
    try:
        Evidence(id="e1", url="file:///tmp/a", excerpt="x", published_at=datetime.now(UTC))
    except ValidationError:
        pass
    else:
        raise AssertionError("non-http evidence URL accepted")
```

- [ ] **Step 2: Verify the tests fail**

Run: `python -m pytest tests/unit/domain/test_models.py -q`

Expected: FAIL because the domain module is missing.

- [ ] **Step 3: Implement the contracts and ORM tables**

```python
# src/insightflow/domain/models.py
from datetime import datetime
from enum import StrEnum
from pydantic import BaseModel, Field, HttpUrl, model_validator

class ItemKind(StrEnum):
    RSS = "rss"
    GITHUB_RELEASE = "github_release"
    GITHUB_ISSUE = "github_issue"
    ARXIV = "arxiv"

class MemoryStatus(StrEnum):
    CANDIDATE = "candidate"
    ACTIVE = "active"
    CORRECTED = "corrected"
    ARCHIVED = "archived"

class SkillStatus(StrEnum):
    CANDIDATE = "candidate"
    ACTIVE = "active"
    ARCHIVED = "archived"

class FeedbackKind(StrEnum):
    USEFUL = "useful"
    IRRELEVANT = "irrelevant"
    LESS_FROM_SOURCE = "less_from_source"
    DEEP_DIVE = "deep_dive"
    APPROVE_SKILL = "approve_skill"
    REJECT_SKILL = "reject_skill"

class Evidence(BaseModel):
    id: str
    url: HttpUrl
    excerpt: str = Field(min_length=1, max_length=2000)
    published_at: datetime

class Claim(BaseModel):
    text: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    verified: bool = False
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def verified_has_evidence(self) -> "Claim":
        if self.verified and not self.evidence_ids:
            raise ValueError("verified claims require evidence_ids")
        return self

class AgentRequest(BaseModel):
    run_id: str
    user_id: str
    objective: str

class AgentResult(BaseModel):
    title: str
    summary: str
    claims: list[Claim]
    output_type: str = Field(pattern="^(digest|alert)$")
```

Create ORM rows for every entity named in design section 10. Add database constraints for normalized item URL/external ID, skill `(name, version)`, and delivery `(user_id, event_cluster_id, delivery_type)`.

Add `POST /subscriptions` accepting `user_id`, `topics`, `negative_keywords`, `sources`, `digest_cron`, and `alert_threshold`; return `201` with the persisted UUID. Add `GET /subscriptions/{subscription_id}` and return `404` for an unknown UUID. Validate `alert_threshold` in `[0, 1]` and reject unsupported sources outside `rss`, `github`, and `arxiv`.

- [ ] **Step 4: Add and exercise the migration**

Run: `docker compose up -d postgres && alembic upgrade head && alembic downgrade base && alembic upgrade head`

Expected: all three Alembic commands exit `0`.

- [ ] **Step 5: Run domain and schema tests**

Run: `python -m pytest tests/unit/domain/test_models.py tests/integration/db/test_schema.py tests/integration/api/test_subscriptions.py -q`

Expected: all tests pass and PostgreSQL reports the expected unique constraints.

- [ ] **Step 6: Commit**

```bash
git add src/insightflow/domain src/insightflow/db alembic alembic.ini tests
git commit -m "feat: add domain model and persistence schema"
```

## Task 3: Implement Source Collectors

**Files:**
- Create: `src/insightflow/collectors/base.py`
- Create: `src/insightflow/collectors/rss.py`
- Create: `src/insightflow/collectors/github.py`
- Create: `src/insightflow/collectors/arxiv.py`
- Create: `tests/fixtures/rss.xml`
- Create: `tests/fixtures/github_release.json`
- Create: `tests/fixtures/arxiv.xml`
- Create: `tests/unit/collectors/test_collectors.py`

**Interfaces:**
- Produces: `Collector.collect(cursor: str | None) -> CollectBatch`, `CollectedItem`, `CollectBatch(items, next_cursor)`.
- Collectors return source-native data only; they do not write to the database or call the LLM.

- [ ] **Step 1: Write a failing common contract test**

```python
import pytest
from insightflow.collectors.github import GitHubCollector

@pytest.mark.asyncio
async def test_github_collector_maps_release_and_cursor(github_http):
    collector = GitHubCollector(github_http, owner="acme", repo="agent")
    batch = await collector.collect(cursor="2026-08-01T00:00:00Z")
    assert batch.items[0].external_id == "release:42"
    assert batch.items[0].canonical_url == "https://github.com/acme/agent/releases/tag/v2"
    assert batch.next_cursor == "2026-08-02T10:00:00Z"
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/collectors/test_collectors.py -q`

Expected: FAIL because collector interfaces do not exist.

- [ ] **Step 3: Implement typed collectors with explicit timeouts**

```python
# src/insightflow/collectors/base.py
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

@dataclass(frozen=True)
class CollectedItem:
    source: str
    external_id: str
    canonical_url: str
    title: str
    body: str
    published_at: datetime
    metadata: dict[str, object]

@dataclass(frozen=True)
class CollectBatch:
    items: list[CollectedItem]
    next_cursor: str | None

class Collector(Protocol):
    async def collect(self, cursor: str | None) -> CollectBatch: ...
```

Use `httpx.AsyncClient(timeout=10.0)` injection. RSS and arXiv parse fixture XML with `feedparser`; GitHub sends `If-Modified-Since` when a cursor is present and treats HTTP `304` as an empty batch preserving the cursor.

- [ ] **Step 4: Test success, empty feeds, timeout, and malformed entries**

Run: `python -m pytest tests/unit/collectors/test_collectors.py -q`

Expected: tests pass for all three collectors without network access.

- [ ] **Step 5: Commit**

```bash
git add src/insightflow/collectors tests/fixtures tests/unit/collectors
git commit -m "feat: collect RSS GitHub and arXiv updates"
```

## Task 4: Normalize, Persist, and Deduplicate Events

**Files:**
- Create: `src/insightflow/pipeline/normalize.py`
- Create: `src/insightflow/pipeline/deduplicate.py`
- Create: `src/insightflow/db/repositories/items.py`
- Create: `tests/unit/pipeline/test_normalize.py`
- Create: `tests/integration/pipeline/test_deduplicate.py`

**Interfaces:**
- Produces: `normalize_url(url: str) -> str`, `content_fingerprint(title, body) -> str`, `ItemRepository.upsert_batch(items) -> UpsertSummary`, `Deduplicator.cluster(item_ids) -> list[EventCluster]`.
- Exact URL/external-ID duplicates are deterministic; fuzzy event grouping uses normalized token Jaccard with threshold `0.82`, not an LLM.

- [ ] **Step 1: Write failing canonicalization and idempotency tests**

```python
from insightflow.pipeline.normalize import normalize_url

def test_normalize_url_drops_tracking_and_fragment():
    value = normalize_url("https://EXAMPLE.com/a/?utm_source=x&b=2#top")
    assert value == "https://example.com/a?b=2"

async def test_upsert_same_external_item_is_idempotent(item_repository, raw_item):
    first = await item_repository.upsert_batch([raw_item])
    second = await item_repository.upsert_batch([raw_item])
    assert first.inserted == 1
    assert second.inserted == 0
    assert second.unchanged == 1
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/pipeline/test_normalize.py tests/integration/pipeline/test_deduplicate.py -q`

Expected: FAIL because normalization and repository code is missing.

- [ ] **Step 3: Implement deterministic normalization and clustering**

Use SHA-256 over lowercase normalized title plus whitespace-collapsed body. Strip `utm_*`, `spm`, `ref`, fragments, default ports, and trailing slash. Event clustering requires a matching topic tag and Jaccard score `>= 0.82`; otherwise create a new cluster.

- [ ] **Step 4: Run focused tests**

Run: `python -m pytest tests/unit/pipeline tests/integration/pipeline -q`

Expected: all tests pass, including concurrent upsert returning one inserted row.

- [ ] **Step 5: Commit**

```bash
git add src/insightflow/pipeline src/insightflow/db/repositories/items.py tests
git commit -m "feat: normalize and deduplicate monitored events"
```

## Task 5: Build Runtime Contracts, Tool Registry, and Local Event Sink

**Files:**
- Create: `src/insightflow/runtime/messages.py`
- Create: `src/insightflow/runtime/model.py`
- Create: `src/insightflow/runtime/tools.py`
- Create: `src/insightflow/runtime/events.py`
- Create: `src/insightflow/observability/postgres_sink.py`
- Create: `tests/fakes/model.py`
- Create: `tests/unit/runtime/test_tools.py`
- Create: `tests/integration/observability/test_postgres_sink.py`

**Interfaces:**
- Produces: `ModelPort.complete(messages, tools, timeout_seconds) -> ModelResponse`, `ToolSpec`, `ToolRegistry.register()`, `ToolRegistry.execute()`, `RuntimeEvent`, `EventSink.emit(event)`.
- Tool errors exposed to the model contain only `code`, `message`, and `retryable`.

- [ ] **Step 1: Write failing registry safety tests**

```python
import pytest
from insightflow.runtime.tools import ToolRegistry, ToolSpec

@pytest.mark.asyncio
async def test_registry_rejects_unknown_tool_without_calling_handler():
    registry = ToolRegistry()
    result = await registry.execute("drop_database", {})
    assert result.ok is False
    assert result.error.code == "unknown_tool"

def test_registry_rejects_duplicate_names():
    registry = ToolRegistry()
    spec = ToolSpec(name="search_items", description="x", input_schema={"type": "object"}, handler=lambda _: None)
    registry.register(spec)
    with pytest.raises(ValueError, match="duplicate tool"):
        registry.register(spec)
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/runtime/test_tools.py -q`

Expected: FAIL because runtime contracts are missing.

- [ ] **Step 3: Implement typed contracts and sanitized execution**

Define `Role`, `Message`, `ToolCall`, `ToolResult`, `ModelResponse`, and `Usage`. Validate arguments against each tool's Pydantic input model before invoking its async handler. Emit `tool_started`, `tool_completed`, or `tool_failed` with redacted argument summaries.

- [ ] **Step 4: Persist events locally**

Implement `PostgresEventSink.emit` as an append-only insert into the runtime event table. Assert that an event containing `authorization`, `api_key`, or `webhook` fields stores `"[REDACTED]"`.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/unit/runtime tests/integration/observability -q`

```bash
git add src/insightflow/runtime src/insightflow/observability tests
git commit -m "feat: add typed runtime tools and event stream"
```

## Task 6: Implement Context Management and the Pi-Inspired Agent Loop

**Files:**
- Create: `src/insightflow/runtime/context.py`
- Create: `src/insightflow/runtime/loop.py`
- Create: `src/insightflow/runtime/errors.py`
- Create: `src/insightflow/runtime/openai_model.py`
- Create: `tests/unit/runtime/test_context.py`
- Create: `tests/unit/runtime/test_loop.py`
- Create: `tests/unit/runtime/test_openai_model.py`

**Interfaces:**
- Consumes: Task 5 `ModelPort`, `ToolRegistry`, `EventSink`, and message contracts.
- Produces: `ContextManager.build(request, memories, skill_index)`, `ContextManager.compact(messages, budget)`, `AgentRuntime.run(request, seed_messages) -> AgentResult`.

- [ ] **Step 1: Write failing multi-turn and max-step tests**

```python
import pytest
from insightflow.runtime.loop import AgentRuntime
from insightflow.runtime.errors import MaxStepsExceeded

@pytest.mark.asyncio
async def test_loop_executes_tool_then_returns_valid_result(runtime_factory, fake_model):
    fake_model.queue_tool_call("search_items", {"query": "agent memory"})
    fake_model.queue_final({"title": "Update", "summary": "Found one", "claims": [], "output_type": "digest"})
    result = await runtime_factory(fake_model).run(request())
    assert result.title == "Update"
    assert fake_model.calls == 2

@pytest.mark.asyncio
async def test_loop_stops_after_six_tool_turns(runtime_factory, looping_model):
    with pytest.raises(MaxStepsExceeded):
        await runtime_factory(looping_model, max_steps=6).run(request())
    assert looping_model.calls == 6
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/runtime/test_context.py tests/unit/runtime/test_loop.py -q`

Expected: FAIL because context and loop modules are missing.

- [ ] **Step 3: Implement the minimal loop**

The loop must wrap every model call with `asyncio.timeout`, append tool calls and results in provider-neutral messages, attempt structured output repair once, emit every lifecycle event, and raise `MaxStepsExceeded` after exactly six model turns by default.

Context compaction keeps the system message, current objective, all evidence IDs/URLs/timestamps, the most recent four messages, and a deterministic summary of older tool results. It must never summarize secrets or raw headers.

Implement `OpenAICompatibleModel` with injected `httpx.AsyncClient`, `base_url`, `api_key`, and `model_name`. POST to `/chat/completions`, translate provider tool calls into Task 5 contracts, capture prompt/completion tokens, and convert `401`, `429`, timeout, and malformed JSON into typed sanitized runtime errors. `respx` tests must assert the authorization header is sent but never included in raised errors or events.

- [ ] **Step 4: Verify behavior and size constraint**

Run: `python -m pytest tests/unit/runtime -q`

Run: `python -c "from pathlib import Path; p=Path('src/insightflow/runtime/loop.py'); assert len(p.read_text(encoding='utf-8').splitlines()) <= 300"`

Expected: tests pass and line-count command exits `0`.

- [ ] **Step 5: Commit**

```bash
git add src/insightflow/runtime tests/unit/runtime
git commit -m "feat: implement minimal Pi-inspired agent loop"
```

## Task 7: Implement the Six Domain Tools and Research Service

**Files:**
- Create: `src/insightflow/tools/search_items.py`
- Create: `src/insightflow/tools/search_web.py`
- Create: `src/insightflow/tools/memory_tools.py`
- Create: `src/insightflow/tools/skill_tools.py`
- Create: `src/insightflow/tools/registry.py`
- Create: `src/insightflow/pipeline/research.py`
- Create: `src/insightflow/pipeline/validate_output.py`
- Create: `tests/unit/tools/test_registry.py`
- Create: `tests/unit/pipeline/test_validate_output.py`

**Interfaces:**
- Produces: `build_research_tool_registry(deps) -> ToolRegistry`, `ResearchService.run(cluster_id, user_id) -> AgentResult`, `validate_evidence_bound_result(result, evidence) -> AgentResult`.
- `search_web` returns normalized evidence records and cannot write memory or skills.

- [ ] **Step 1: Write failing exact-tool-set test**

```python
def test_research_registry_exposes_exactly_six_tools(deps):
    registry = build_research_tool_registry(deps)
    assert set(registry.names()) == {
        "search_items", "search_web", "recall_memory",
        "save_candidate_memory", "list_skills", "load_skill",
    }
```

- [ ] **Step 2: Write failing evidence-gate test**

```python
def test_verified_claim_with_unknown_evidence_is_rejected():
    result = AgentResult(title="x", summary="y", output_type="alert", claims=[
        Claim(text="breaking change", confidence=.9, verified=True, evidence_ids=["missing"])
    ])
    with pytest.raises(UnknownEvidenceError):
        validate_evidence_bound_result(result, evidence=[])
```

- [ ] **Step 3: Implement tools and validation**

Each tool has a dedicated Pydantic input/output model. `load_skill` rejects non-active versions. `save_candidate_memory` can only create `candidate` rows. Alerts require every claim to be verified, at least one official source, and overall confidence `>= 0.75`; otherwise convert the result to a digest with a `待确认` marker.

- [ ] **Step 4: Run focused tests and commit**

Run: `python -m pytest tests/unit/tools tests/unit/pipeline -q`

```bash
git add src/insightflow/tools src/insightflow/pipeline tests/unit
git commit -m "feat: add bounded research tools and evidence gate"
```

## Task 8: Implement Layered Memory and Controlled Curation

**Files:**
- Create: `src/insightflow/memory/models.py`
- Create: `src/insightflow/memory/repository.py`
- Create: `src/insightflow/memory/ranking.py`
- Create: `src/insightflow/memory/curator.py`
- Create: `src/insightflow/memory/episodes.py`
- Create: `tests/unit/memory/test_ranking.py`
- Create: `tests/integration/memory/test_curator.py`
- Create: `tests/integration/memory/test_cross_turn.py`

**Interfaces:**
- Produces: `MemoryRepository.search(user_id, query, limit)`, `MemoryCurator.propose()`, `MemoryCurator.activate(candidate_id)`, `EpisodeRecorder.record(run)`.
- Ranking score: `0.45 * text_relevance + 0.30 * confidence + 0.15 * recency + 0.10 * usage`.

- [ ] **Step 1: Write failing ranking and candidate isolation tests**

```python
def test_active_recent_memory_outranks_stale_candidate():
    ranked = rank_memories([active_recent, candidate_recent, active_stale], now=fixed_now)
    assert ranked[0].id == active_recent.id
    assert all(item.status == "active" for item in ranked)

async def test_candidate_memory_is_not_returned_to_agent(memory_repository):
    await memory_repository.create_candidate(user_id="u1", content="likes RAG", evidence_ids=["e1"])
    assert await memory_repository.search("u1", "RAG", limit=5) == []
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/memory tests/integration/memory -q`

Expected: FAIL because memory services are missing.

- [ ] **Step 3: Implement curation rules**

Reject candidates without evidence, merge exact normalized duplicates, preserve conflicting active memories, and mark the new item as candidate with a conflict reference. Explicit user statements start at confidence `0.9`; model inferences start at `0.5`. Activation requires confidence `>= 0.75` or explicit user confirmation.

- [ ] **Step 4: Verify cross-turn behavior**

The integration scenario records an Episode on day one, activates a user preference, starts a day-two run, and asserts the context contains the active preference and related Episode but not raw tool payloads.

Run: `python -m pytest tests/unit/memory tests/integration/memory -q`

- [ ] **Step 5: Commit**

```bash
git add src/insightflow/memory tests/unit/memory tests/integration/memory
git commit -m "feat: add governed layered memory"
```

## Task 9: Implement Skill Schema, Catalog, and Progressive Loading

**Files:**
- Create: `src/insightflow/skills/models.py`
- Create: `src/insightflow/skills/parser.py`
- Create: `src/insightflow/skills/repository.py`
- Create: `src/insightflow/skills/catalog.py`
- Create: `tests/unit/skills/test_parser.py`
- Create: `tests/integration/skills/test_catalog.py`

**Interfaces:**
- Produces: `SkillDocument`, `parse_skill(markdown)`, `SkillCatalog.list_active()`, `SkillCatalog.load(name)`, `SkillRepository.create_candidate()`.
- Only active Skill metadata appears in the initial index; only active bodies can load.

- [ ] **Step 1: Write failing parser safety tests**

```python
def test_parser_accepts_only_three_sections(valid_skill_markdown):
    skill = parse_skill(valid_skill_markdown)
    assert skill.procedure
    assert skill.pitfalls
    assert skill.verification

@pytest.mark.parametrize("unsafe", ["## Scripts", "```python", "required_tools: [shell]"])
def test_parser_rejects_executable_or_unregistered_capability(unsafe, valid_skill_markdown):
    with pytest.raises(InvalidSkill):
        parse_skill(valid_skill_markdown + "\n" + unsafe)
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/skills/test_parser.py -q`

Expected: FAIL because skill modules are missing.

- [ ] **Step 3: Implement schema and progressive disclosure**

Allowed tools are the exact six names from Task 7. The catalog index returns `name`, `description`, `triggers`, and `version`; `load(name)` returns the full parsed body and records a `skill_loaded` event. Candidate and archived rows return `not_found` to the Agent tool.

- [ ] **Step 4: Run tests and commit**

Run: `python -m pytest tests/unit/skills tests/integration/skills -q`

```bash
git add src/insightflow/skills tests/unit/skills tests/integration/skills
git commit -m "feat: add safe progressively loaded skills"
```

## Task 10: Implement Skill Reflection, Replay Gate, Approval, and Rollback

**Files:**
- Create: `src/insightflow/skills/reflector.py`
- Create: `src/insightflow/skills/triggers.py`
- Create: `src/insightflow/skills/evaluator.py`
- Create: `src/insightflow/skills/lifecycle.py`
- Create: `tests/unit/skills/test_triggers.py`
- Create: `tests/unit/skills/test_reflector.py`
- Create: `tests/integration/skills/test_lifecycle.py`

**Interfaces:**
- Produces: `should_reflect(run, feedback_history) -> bool`, `SkillReflector.reflect(input) -> SkillProposal`, `SkillEvaluator.compare(candidate, baseline, cases) -> EvaluationDecision`, `SkillLifecycle.approve/reject/rollback`.

- [ ] **Step 1: Write failing trigger matrix tests**

```python
@pytest.mark.parametrize(("tool_calls", "recovered", "corrected", "positive_streak", "expected"), [
    (4, False, False, 0, True),
    (1, True, False, 0, True),
    (1, False, True, 0, True),
    (1, False, False, 2, True),
    (3, False, False, 1, False),
])
def test_reflection_trigger_matrix(tool_calls, recovered, corrected, positive_streak, expected):
    assert should_reflect(run(tool_calls, recovered, corrected), history(positive_streak)) is expected
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/skills/test_triggers.py tests/unit/skills/test_reflector.py -q`

Expected: FAIL because trigger and reflector modules are missing.

- [ ] **Step 3: Implement structured proposals**

The reflector receives only a sanitized trajectory summary and existing skill summaries. Its output schema is `action: Literal['create','patch','none']`, `skill_name`, `reason`, and `document`. Parse and safety-check the proposed document before saving it as candidate. Hash `(action, skill_name, normalized_document)` to suppress repeatedly rejected proposals.

- [ ] **Step 4: Implement replay gate and lifecycle**

Approve only when task success or relevance improves and Groundedness, duplicate rate, critical recall, latency, and cost remain within configured limits. Human approval is a separate required boolean. Activating a version archives the previous active version atomically. Rollback reactivates the previous passing version and archives the regressed one.

- [ ] **Step 5: Run lifecycle tests and commit**

Run: `python -m pytest tests/unit/skills tests/integration/skills -q`

```bash
git add src/insightflow/skills tests/unit/skills tests/integration/skills
git commit -m "feat: govern self-summarized skill lifecycle"
```

## Task 11: Implement Feedback and Preference Learning

**Files:**
- Create: `src/insightflow/feedback/models.py`
- Create: `src/insightflow/feedback/service.py`
- Create: `src/insightflow/feedback/preferences.py`
- Create: `src/insightflow/api/feedback.py`
- Create: `tests/unit/feedback/test_preferences.py`
- Create: `tests/integration/api/test_feedback.py`

**Interfaces:**
- Produces: `FeedbackService.record(command)`, `PreferenceLearner.propose(profile, feedback) -> ProfileCandidate`.
- Explicit feedback updates are candidates with evidence linking to the feedback row; they are not in-place mutations.

- [ ] **Step 1: Write failing bounded-update test**

```python
def test_irrelevant_feedback_lowers_topic_weight_by_bounded_delta():
    profile = profile_with(topic="model_training", weight=0.60)
    candidate = learner.propose(profile, feedback(kind="irrelevant", topic="model_training"))
    assert candidate.topics["model_training"] == 0.50
    assert profile.topics["model_training"] == 0.60
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/feedback tests/integration/api/test_feedback.py -q`

Expected: FAIL because feedback modules are missing.

- [ ] **Step 3: Implement deterministic preference deltas**

`useful` adds `0.10`, `irrelevant` subtracts `0.10`, and `less_from_source` subtracts `0.15` from source weight, always clamped to `[0, 1]`. `deep_dive` creates a follow-up research request without changing preference until its result receives feedback.

- [ ] **Step 4: Test and commit**

Run: `python -m pytest tests/unit/feedback tests/integration/api/test_feedback.py -q`

```bash
git add src/insightflow/feedback src/insightflow/api/feedback.py tests
git commit -m "feat: learn versioned preferences from feedback"
```

## Task 12: Implement WeCom Rendering, Delivery, and Skill Approval Commands

**Files:**
- Create: `src/insightflow/delivery/wecom.py`
- Create: `src/insightflow/delivery/render.py`
- Create: `src/insightflow/delivery/service.py`
- Create: `src/insightflow/api/wecom.py`
- Create: `tests/unit/delivery/test_render.py`
- Create: `tests/integration/delivery/test_wecom.py`
- Create: `tests/integration/api/test_wecom.py`

**Interfaces:**
- Produces: `WeComClient.send(payload)`, `DeliveryService.deliver(command) -> DeliveryOutcome`, callback command parser for feedback and skill approval.
- Delivery uses persisted idempotency key `(user_id, event_cluster_id, delivery_type)`.

- [ ] **Step 1: Write failing idempotency test**

```python
async def test_duplicate_delivery_sends_once(delivery_service, wecom_mock, digest):
    first = await delivery_service.deliver(digest)
    second = await delivery_service.deliver(digest)
    assert first.status == "sent"
    assert second.status == "duplicate"
    assert wecom_mock.call_count == 1
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/delivery tests/integration/delivery tests/integration/api/test_wecom.py -q`

Expected: FAIL because delivery modules are missing.

- [ ] **Step 3: Implement rendering and delivery**

Render digest, alert, and skill-candidate templates. Skill approval messages include candidate name, reason, evidence run IDs, replay delta, and exact `批准技能 <candidate_id>` / `拒绝技能 <candidate_id>` commands. HTTP requests use a ten-second timeout and never log the webhook URL.

- [ ] **Step 4: Run tests and commit**

Run: `python -m pytest tests/unit/delivery tests/integration/delivery tests/integration/api/test_wecom.py -q`

```bash
git add src/insightflow/delivery src/insightflow/api/wecom.py tests
git commit -m "feat: deliver idempotent WeCom research updates"
```

## Task 13: Add Scheduling, Locks, Orchestration, and Degradation

**Files:**
- Create: `src/insightflow/scheduling/locks.py`
- Create: `src/insightflow/scheduling/jobs.py`
- Create: `src/insightflow/pipeline/orchestrator.py`
- Modify: `src/insightflow/app.py`
- Create: `tests/unit/scheduling/test_locks.py`
- Create: `tests/integration/pipeline/test_orchestrator.py`

**Interfaces:**
- Produces: `RedisLock.acquire(key, ttl)`, `collect_job()`, `digest_job()`, `ResearchOrchestrator.process(cluster_id, user_id)`.
- Job retries are deterministic and bounded; the LLM does not control scheduling.

- [ ] **Step 1: Write failing overlapping-job test**

```python
async def test_second_digest_job_skips_when_lock_is_held(job_runner, redis_lock):
    await redis_lock.acquire("digest:u1:2026-08-03", ttl=300)
    outcome = await job_runner.run_digest("u1", date(2026, 8, 3))
    assert outcome.status == "locked"
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/scheduling tests/integration/pipeline/test_orchestrator.py -q`

Expected: FAIL because scheduler and orchestrator modules are missing.

- [ ] **Step 3: Implement orchestration and fallback**

Pipeline order is collect, normalize, upsert, cluster, retrieve context, run Agent, validate, deliver, record Episode, and possibly reflect. Collector failure uses cached items with a freshness marker. Model timeout or `MaxStepsExceeded` calls a deterministic fallback writer using only verified existing evidence.

- [ ] **Step 4: Run tests and commit**

Run: `python -m pytest tests/unit/scheduling tests/integration/pipeline -q`

```bash
git add src/insightflow/scheduling src/insightflow/pipeline/orchestrator.py src/insightflow/app.py tests
git commit -m "feat: orchestrate resilient scheduled research"
```

## Task 14: Add Optional Langfuse Export Without Coupling

**Files:**
- Modify: `pyproject.toml`
- Create: `src/insightflow/observability/composite.py`
- Create: `src/insightflow/observability/langfuse_sink.py`
- Create: `tests/unit/observability/test_composite.py`
- Create: `tests/unit/observability/test_langfuse_sink.py`

**Interfaces:**
- Produces: `CompositeEventSink`, `LangfuseEventSink` implementing the Task 5 `EventSink` protocol.
- PostgreSQL remains the source of truth; Langfuse failures are recorded locally and never fail a research run.

- [ ] **Step 1: Write failing isolation test**

```python
async def test_langfuse_failure_does_not_block_local_sink(local_sink, failing_langfuse_sink, event):
    sink = CompositeEventSink([local_sink, failing_langfuse_sink])
    await sink.emit(event)
    assert await local_sink.contains(event.id)
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/observability -q`

Expected: FAIL because composite and Langfuse sinks are missing.

- [ ] **Step 3: Implement optional adapter**

Import the Langfuse SDK only inside the adapter constructor. When disabled, do not instantiate it. Map a research run to one trace and model/tool events to spans, sending only redacted summaries and identifiers.

Add an optional dependency group rather than a core dependency:

```toml
observability = ["langfuse>=3,<4"]
```

Place this key inside the existing `[project.optional-dependencies]` table next to `dev`.

- [ ] **Step 4: Test and commit**

Run: `python -m pytest tests/unit/observability tests/integration/observability -q`

```bash
git add pyproject.toml src/insightflow/observability tests
git commit -m "feat: export optional redacted Langfuse traces"
```

## Task 15: Implement Evaluation Metrics and Replay Runner

**Files:**
- Create: `src/insightflow/evaluation/metrics.py`
- Create: `src/insightflow/evaluation/replay.py`
- Create: `src/insightflow/evaluation/gates.py`
- Create: `evals/cases.jsonl`
- Create: `tests/unit/evaluation/test_metrics.py`
- Create: `tests/integration/evaluation/test_replay.py`

**Interfaces:**
- Produces: precision/recall, citation correctness/completeness, groundedness, duplicate rate, memory recall/precision, skill retrieval precision, adoption rate, regression rate; `ReplayRunner.run(cases, policy, skill_version) -> EvaluationReport`.

- [ ] **Step 1: Write failing metric examples**

```python
def test_precision_and_recall_at_k():
    predicted = ["e1", "e2", "e3"]
    relevant = {"e1", "e3", "e4", "e5"}
    assert precision_at_k(predicted, relevant, 3) == pytest.approx(2 / 3)
    assert recall_at_k(predicted, relevant, 3) == pytest.approx(1 / 2)

def test_groundedness_counts_supported_claims():
    assert groundedness([supported_claim, unsupported_claim]) == 0.5
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest tests/unit/evaluation -q`

Expected: FAIL because evaluation modules are missing.

- [ ] **Step 3: Implement metrics and versioned replay cases**

Each JSONL case contains `id`, `objective`, `fixtures`, `expected_event_ids`, `expected_skill_names`, and `required_claim_evidence`. The replay runner uses fake collectors, a scripted model, a frozen clock, and an isolated database schema. It persists dataset version, model script version, policy version, Skill version, metrics, latency, and synthetic token cost.

- [ ] **Step 4: Implement release gates**

Reject a candidate when Groundedness decreases, duplicate rate increases, critical-event recall decreases, latency exceeds baseline by more than 20%, or token cost exceeds baseline by more than 20%. Require either task success or relevance to improve.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/unit/evaluation tests/integration/evaluation -q`

```bash
git add src/insightflow/evaluation evals tests
git commit -m "feat: evaluate memory and skill evolution by replay"
```

## Task 16: Complete End-to-End Validation, Deployment, and Documentation

**Files:**
- Create: `docker-compose.yml`
- Create: `Dockerfile`
- Create: `README.md`
- Create: `docs/architecture.md`
- Create: `docs/demo-script.md`
- Create: `tests/e2e/test_learning_loop.py`
- Modify: `.env.example`

**Interfaces:**
- Consumes all previous tasks.
- Produces a reproducible local deployment and one deterministic end-to-end demonstration.

- [ ] **Step 1: Write the failing learning-loop scenario**

```python
async def test_monitor_research_feedback_skill_approval_and_reuse(system):
    first = await system.ingest_and_research("agent memory release")
    assert first.delivery.status == "sent"
    assert all(claim.evidence_ids for claim in first.result.claims if claim.verified)

    await system.feedback(first.digest_id, "useful")
    candidate = await system.reflect(first.run_id)
    assert candidate.status == "candidate"
    assert candidate.name == "verify-github-release"

    decision = await system.evaluate(candidate.id)
    assert decision.passed
    await system.approve_skill(candidate.id, human_approved=True)

    second = await system.ingest_and_research("another framework release")
    assert "verify-github-release" in second.trace.loaded_skills
    assert second.delivery.status == "sent"
```

- [ ] **Step 2: Verify the scenario fails before final composition**

Run: `python -m pytest tests/e2e/test_learning_loop.py -q`

Expected: FAIL until the composition root, Docker services, and all adapters are wired.

- [ ] **Step 3: Wire the application and deployment**

Docker Compose starts `api`, `postgres`, and `redis`. The API runs migrations before Uvicorn. `.env.example` documents database, Redis, model, GitHub, web-search, WeCom, and optional Langfuse fields using non-secret example values.

- [ ] **Step 4: Document exact setup and demo**

README commands must be executable as written:

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec api alembic upgrade head
docker compose exec api python -m pytest -q
```

`docs/demo-script.md` covers monitor → research → evidence → WeCom delivery → feedback → memory candidate → Skill candidate → replay result → approval → subsequent Skill reuse.

- [ ] **Step 5: Run full verification**

Run: `python -m ruff check src tests`

Run: `python -m pytest -q`

Run: `docker compose config`

Run: `docker compose up --build -d && docker compose exec api alembic upgrade head && docker compose exec api python -m pytest -q`

Expected: Ruff exits `0`, all host and container tests pass, and Compose config exits `0`.

- [ ] **Step 6: Commit**

```bash
git add Dockerfile docker-compose.yml .env.example README.md docs tests/e2e
git commit -m "docs: complete deployable InsightFlow learning loop"
```

## Final Acceptance Checklist

- [ ] `src/insightflow/runtime/loop.py` is no more than 300 physical lines.
- [ ] Runtime registry exposes exactly six tools.
- [ ] No dependency or import contains LangGraph, LangChain, CrewAI, or MCP.
- [ ] Candidate memories do not appear in Agent recall.
- [ ] Candidate or archived Skills cannot load.
- [ ] Skill content cannot add tools, scripts, secrets, or executable code.
- [ ] All verified claims reference persisted evidence.
- [ ] Alerts with insufficient evidence degrade to digest output.
- [ ] Delivery is idempotent under concurrent retries.
- [ ] PostgreSQL events remain available when Langfuse is disabled or failing.
- [ ] Replay gates prevent a regressed profile or Skill from becoming active.
- [ ] Human approval is required for Skill activation.
- [ ] Previous passing Skill versions can be restored atomically.
- [ ] The end-to-end test demonstrates later reuse of a self-summarized Skill.
- [ ] README setup succeeds in a clean Docker environment.
