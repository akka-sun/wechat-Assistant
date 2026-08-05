# Langfuse Full Agent Content Design

## Goal

Allow an explicit opt-in to export the complete model-visible Agent interaction to Langfuse while always removing authentication credentials recursively.

## Design

- Add `LANGFUSE_INCLUDE_CONTENT`, defaulting to `false`.
- When it is `false`, preserve the current metadata-only Langfuse export.
- When it is `true`, the runtime emits model context, model output, tool arguments, and raw tool results. The initial model context includes the full user question and the long-term memory text actually supplied to the model.
- Every Langfuse payload passes through recursive key-based credential redaction. Authentication headers, API keys, tokens, cookies, passwords, secrets, and webhook URLs are replaced with `[REDACTED]` regardless of the opt-in.
- PostgreSQL remains the primary event sink. Content events are emitted through the existing composite sink so local replay and remote tracing describe the same run.

## Boundaries

- “Complete context” means the exact messages visible to the model after context compaction, not hidden database rows that were not selected for the run.
- Raw tool output is not truncated. Langfuse export remains best-effort so an oversized or unavailable remote trace cannot fail the Agent run.
- Credential filtering is based on dictionary field names; ordinary natural-language mentions are retained.

## Verification

- Configuration tests prove opt-in is disabled by default.
- Runtime tests prove content events are absent by default and contain context/tool/model data when enabled.
- Langfuse sink tests prove full payloads are exported when enabled and nested credentials are redacted.

