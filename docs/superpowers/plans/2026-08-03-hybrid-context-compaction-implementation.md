# Hybrid Context Compaction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade InsightFlow's synchronous evidence-only compaction into a recoverable, evidence-safe, multi-tier pipeline with PostgreSQL artifacts and an independently configurable semantic summary model.

**Architecture:** Persist oversized results before shrinking them, group provider-neutral messages into atomic tool turns, and progressively apply budget and evidence-aware snipping based on input-token utilization. Above the semantic threshold, call an independent structured summary port, validate its references, cache it, and fall back to deterministic evidence compaction on any failure.

**Tech Stack:** Python 3.11+, asyncio, Pydantic 2, SQLAlchemy async, PostgreSQL 17, Alembic, pytest, pytest-asyncio, Ruff.

## Global Constraints

- Preserve every evidence ID, URL, and publication timestamp through every compaction strategy.
- Never pass `authorization`, `api_key`, `webhook`, `headers`, `raw_headers`, `cookie`, or `set-cookie` values to the summary model, events, previews, or stored artifacts.
- Never split an assistant tool call from its referenced tool result.
- Semantic compaction does not increment the six-turn primary Agent limit and runs at most twice per Agent run.
- Summary failure must fall back to deterministic compaction; only an over-hard-limit fallback raises `ContextBudgetExceeded`.
- Do not implement prompt-cache-TTL microcompaction, provider tokenizers, object storage, or subagents.

---

### Task 1: Add Recoverable Context Artifact Persistence

**Files:**
- Modify: `src/insightflow/db/tables.py`
- Create: `src/insightflow/db/repositories/context_artifacts.py`
- Create: `src/insightflow/runtime/context_safety.py`
- Create: `alembic/versions/0002_context_artifacts.py`
- Create: `tests/integration/context/test_artifacts.py`

**Interfaces:**
- Consumes: `AsyncSession`, UUID/timestamp table mixins, PostgreSQL JSON/text support.
- Produces: `ContextArtifactRepository.persist(trace_id, tool_name, content, evidence_ids) -> ContextArtifactRef` and `get(artifact_id) -> ContextArtifactRow | None`.

- [ ] **Step 1: Write failing artifact persistence tests**

```python
@pytest.mark.asyncio
async def test_persist_deduplicates_sanitized_content(session):
    repo = ContextArtifactRepository(session)
    first = await repo.persist("trace-1", "search_web", "body", ["ev-1"])
    second = await repo.persist("trace-1", "search_web", "body", ["ev-1"])
    assert first.id == second.id
    assert first.size_bytes == 4

@pytest.mark.asyncio
async def test_persist_never_stores_secret_fields(session):
    ref = await ContextArtifactRepository(session).persist(
        "trace-2", "search_web", '{"api_key":"secret","body":"safe"}', []
    )
    row = await ContextArtifactRepository(session).get(ref.id)
    assert "secret" not in row.content
    assert "[REDACTED]" in row.content
```

- [ ] **Step 2: Run tests and observe missing repository/table failure**

Run: `$env:TEST_DATABASE_URL='postgresql+asyncpg://insightflow:insightflow@localhost:54329/insightflow'; python -m pytest tests/integration/context/test_artifacts.py -q`

Expected: collection fails because `ContextArtifactRepository` does not exist.

- [ ] **Step 3: Implement row, migration, repository, and typed reference**

```python
class ContextArtifactRef(BaseModel):
    id: UUID
    size_bytes: int
    content_hash: str
    evidence_ids: list[str]

async def persist(self, trace_id: str, tool_name: str, content: str,
                  evidence_ids: list[str]) -> ContextArtifactRef:
    sanitized = sanitize_serialized_content(content)
    digest = hashlib.sha256(sanitized.encode("utf-8")).hexdigest()
    # INSERT ... ON CONFLICT(content_hash) DO NOTHING, then return existing/new row.
```

Migration `0002_context_artifacts` creates the table, a unique `content_hash`, a trace index, evidence ID array, size, content, and expiry timestamp.

- [ ] **Step 4: Apply migration and verify focused tests**

Run: `python -m alembic upgrade head`

Run: `$env:TEST_DATABASE_URL='postgresql+asyncpg://insightflow:insightflow@localhost:54329/insightflow'; python -m pytest tests/integration/context/test_artifacts.py tests/integration/db/test_schema.py -q`

Expected: all focused tests pass and `context_artifacts` exists.

- [ ] **Step 5: Commit**

```bash
git add src/insightflow/db src/insightflow/runtime/context_safety.py alembic/versions/0002_context_artifacts.py tests/integration/context tests/integration/db/test_schema.py
git commit -m "feat: persist recoverable context artifacts"
```

### Task 2: Add Atomic Turns and Progressive Deterministic Compaction

**Files:**
- Create: `src/insightflow/runtime/context_types.py`
- Modify: `src/insightflow/runtime/context_safety.py`
- Modify: `src/insightflow/runtime/context.py`
- Modify: `tests/unit/runtime/test_context.py`

**Interfaces:**
- Consumes: provider-neutral `Message`, `ToolCall`, `Role`, optional artifact repository.
- Produces: `ContextBudgetPolicy`, `ContextTurn`, `CompactionResult`, `ContextManager.compact(...)->CompactionResult`.

- [ ] **Step 1: Write failing policy, atomic-turn, and snip tests**

```python
def test_policy_uses_progressive_thresholds():
    policy = ContextBudgetPolicy(model_context_window=100_000, output_reserve_tokens=10_000)
    assert policy.strategy(40_000) == "none"
    assert policy.strategy(55_000) == "budget"
    assert policy.strategy(70_000) == "snip"
    assert policy.strategy(80_000) == "semantic"

def test_tool_call_and_result_are_never_split():
    result = manager.compact_deterministic(
        messages_with_two_tool_turns(), last_input_tokens=70_000
    )
    assert paired_call_ids(result.messages) == paired_result_ids(result.messages)

def test_snip_preserves_evidence_references():
    result = manager.compact_deterministic(
        duplicate_evidence_results(), last_input_tokens=70_000
    )
    assert "ev-1" in serialized(result.messages)
    assert '"status":"snipped"' in serialized(result.messages)
```

- [ ] **Step 2: Run focused tests and observe missing contracts**

Run: `python -m pytest tests/unit/runtime/test_context.py -q`

Expected: failure because the policy, result, and turn types are missing.

- [ ] **Step 3: Implement types, safety helpers, turn parser, budget, and snip**

```python
class ContextBudgetPolicy(BaseModel):
    model_context_window: int = 128_000
    output_reserve_tokens: int = 8_000
    budget_threshold: float = 0.50
    snip_threshold: float = 0.70
    semantic_threshold: float = 0.85
    recent_turns: int = 2
    max_semantic_compactions: int = 2

class CompactionResult(BaseModel):
    messages: list[Message]
    before_estimated_tokens: int
    after_estimated_tokens: int
    strategy: Literal["none", "budget", "snip", "semantic", "fallback"]
    removed_tool_results: int = 0
    preserved_evidence_count: int = 0
    summary_usage: Usage = Field(default_factory=Usage)
    cache_hit: bool = False
```

Turn parsing attaches consecutive `Role.TOOL` messages to the assistant call IDs they reference. Budgeting keeps sanitized head and tail. Snipping replaces old duplicate bodies with structured placeholders and protected references.

- [ ] **Step 4: Run context tests and Ruff**

Run: `python -m pytest tests/unit/runtime/test_context.py -q`

Run: `python -m ruff check src/insightflow/runtime tests/unit/runtime/test_context.py`

Expected: tests and Ruff pass.

- [ ] **Step 5: Commit**

```bash
git add src/insightflow/runtime/context.py src/insightflow/runtime/context_types.py src/insightflow/runtime/context_safety.py tests/unit/runtime/test_context.py
git commit -m "feat: add progressive deterministic context compaction"
```

### Task 3: Add Independent Structured Semantic Summarization

**Files:**
- Create: `src/insightflow/runtime/summary.py`
- Modify: `src/insightflow/runtime/context.py`
- Create: `tests/fakes/summary_model.py`
- Create: `tests/unit/runtime/test_context_summary.py`

**Interfaces:**
- Consumes: sanitized old turns, deterministic evidence/artifact indexes, `SummaryModelPort`.
- Produces: `SummaryRequest`, `ContextSummary`, `SummaryCache`, async semantic/fallback `ContextManager.compact()`.

- [ ] **Step 1: Write failing summary safety, validation, cache, and fallback tests**

```python
@pytest.mark.asyncio
async def test_summary_model_never_receives_secrets_or_headers():
    fake = FakeSummaryModel(valid_summary())
    await manager(fake).compact(secret_messages(), last_input_tokens=110_000)
    assert "secret" not in fake.requests[0].model_dump_json()
    assert "headers" not in fake.requests[0].model_dump_json().lower()

@pytest.mark.asyncio
async def test_unknown_summary_evidence_falls_back():
    fake = FakeSummaryModel(valid_summary(evidence_ids=["invented"]))
    result = await manager(fake).compact(messages_with_evidence("ev-1"), 110_000)
    assert result.strategy == "fallback"
    assert "invented" not in serialized(result.messages)

@pytest.mark.asyncio
async def test_identical_safe_transcript_uses_summary_cache():
    fake = FakeSummaryModel(valid_summary())
    await manager(fake).compact(messages, 110_000)
    second = await manager(fake).compact(messages, 110_000)
    assert second.cache_hit is True
    assert len(fake.requests) == 1
```

- [ ] **Step 2: Run tests and observe missing summary contracts**

Run: `python -m pytest tests/unit/runtime/test_context_summary.py -q`

Expected: collection fails because `SummaryModelPort` and structured summary contracts are missing.

- [ ] **Step 3: Implement structured summary port, validator, cache, and fallback**

```python
class SummaryModelPort(Protocol):
    async def summarize(self, request: SummaryRequest,
                        timeout_seconds: float) -> SummaryResponse: ...

class ContextSummary(BaseModel):
    objective: str = Field(min_length=1)
    completed_steps: list[str] = Field(default_factory=list)
    key_decisions: list[str] = Field(default_factory=list)
    failed_attempts: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    active_constraints: list[str] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
```

Call the summary model inside `asyncio.timeout`, validate reference subsets, cache by SHA-256 of canonical sanitized input, and return deterministic fallback for timeout, provider exception, invalid output, or unknown references.

- [ ] **Step 4: Run summary and existing runtime tests**

Run: `python -m pytest tests/unit/runtime/test_context_summary.py tests/unit/runtime/test_context.py tests/unit/runtime/test_loop.py -q`

Expected: all focused tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/insightflow/runtime/summary.py src/insightflow/runtime/context.py tests/fakes/summary_model.py tests/unit/runtime
git commit -m "feat: add safe semantic context summarization"
```

### Task 4: Integrate Async Compaction, Events, and Circuit Breaking

**Files:**
- Modify: `src/insightflow/runtime/loop.py`
- Modify: `src/insightflow/runtime/errors.py`
- Modify: `src/insightflow/runtime/events.py`
- Modify: `tests/unit/runtime/test_loop.py`
- Create: `tests/unit/runtime/test_compaction_events.py`

**Interfaces:**
- Consumes: async `ContextManager.compact`, `CompactionResult`, latest model `Usage.input_tokens`.
- Produces: compaction lifecycle events and `ContextBudgetExceeded` after hard-limit fallback or more than two semantic compactions.

- [ ] **Step 1: Write failing runtime integration tests**

```python
@pytest.mark.asyncio
async def test_summary_calls_do_not_consume_agent_turns():
    result = await runtime_with_summary_pressure().run(request())
    assert result.title == "Update"
    assert primary_model.calls == 2
    assert summary_model.calls == 1

@pytest.mark.asyncio
async def test_runtime_stops_semantic_compaction_after_two_attempts():
    with pytest.raises(ContextBudgetExceeded):
        await over_budget_runtime().run(request())
    assert summary_model.calls == 2

def test_compaction_events_never_contain_raw_content_or_secrets(events):
    payload = " ".join(event.model_dump_json() for event in events)
    assert "secret" not in payload
    assert "raw tool body" not in payload
```

- [ ] **Step 2: Run integration tests and observe sync-contract failures**

Run: `python -m pytest tests/unit/runtime/test_loop.py tests/unit/runtime/test_compaction_events.py -q`

Expected: failure because `AgentRuntime` does not await compaction or track input-token pressure.

- [ ] **Step 3: Implement runtime integration and sanitized events**

Track `last_input_tokens`, await compaction only at model-call boundaries, emit pressure/start/completed/fallback/budget-exceeded events using counts and usage only, and enforce the two-semantic-compaction limit independently of primary model steps.

```python
compaction = await self._context.compact(
    messages,
    last_input_tokens=last_input_tokens,
    trace_id=request.run_id,
    semantic_compactions=semantic_compactions,
)
messages = compaction.messages
if compaction.strategy == "semantic":
    semantic_compactions += 1
```

- [ ] **Step 4: Run all verification commands**

Run: `$env:TEST_DATABASE_URL='postgresql+asyncpg://insightflow:insightflow@localhost:54329/insightflow'; python -m pytest -q`

Run: `python -m ruff check src tests alembic`

Run: `python -c "from pathlib import Path; p=Path('src/insightflow/runtime/loop.py'); assert len(p.read_text(encoding='utf-8').splitlines()) <= 300"`

Expected: full tests and Ruff pass; `loop.py` remains at most 300 lines.

- [ ] **Step 5: Commit and push**

```bash
git add src/insightflow/runtime tests/unit/runtime
git commit -m "feat: integrate hybrid context compaction"
git push
```
