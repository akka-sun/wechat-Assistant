# Personal WeChat iLink Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect the existing InsightFlow research agent to one owner's personal WeChat through Tencent iLink, with restart-safe polling, reactive chat, and a 09:00 Asia/Shanghai digest.

**Architecture:** Add a thin `channels/weixin` protocol adapter and one durable channel-state table. Inject existing conversation, scheduling, delivery, memory, skill, evaluation, and observability services; do not create parallel implementations.

**Tech Stack:** Python 3.11+, FastAPI lifespan, HTTPX, Pydantic v2, SQLAlchemy async, PostgreSQL, Redis, APScheduler, pytest, respx.

## Global Constraints

- Native iLink HTTP only; no Hermes runtime, LangChain, or messaging SDK dependency.
- Local Docker Compose deployment; no public callback endpoint.
- Exactly one locally paired owner; direct text messages only.
- Default digest time is 09:00 in `Asia/Shanghai`.
- Main and optional summary models are OpenAI-compatible; summary falls back to main.
- Reuse existing runtime, memory, skills, Replay, delivery, scheduler, and event sinks.
- Delete existing source only after reference search and focused/full tests prove it redundant.
- Every task ends with a Chinese teaching note covering flow, design choice, and core-code reading pointers.

## File Map

- `src/insightflow/channels/weixin/models.py`: validated provider-neutral iLink DTOs.
- `src/insightflow/channels/weixin/credentials.py`: atomic secret-file persistence.
- `src/insightflow/channels/weixin/client.py`: login, poll, and send HTTP calls.
- `src/insightflow/channels/weixin/state.py`: owner/session/cursor repository.
- `src/insightflow/channels/weixin/poller.py`: lease, retry, dedupe, ordering, dispatch.
- `src/insightflow/channels/weixin/login.py`, `pair.py`: local-only administration CLIs.
- `src/insightflow/channels/weixin/delivery.py`: existing `DeliveryClient` adapter.
- `src/insightflow/composition.py`: one production composition root for runtime and channel handler.
- `src/insightflow/config.py`, `app.py`: validated settings and lifecycle wiring.
- `src/insightflow/db/tables.py`, `alembic/versions/*`: durable channel state and inbound uniqueness.
- `.env.example`, `docker-compose.yml`, `README.md`: local setup and persistent credential volume.

---

### Task 1: iLink configuration and protocol models

**Files:**
- Create: `src/insightflow/channels/__init__.py`
- Create: `src/insightflow/channels/weixin/__init__.py`
- Create: `src/insightflow/channels/weixin/models.py`
- Modify: `src/insightflow/config.py`
- Test: `tests/unit/channels/weixin/test_models.py`
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Produces: `WeixinUpdate`, `WeixinMessage`, `WeixinCredentials`, `WeixinChannelSettings`.
- Consumes: Pydantic settings and provider JSON only.

- [ ] **Step 1: Write failing model/config tests**

```python
def test_text_update_is_normalized():
    update = WeixinUpdate.model_validate(TEXT_UPDATE)
    assert update.message.text == "研究一下 Anthropic 的 Agent 岗位"
    assert update.context_token == "ctx-1"

def test_weixin_defaults(settings_env):
    settings = Settings()
    assert settings.weixin_enabled is False
    assert settings.weixin_timezone == "Asia/Shanghai"
    assert settings.weixin_digest_hour == 9
```

- [ ] **Step 2: Verify red state**

Run: `pytest tests/unit/channels/weixin/test_models.py tests/unit/test_config.py -q`
Expected: import/field failures for missing Weixin types and settings.

- [ ] **Step 3: Implement minimal strict DTOs and settings**

```python
class WeixinCredentials(BaseModel):
    account_id: str = Field(min_length=1)
    token: SecretStr
    base_url: AnyHttpUrl = "https://ilinkai.weixin.qq.com"

class WeixinMessage(BaseModel):
    message_id: str
    peer_id: str
    message_type: Literal["text", "unsupported", "group"]
    text: str | None = None

class WeixinUpdate(BaseModel):
    cursor: str
    context_token: str
    message: WeixinMessage
```

- [ ] **Step 4: Run focused tests and lint**

Run: `pytest tests/unit/channels/weixin/test_models.py tests/unit/test_config.py -q && ruff check src/insightflow/channels src/insightflow/config.py tests/unit/channels`
Expected: PASS and no lint findings.

- [ ] **Step 5: Commit and teach**

Commit: `feat: define personal WeChat protocol models`

Teaching note: explain why untrusted provider JSON is validated at the boundary, then read `models.py` from credentials to normalized update and `config.py` from environment to typed settings.

### Task 2: Atomic credential storage and QR login client

**Files:**
- Create: `src/insightflow/channels/weixin/credentials.py`
- Create: `src/insightflow/channels/weixin/client.py`
- Create: `src/insightflow/channels/weixin/login.py`
- Test: `tests/unit/channels/weixin/test_credentials.py`
- Test: `tests/unit/channels/weixin/test_client.py`

**Interfaces:**
- Produces: `CredentialStore.load/save`, `WeixinClient.request_login/wait_for_login/get_updates/send_text`.
- Consumes: Task 1 DTOs and one injected `httpx.AsyncClient`.

- [ ] **Step 1: Write failing persistence and HTTP contract tests**

```python
def test_store_round_trip_without_plaintext_repr(tmp_path):
    store = CredentialStore(tmp_path / "account.json")
    store.save(CREDS)
    assert store.load() == CREDS
    assert ".tmp" not in {p.suffix for p in tmp_path.iterdir()}

@pytest.mark.asyncio
async def test_send_echoes_context_token(respx_mock):
    route = respx_mock.post(f"{BASE}/sendmessage").mock(return_value=Response(200, json={}))
    await client.send_text(peer_id="owner", text="hello", context_token="ctx-1")
    assert route.calls[0].request.content.count(b"ctx-1") == 1
```

- [ ] **Step 2: Verify red state**

Run: `pytest tests/unit/channels/weixin/test_credentials.py tests/unit/channels/weixin/test_client.py -q`
Expected: missing store/client failures.

- [ ] **Step 3: Implement atomic replace, redacted errors, bounded HTTP methods, and login CLI**

```python
def save(self, credentials: WeixinCredentials) -> None:
    self.path.parent.mkdir(parents=True, exist_ok=True)
    temporary = self.path.with_suffix(".tmp")
    temporary.write_text(credentials.model_dump_json(), encoding="utf-8")
    temporary.replace(self.path)
```

Client methods set explicit timeouts, classify authentication, rate-limit, server, and transport errors, and never include authorization values in exceptions.

- [ ] **Step 4: Run focused tests and lint**

Run: `pytest tests/unit/channels/weixin/test_credentials.py tests/unit/channels/weixin/test_client.py -q && ruff check src/insightflow/channels/weixin`
Expected: PASS.

- [ ] **Step 5: Commit and teach**

Commit: `feat: add iLink login and credential storage`

Teaching note: trace one HTTP request through DTO serialization, timeout/error classification, and response validation; explain why atomic replace prevents a half-written token after power loss.

### Task 3: Durable owner, cursor, token, and inbound deduplication

**Files:**
- Modify: `src/insightflow/db/tables.py`
- Create: `src/insightflow/channels/weixin/state.py`
- Create: `alembic/versions/0005_add_weixin_channel_state.py`
- Test: `tests/integration/channels/weixin/test_state.py`
- Modify: `tests/integration/db/test_schema.py`

**Interfaces:**
- Produces: `WeixinStateRepository.get_account`, `pair_owner`, `accept_update`, `save_cursor`, `latest_context_token`.
- Consumes: normalized Task 1 updates and `AsyncSession`.

- [ ] **Step 1: Write failing repository tests**

```python
accepted = await repository.accept_update(account_id="bot", update=UPDATE)
duplicate = await repository.accept_update(account_id="bot", update=UPDATE)
assert accepted is True
assert duplicate is False

await repository.pair_owner("bot", "peer-a")
with pytest.raises(OwnerAlreadyPaired):
    await repository.pair_owner("bot", "peer-b")
```

- [ ] **Step 2: Verify red state**

Run: `pytest tests/integration/channels/weixin/test_state.py -q`
Expected: missing tables/repository.

- [ ] **Step 3: Add the smallest schema**

Create `weixin_accounts` with unique `account_id`, optional `owner_id`, cursor, context token, and channel status; create `weixin_messages` with unique `(account_id, message_id)`, direction, peer, status, and trace ID. Do not store the access token in PostgreSQL.

- [ ] **Step 4: Implement transaction-safe repository and migration round trip**

Use PostgreSQL `INSERT ... ON CONFLICT DO NOTHING` for message acceptance and a row lock for one-time owner pairing.

- [ ] **Step 5: Run migration/integration tests**

Run: `pytest tests/integration/channels/weixin/test_state.py tests/integration/db/test_schema.py -q`
Expected: PASS with both new tables present.

- [ ] **Step 6: Commit and teach**

Commit: `feat: persist WeChat owner and sync state`

Teaching note: read the unique constraints first, then the repository transaction; demonstrate why database uniqueness is the final defense against repeated tool execution.

### Task 4: Single-owner poller with retries and ordered dispatch

**Files:**
- Create: `src/insightflow/channels/weixin/poller.py`
- Create: `src/insightflow/channels/weixin/pair.py`
- Test: `tests/unit/channels/weixin/test_poller.py`
- Test: `tests/integration/channels/weixin/test_pairing.py`

**Interfaces:**
- Consumes: `WeixinClient`, `WeixinStateRepository`, existing `RedisLock`, and `ConversationHandler(user_id, text, trace_id) -> str`.
- Produces: `WeixinPoller.run/stop`, local `pair` command.

- [ ] **Step 1: Write failing behavior tests**

```python
await poller.process(NON_OWNER_UPDATE)
handler.assert_not_awaited()

await poller.process(OWNER_UPDATE)
await poller.process(OWNER_UPDATE)
handler.assert_awaited_once()

assert chunk_text("x" * 8001, 4000) == ["x" * 4000, "x" * 4000, "x"]
```

- [ ] **Step 2: Verify red state**

Run: `pytest tests/unit/channels/weixin/test_poller.py tests/integration/channels/weixin/test_pairing.py -q`
Expected: missing poller/pairing failures.

- [ ] **Step 3: Implement lease, policy, dedupe, ordering, chunks, and bounded backoff**

```python
async def process(self, update: WeixinUpdate) -> None:
    if update.message.message_type != "text":
        return
    account = await self._state.get_account(self._account_id)
    if account.owner_id != update.message.peer_id:
        await self._pairing.observe(update.message.peer_id)
        return
    if not await self._state.accept_update(self._account_id, update):
        return
    async with self._owner_lock:
        reply = await self._handler(account.user_id, update.message.text or "", trace_id())
        for part in chunk_text(reply, 4000):
            await self._client.send_text(account.owner_id, part, update.context_token)
```

- [ ] **Step 4: Test transient failure, expired session, lease contention, and shutdown**

Run: `pytest tests/unit/channels/weixin/test_poller.py tests/integration/channels/weixin/test_pairing.py -q`
Expected: PASS; fake sleep verifies bounded backoff without slowing tests.

- [ ] **Step 5: Commit and teach**

Commit: `feat: add owner-only iLink polling`

Teaching note: follow one update through policy, dedupe, lock, Agent handler, and send; contrast cursor recovery, message idempotency, and Redis single-poller lease.

### Task 5: Production conversation composition using the existing pi-style runtime

**Files:**
- Create: `src/insightflow/composition.py`
- Modify: `src/insightflow/demo.py`
- Modify: `src/insightflow/runtime/openai_model.py`
- Test: `tests/integration/test_composition.py`
- Test: `tests/e2e/test_weixin_learning_loop.py`

**Interfaces:**
- Produces: `build_conversation_handler(settings, session_factory, redis, event_sink)`.
- Consumes: existing `AgentRuntime`, `ContextManager`, repositories, tool registry, memory curator, skill catalog/lifecycle, and OpenAI-compatible model port.

- [ ] **Step 1: Write a failing end-to-end composition test**

```python
first = await handler("owner", "以后报告先结论后证据", "trace-1")
second = await handler("owner", "研究 Acme 的 Agent 岗位", "trace-2")
assert "结论" in second
assert persisted_memory.user_id == "owner"
```

- [ ] **Step 2: Verify red state**

Run: `pytest tests/integration/test_composition.py tests/e2e/test_weixin_learning_loop.py -q`
Expected: no production composition handler.

- [ ] **Step 3: Extract only shared composition from demo code**

Build main `OpenAICompatibleModel`, optional summary model fallback, existing tools, context manager, event sink, memory/skill retrieval, episode capture, and candidate generation. Keep domain behavior in existing services; the handler only coordinates them and renders `AgentResult` to text.

- [ ] **Step 4: Run runtime, memory, skill, and E2E regressions**

Run: `pytest tests/unit/runtime tests/integration/memory tests/integration/skills tests/e2e -q`
Expected: PASS; existing behavior remains unchanged.

- [ ] **Step 5: Perform redundancy audit**

Run PowerShell reference search for every extraction candidate across `src`, `tests`, `README.md`, and application imports. Delete only an implementation that is byte/behavior duplicated and unreferenced; otherwise retain it. Run the focused suite after each deletion.

- [ ] **Step 6: Commit and teach**

Commit: `refactor: compose production research conversations`

Teaching note: code-read from composition root into `AgentRuntime.run`, tool validation, context compaction, memory curation, and skill proposal; explain dependency injection without an Agent framework.

### Task 6: iLink delivery and daily digest scheduling

**Files:**
- Create: `src/insightflow/channels/weixin/delivery.py`
- Modify: `src/insightflow/scheduling/jobs.py`
- Modify: `src/insightflow/app.py`
- Test: `tests/unit/channels/weixin/test_delivery.py`
- Test: `tests/integration/channels/weixin/test_digest.py`

**Interfaces:**
- Produces: `WeixinDeliveryClient.send(payload)` implementing existing `DeliveryClient`.
- Consumes: latest context token, existing `DeliveryService`, digest pipeline, scheduler and `JobRunner`.

- [ ] **Step 1: Write failing proactive-delivery tests**

```python
outcome = await service.deliver(DIGEST_COMMAND)
assert outcome.status == "sent"
assert sent.context_token == "latest-owner-token"

assert app.state.scheduler.get_job("deliver-digests").trigger.timezone.key == "Asia/Shanghai"
```

- [ ] **Step 2: Verify red state**

Run: `pytest tests/unit/channels/weixin/test_delivery.py tests/integration/channels/weixin/test_digest.py -q`
Expected: missing adapter/configurable timezone.

- [ ] **Step 3: Adapt existing delivery and scheduler**

Look up the owner's latest context token, raise a typed deferred-delivery result when absent, chunk through `WeixinClient`, and keep the existing delivery business key. Configure `AsyncIOScheduler(timezone=settings.weixin_timezone)` and cron hour from settings.

- [ ] **Step 4: Verify idempotency and restart behavior**

Run: `pytest tests/unit/scheduling tests/integration/channels/weixin/test_digest.py tests/integration/delivery -q`
Expected: one send per business key; absent token defers without fake success.

- [ ] **Step 5: Commit and teach**

Commit: `feat: deliver scheduled research to WeChat`

Teaching note: trace scheduler → Redis job lease → research → `DeliveryService` business key → iLink context token; explain why job locking and delivery idempotency solve different duplicate paths.

### Task 7: Lifespan, health, Docker, and local operating commands

**Files:**
- Modify: `src/insightflow/app.py`
- Modify: `docker-compose.yml`
- Modify: `.env.example`
- Modify: `README.md`
- Test: `tests/integration/test_health.py`
- Test: `tests/integration/channels/weixin/test_lifespan.py`

**Interfaces:**
- Consumes: poller, credentials, composition handler, state repository.
- Produces: optional channel lifecycle and channel health detail.

- [ ] **Step 1: Write failing lifecycle/health tests**

```python
with TestClient(create_app(DISABLED_SETTINGS)) as client:
    assert client.get("/health").json()["weixin"] == "disabled"

with TestClient(create_app(ENABLED_SETTINGS, weixin_poller=fake)):
    fake.started.wait()
assert fake.stopped
```

- [ ] **Step 2: Verify red state**

Run: `pytest tests/integration/test_health.py tests/integration/channels/weixin/test_lifespan.py -q`
Expected: missing health/lifecycle integration.

- [ ] **Step 3: Wire optional startup/shutdown and persistent volume**

Start polling only when enabled and credentials are valid; cancel and await it before closing Redis. Mount `insightflow-weixin:/data/weixin`. Document login, pair, start, verify, relogin, and disable commands without committing secrets.

- [ ] **Step 4: Run container smoke tests**

Run: `docker compose config && docker compose up -d --build && docker compose exec api alembic upgrade head && docker compose exec api pytest tests/integration/test_health.py -q`
Expected: valid Compose, healthy API, migration and health test pass.

- [ ] **Step 5: Commit and teach**

Commit: `feat: run personal WeChat channel locally`

Teaching note: read FastAPI lifespan startup in allocation order and shutdown in reverse order; explain Docker volume persistence and why long polling needs no public port.

### Task 8: Replay safety, full evaluation, cleanup, and project handoff

**Files:**
- Modify: `src/insightflow/evaluation/replay.py` only if tests reveal outbound execution is possible.
- Create: `evals/weixin_channel.json`
- Modify: `tests/integration/evaluation/test_replay.py`
- Modify: `docs/architecture.md`
- Modify: `docs/demo-script.md`

**Interfaces:**
- Consumes: saved runtime events and fake channel client.
- Produces: reproducible channel evaluation and final operator/developer walkthrough.

- [ ] **Step 1: Add failing Replay and acceptance tests**

```python
result = await replay.run(WEIXIN_TRACE, outbound=ForbiddenOutbound())
assert result.completed
assert result.outbound_calls == 0
```

Dataset cases cover owner rejection, duplicate update, cursor recovery, compaction retention, preference recall, skill candidate gating, context-token send, and daily idempotency.

- [ ] **Step 2: Verify and minimally close genuine gaps**

Run: `pytest tests/integration/evaluation/test_replay.py tests/e2e/test_weixin_learning_loop.py -q`
Expected before fix: only tests exposing an actual Replay/channel gap fail. Inject a no-op outbound port rather than adding channel conditionals throughout Replay.

- [ ] **Step 3: Run redundancy and secret audits**

Search tracked source for duplicate adapters, unused new public symbols, token-like values, QR tickets, and full owner IDs. Remove only proven unused additions; do not delete the working WeCom channel.

- [ ] **Step 4: Run complete verification**

Run: `ruff check .`

Run: `pytest -q`

Run: `docker compose exec api pytest -q`

Expected: lint clean and all host/container tests pass.

- [ ] **Step 5: Update architecture and demo documentation**

Document the boundary adapter, owner security path, memory/context path, skill promotion, trace/Replay path, and a five-minute WeChat demo. Include exact commands and expected output states.

- [ ] **Step 6: Commit, push, and teach**

Commit: `test: verify personal WeChat agent workflow`

Push the current feature branch after confirming the remote and clean status.

Final teaching note: provide an architecture tour, core-code reading order, request sequence, database state changes, failure recovery, evaluation interpretation, interview talking points, and a short exercise for changing digest time or adding one safe command.
