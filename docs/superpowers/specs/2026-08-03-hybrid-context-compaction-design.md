# InsightFlow Hybrid Context Compaction Design

Date: 2026-08-03
Status: Proposed for implementation

## 1. Objective

Upgrade the existing deterministic `ContextManager` into a recoverable, evidence-safe,
multi-tier compaction pipeline inspired by Claude Code's context management while preserving
InsightFlow's provider-neutral runtime and one-week MVP constraints.

The system must reduce context pressure progressively, use an independently configurable
summary model only when cheaper deterministic measures are insufficient, never expose secrets
to the summary model, and never lose the evidence references required to verify research claims.

## 2. Existing System and Incremental Change

The current implementation already provides:

- `ContextManager.build(request, memories, skill_index)` for initial context construction.
- `ContextManager.compact(messages, budget)` for deterministic evidence extraction.
- `AgentRuntime` for model turns, tool execution, lifecycle events, and step limits.
- `Usage.input_tokens` from model responses.
- `RuntimeEvent` and `EventSink` for local observability.
- PostgreSQL tables for raw items, evidence, memories, skills, and runtime events.

The optimization will preserve these responsibilities but change compaction from one synchronous
operation into an asynchronous pipeline. `AgentRuntime` remains the owner of turn boundaries and
continues to invoke context management before each model request.

## 3. Chosen Architecture

Compaction proceeds from the least destructive and least expensive operation to the most
expensive operation:

1. Persist oversized tool results and replace them with recoverable previews.
2. Apply a dynamic size budget to older tool results as token utilization grows.
3. Snip duplicate or obsolete results while retaining tool metadata and evidence references.
4. At high pressure, create a structured semantic summary with a dedicated summary model.
5. Validate the summary against deterministic evidence and artifact indexes.
6. Reinject persistent policy, relevant memory, active skills, and recent complete turns.
7. Fall back to deterministic evidence-only compaction if semantic summarization fails.

Prompt-cache-TTL-based microcompaction is excluded until prompt caching and cache observability
exist in InsightFlow.

## 4. Context Pressure Model

Context pressure is based primarily on the previous model response's `Usage.input_tokens`:

```text
effective_window = model_context_window - output_reserve_tokens
utilization = last_input_tokens / effective_window
```

Default policy:

| Utilization | Behavior |
|---|---|
| Below 50% | Preserve context unchanged except for oversized-result persistence |
| 50% to 70% | Budget older tool result bodies to 30,000 characters each |
| 70% to 85% | Budget to 15,000 characters and run evidence-aware snipping |
| Above 85% | Run full hybrid semantic compaction |

Before the first model response provides token usage, the manager uses a conservative character
estimate. Exact provider tokenizers are out of scope for this iteration.

The policy is represented by a typed `ContextBudgetPolicy` rather than embedded constants so tests
and deployments can configure window size, reserve, thresholds, recent-turn count, and maximum
semantic compactions.

## 5. Recoverable Large-Result Storage

Large tool output must be persisted before any irreversible truncation. A new PostgreSQL table,
`context_artifacts`, stores temporary outputs that are not already represented by `raw_items`,
`evidence`, or another durable domain row.

Fields:

- `id`: UUID primary key.
- `trace_id`: owning Agent run.
- `tool_name`: originating tool.
- `content`: full sanitized text.
- `content_hash`: SHA-256 deduplication key.
- `size_bytes`: original UTF-8 size.
- `expires_at`: retention boundary.
- standard timestamps.

If a tool result already points to durable domain records, the context stores those IDs instead of
duplicating their full content in `context_artifacts`.

An oversized tool result becomes a provider-neutral JSON envelope:

```json
{
  "status": "persisted",
  "artifact_id": "artifact UUID",
  "size_bytes": 86420,
  "preview": "sanitized preview",
  "evidence_ids": ["ev-1"],
  "retrievable": true
}
```

The artifact threshold and preview size are configurable. The default threshold is 30 KiB. The
full value is sanitized before persistence, and the envelope is sanitized again before entering
messages.

## 6. Atomic Context Turns

The existing `messages[-4:]` approach can split an assistant tool call from its corresponding tool
results. The optimized manager first parses provider-neutral messages into `ContextTurn` objects.

A turn contains:

- one assistant message;
- all tool results referenced by that assistant message's tool call IDs;
- or one non-tool conversational message when no calls are involved.

Tool calls and their results are an atomic unit: they are retained together, summarized together,
or replaced together. The newest two complete turns are preserved by default. System policy and
the current user objective remain separate protected entries.

Malformed or orphaned tool results are not sent to a provider. They generate a sanitized
`context_invalid_turn` event and are represented in the compaction summary as failed runtime
metadata without their raw content.

## 7. Evidence-Aware Snipping

Snipping removes payload content but preserves the fact that a tool was called and the durable
references produced by the call.

Eligible results include:

- repeated reads of the same artifact;
- duplicate evidence IDs;
- obsolete versions of the same normalized search query;
- old `list_skills` and memory-search results superseded by a newer call;
- older results beyond the recent-result retention count.

Snipped output uses a structured placeholder:

```json
{
  "status": "snipped",
  "tool": "search_web",
  "artifact_id": "artifact UUID or null",
  "evidence_ids": ["ev-1", "ev-2"],
  "message": "Older result removed; reload by reference if needed."
}
```

The manager never snips the configured number of recent complete turns. Evidence IDs, URLs,
publication timestamps, tool name, tool-call ID, and success/failure status are protected.

## 8. Independent Semantic Summary Model

Semantic compaction uses a dedicated interface:

```python
class SummaryModelPort(Protocol):
    async def summarize(
        self,
        request: SummaryRequest,
        timeout_seconds: float,
    ) -> ContextSummary: ...
```

It is independently configurable from the primary `ModelPort`. Deployments may point both ports
to the same provider, but may select a smaller and cheaper model for summarization. Summary calls
do not consume an Agent model turn.

`SummaryRequest` contains only sanitized older turns and deterministic reference indexes. It does
not contain authorization values, API keys, webhooks, cookies, raw headers, or complete persisted
artifacts.

`ContextSummary` is structured rather than free-form:

- `objective`
- `completed_steps`
- `key_decisions`
- `failed_attempts`
- `unresolved_questions`
- `active_constraints`
- `artifact_ids`
- `evidence_ids`

The summary model describes progress and decisions. Code remains responsible for factual evidence
identity.

## 9. Validation, Caching, and Fallback

After summarization, the manager validates that:

- every summary evidence ID existed in the sanitized source transcript;
- every artifact ID existed in the artifact index;
- the objective is non-empty;
- the serialized summary fits its configured budget;
- forbidden sensitive keys and known secret values are absent;
- the summary does not claim new tool executions.

Invalid summaries are discarded.

The sanitized transcript receives a stable SHA-256 fingerprint. Successful summaries are cached by
fingerprint so repeated compaction of identical history does not call the summary model again. The
initial implementation may use an in-process cache behind a `SummaryCache` protocol; PostgreSQL
storage can replace it without changing `ContextManager`.

On timeout, provider failure, invalid structured output, or failed reference validation, the
manager returns the deterministic evidence-only compacted context. Compaction failure never blocks
an otherwise valid Agent run unless the deterministic result still exceeds the hard context limit.

## 10. Persistent Context Reinjection

The final compacted context is assembled in this order:

1. protected system policy;
2. current user objective;
3. validated semantic progress summary, when available;
4. deterministic evidence and artifact index;
5. relevant memories reloaded from the memory source;
6. active skill index and required active skill bodies;
7. the newest complete context turns.

Memory and skills are not trusted to survive semantic summarization. They are loaded again from
their durable sources. All reinjected data remains marked as untrusted runtime data rather than
system instructions.

This iteration keeps the existing `build()` inputs and introduces optional loader protocols so
Task 7 and later memory/skill repositories can supply fresh data without coupling context
management to database implementations.

## 11. AgentRuntime Integration

`ContextManager.compact()` becomes asynchronous and returns `CompactionResult`:

```python
class CompactionResult(BaseModel):
    messages: list[Message]
    before_estimated_tokens: int
    after_estimated_tokens: int
    strategy: Literal["none", "budget", "snip", "semantic", "fallback"]
    removed_tool_results: int
    preserved_evidence_count: int
    summary_usage: Usage
    cache_hit: bool
```

`AgentRuntime` awaits compaction only before a model call, after a complete previous tool turn has
been appended. It passes the latest `input_tokens`, trace ID, and compaction count. It never invokes
semantic compaction in the middle of processing a multi-tool assistant response.

The runtime allows at most two semantic compactions per run by default. If the hard limit remains
exceeded, it raises a sanitized `ContextBudgetExceeded` rather than entering a compaction loop.

## 12. Observability

The pipeline emits:

- `context_pressure_detected`
- `context_artifact_persisted`
- `context_snipped`
- `context_compaction_started`
- `context_compaction_completed`
- `context_compaction_fallback`
- `context_invalid_turn`
- `context_budget_exceeded`

Events contain counts, token estimates, strategy, cache hit, duration, summary token usage, and
reference counts. They never contain raw prompts, full tool bodies, artifact content, credentials,
or provider error text.

These events support later evaluation of compression ratio, summary cost, reference retention,
post-compaction task success, repeated-tool-call rate, and compaction thrashing.

## 13. Error Handling

- Artifact persistence failure: keep a bounded sanitized head-and-tail preview and emit fallback.
- Summary timeout or provider error: deterministic fallback.
- Invalid summary references: discard summary and emit fallback reason code.
- Orphaned tool result: exclude the malformed pair from provider messages and emit invalid-turn.
- More than two semantic compactions: do not summarize again.
- Deterministic fallback still above hard limit: raise `ContextBudgetExceeded`.

Errors exposed outside the runtime use stable sanitized codes and messages.

## 14. Testing Strategy

Unit tests cover:

- threshold selection from input-token utilization;
- atomic preservation of tool call/result pairs;
- head-and-tail result preview behavior;
- evidence-aware duplicate snipping;
- recursive secret and raw-header removal before summary-model invocation;
- structured summary validation;
- unknown evidence and artifact rejection;
- summary-cache hits;
- summary timeout and malformed-output fallback;
- two-compaction circuit breaker;
- persistent policy, objective, memory, skills, and recent-turn reinjection.

Integration tests use real PostgreSQL to verify artifact persistence, deduplication, expiration
metadata, and retrieval. Runtime tests verify event order and that semantic compaction does not
consume the six primary model turns.

Evaluation fixtures include long research traces with known evidence IDs. They measure 100%
reference retention and assert no planted secret reaches summary requests, runtime events, or
stored previews.

## 15. Scope Boundaries

Included:

- PostgreSQL-backed recoverable artifacts;
- utilization-based progressive compaction;
- atomic turns;
- evidence-aware snipping;
- independent summary model;
- structured summary and validation;
- deterministic fallback, cache, circuit breaker, and observability.

Excluded:

- prompt-cache-TTL microcompaction;
- exact provider tokenizers;
- object storage and cross-region artifact replication;
- subagent context isolation;
- summarization of raw secret-bearing headers;
- replacing the existing primary Agent model protocol.

## 16. Acceptance Criteria

- No tool call is separated from its corresponding results in provider-bound messages.
- Evidence IDs, URLs, and publication timestamps survive every compaction strategy.
- Summary-model requests contain no configured sensitive values or raw headers.
- Oversized tool results remain recoverable by artifact or existing domain-record ID.
- Semantic summary failure returns deterministic compacted context.
- Identical sanitized transcripts reuse a cached summary.
- Semantic compaction is limited to two attempts per Agent run.
- Compaction does not increment the primary Agent model-turn count.
- The runtime emits sanitized compaction metrics.
- Full tests and Ruff checks pass.
