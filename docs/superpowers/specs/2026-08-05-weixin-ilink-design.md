# Personal WeChat iLink Integration Design

## Goal

Add a local, text-only personal WeChat channel to InsightFlow through Tencent iLink Bot API. The bot accepts exactly one paired owner, supports reactive research conversations and a daily 09:00 Asia/Shanghai digest, and reuses the existing agent, memory, skill, evaluation, scheduling, delivery, and observability code.

## Constraints

- Use the native iLink HTTP API; do not embed Hermes Agent or an agent framework.
- Run in the existing Docker Compose stack without a public inbound endpoint.
- Keep source changes minimal: extend existing ports and services instead of duplicating them.
- Add code only for channel-specific protocol, persistence, pairing, and composition.
- Remove existing code only after reference search and tests prove it unreachable or duplicated. The existing WeCom channel remains supported.
- Support text and direct messages only in v1. Reject groups and explain unsupported media.
- Use an OpenAI-compatible main model. An independent summary model is optional and otherwise falls back to the main model.

## Architecture

The new `channels/weixin` package is an anti-corruption layer around iLink. It converts provider payloads into a small internal message type and passes owner messages to an injected conversation handler. It never owns reasoning, memory, skills, or research policy.

```mermaid
flowchart LR
    WX["Personal WeChat"] <-->|"iLink long poll/send"| CH["Weixin channel"]
    CH --> AU["Pairing + owner policy"]
    AU --> CO["Conversation service"]
    CO --> AR["Existing AgentRuntime"]
    AR --> MS["Existing memory + skills"]
    AR --> EV["Existing events + evaluation"]
    SC["Existing scheduler"] --> DG["Existing digest pipeline"]
    DG --> CH
```

`httpx`, already installed, is used for iLink calls. Polling starts and stops in FastAPI lifespan only when `WEIXIN_ENABLED=true`. Redis supplies a single-poller lease and short-lived message deduplication. PostgreSQL stores durable account/session state and the unique owner identity.

## Configuration

Add validated settings for:

- `WEIXIN_ENABLED=false`
- `WEIXIN_BASE_URL=https://ilinkai.weixin.qq.com`
- `WEIXIN_ACCOUNT_ID`
- `WEIXIN_TOKEN` as `SecretStr`
- `WEIXIN_OWNER_ID`
- `WEIXIN_DATA_DIR=/data/weixin`
- `WEIXIN_DIGEST_HOUR=9`
- `WEIXIN_TIMEZONE=Asia/Shanghai`
- `WEIXIN_POLL_TIMEOUT_SECONDS=35`

The login command writes provider credentials to the mounted data directory using a temporary file plus atomic replace. Environment credentials override the file for CI and advanced deployments. Tokens, QR tickets, and full user identifiers are redacted from logs and events.

## Login and Pairing

`python -m insightflow.channels.weixin.login` requests and renders a QR login, waits for scan confirmation, then stores the account ID, token, base URL, sync cursor, and expiry metadata. Expired sessions stop polling and expose `relogin_required` through health diagnostics.

When no owner is configured, an inbound DM creates a short-lived pairing request and shows its code in local logs/CLI. `python -m insightflow.channels.weixin.pair CODE` commits that peer as the only owner. Pairing/reset is local-only; chat messages cannot alter the owner or credentials. Messages from non-owners are discarded before model or tool execution.

## Message Processing

The poller uses iLink `getupdates` long polling and persists the returned sync cursor after a batch has been accepted. Each inbound update carries `message_id`, peer identity, text, and `context_token`.

Processing order is:

1. Validate the provider payload with Pydantic.
2. Ignore group and unsupported message types.
3. Enforce owner policy.
4. Deduplicate `message_id` in Redis and PostgreSQL before side effects.
5. Serialize messages for the owner through a single async lock.
6. Persist the latest `context_token` and inbound event.
7. Invoke the injected conversation service with the existing stable user ID.
8. Send the response with the same context token and split text at 4000 characters.
9. Persist outbound status without rerunning the Agent if sending must be retried.

Temporary network and 5xx failures use bounded exponential backoff. Authentication/session-expiry responses pause polling. A Redis lease prevents two containers from polling the same token. The durable cursor and message uniqueness protect restart recovery.

## Memory, Adaptation, and Skills

The WeChat owner maps to the existing `user_id`, so the current four effective layers remain the source of truth: recent messages/context, episodes, long-term memories, and versioned skills. Context assembly continues to preserve system rules, current work, paired tool calls, relevant memories, and active skills; older content is represented by the existing validated structured summary.

Stable preferences become evidence-backed memory candidates and follow the existing curate/approve path. Conflicts are scoped or sent for confirmation instead of silently overwriting prior preferences. The channel adds no second memory store.

Successful repeated research episodes continue through the existing reflector, Replay evaluator, lifecycle gate, and human activation flow. Self-evolution may change memories and versioned skill documents; it may not rewrite Python, permissions, or credentials.

## Daily Digest

The existing APScheduler and `JobRunner` remain responsible for idempotent scheduling. The scheduler timezone becomes configurable and the digest cron uses `WEIXIN_DIGEST_HOUR` (default 09:00 in Asia/Shanghai). The digest uses existing subscriptions, collectors, research pipeline, evidence validation, preference memory, and `DeliveryService`; only the delivery client changes to iLink.

The latest valid owner `context_token` is required for proactive delivery. If absent, the digest is deferred until the owner next messages. The existing business key prevents duplicate daily delivery after restarts.

## Observability and Evaluation

One `trace_id` connects inbound validation, memory/skill retrieval, model and tool steps, output repair, and outbound delivery. Events contain provider status categories and latency, never secrets. Health reports channel state as disabled, polling, degraded, or relogin-required.

Tests use `respx` to fake iLink and existing fake models. Coverage includes QR credential persistence, owner pairing, non-owner rejection before inference, payload validation, dedupe, cursor restart, token echo, chunking, retries, single-poller locking, expired login, digest timezone/idempotency, memory survival across restart, context compaction, skill candidate creation, and Replay without outbound side effects.

## Minimal-change Decisions

- Reuse `httpx`; add no messaging SDK.
- Reuse `AgentRuntime`, `LearningLoopSystem`, `JobRunner`, `DeliveryService`, Redis locks, runtime events, memory repositories, and skill lifecycle.
- Extend `DeliveryClient.send` only if channel metadata cannot fit the current payload; do not create a parallel delivery framework.
- Add one Alembic migration for durable iLink state and inbound uniqueness rather than scattered local JSON, except the secret credential file.
- Keep WeCom modules because they are referenced by application composition and tests.
- Do not add media encryption, group routing, multi-account support, a web admin UI, or remote pairing in v1.

## Acceptance Criteria

1. QR login persists credentials and Docker restart resumes polling.
2. Exactly one locally confirmed owner can reach model/tool execution.
3. A duplicated update never reruns the Agent or tools.
4. Text replies carry the correct context token and chunk safely at 4000 characters.
5. A learned preference survives restart and affects later replies.
6. Long conversations compact without losing goals, decisions, pending work, or tool-call pairing.
7. Repeated successful research can produce an auditable skill candidate through existing gates.
8. A digest is delivered once at 09:00 Asia/Shanghai when a valid context token exists.
9. Disconnects recover with backoff; expired credentials clearly request relogin.
10. Tests and Replay never send a real WeChat message.
