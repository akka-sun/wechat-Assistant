# Langfuse Full Agent Content Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Export opt-in complete Agent context and tool data to Langfuse with mandatory recursive credential redaction.

**Architecture:** Add one safe configuration switch, make `AgentRuntime` emit content-bearing events only when requested, and let `LangfuseEventSink` choose between metadata-only and redacted full payloads. Reuse the existing composite sink and failure isolation.

**Tech Stack:** Python 3.13, Pydantic Settings, pytest, Langfuse Python SDK v4.

---

### Task 1: Configuration and sink contract

**Files:**
- Modify: `src/insightflow/config.py`
- Modify: `src/insightflow/observability/langfuse_sink.py`
- Modify: `src/insightflow/observability/factory.py`
- Test: `tests/unit/test_config.py`
- Test: `tests/unit/observability/test_langfuse_sink.py`

- [ ] Add failing tests for the disabled-by-default setting and redacted full-payload export.
- [ ] Run those tests and confirm they fail because the option is absent.
- [ ] Add `langfuse_include_content` and pass it through the sink factory.
- [ ] Recursively redact credential-shaped fields before full-payload export.
- [ ] Run the focused tests and confirm they pass.

### Task 2: Runtime content events

**Files:**
- Modify: `src/insightflow/runtime/loop.py`
- Modify: `src/insightflow/composition.py`
- Test: `tests/unit/runtime/test_loop.py`

- [ ] Add failing tests for opt-in model context, model output, tool arguments, and raw result events.
- [ ] Add a failing test proving default runtime event names remain unchanged.
- [ ] Run the tests and confirm the missing opt-in behavior causes failure.
- [ ] Add an `emit_content` runtime option and minimally enrich existing model/tool events.
- [ ] Wire the option from settings in composition and run focused tests.

### Task 3: Documentation and verification

**Files:**
- Modify: `.env.example`
- Modify: local ignored `.env`

- [ ] Document `LANGFUSE_INCLUDE_CONTENT=false` and set the local opt-in to `true` without adding credentials.
- [ ] Run all unit/integration tests and Ruff.
- [ ] Rebuild/restart the API container and verify health.
- [ ] Review the diff for accidental secret disclosure, commit, and push.

