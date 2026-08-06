# Real Scheduled Digest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the scheduled digest demo fallback with subscription-driven live Agent research and send one verified digest.

**Architecture:** Add a focused production digest service and compose it in the FastAPI lifespan using existing model, collector, conversation, and Weixin adapters. Keep scheduler locking/retries and explicit demo behavior unchanged.

**Tech Stack:** Python 3.11+, FastAPI, SQLAlchemy async, APScheduler, pytest, Ruff

## Global Constraints

- Never use `LearningLoopSystem` for the default scheduled digest path.
- Use the configured live Agent model and collectors.
- Preserve scheduler locking, retry, and explicit demo endpoints.
- A missing subscription or delivery route must produce an explicit failure.

---

### Task 1: Production digest service

**Files:**
- Create: `src/insightflow/digests/service.py`
- Create: `src/insightflow/digests/__init__.py`
- Test: `tests/unit/digests/test_service.py`

**Interfaces:**
- Consumes: async SQLAlchemy session factory, conversation handler, delivery callable.
- Produces: `ScheduledDigestService.send(user_id: str) -> None`.

- [ ] Write tests asserting the objective includes subscription topics/exclusions and the rendered Agent result is delivered.
- [ ] Run `python -m pytest tests/unit/digests/test_service.py -q` and confirm failure because the service does not exist.
- [ ] Implement the minimal service using `SubscriptionRow` and injected callables.
- [ ] Re-run the focused test and confirm it passes.

### Task 2: Production application composition

**Files:**
- Modify: `src/insightflow/app.py`
- Test: `tests/unit/test_app.py`

**Interfaces:**
- Consumes: `ScheduledDigestService.send(user_id)`.
- Produces: the default `run_digest(user_id)` production path.

- [ ] Write a regression test that triggers the default digest path and proves deterministic demo research is not constructed.
- [ ] Run the focused test and confirm it fails against the current fallback.
- [ ] Compose the live conversation handler and Weixin delivery callable once during lifespan, then call the service from `run_digest`.
- [ ] Re-run focused app and digest tests and confirm they pass.

### Task 3: Verification and one-time delivery

**Files:**
- Modify only if verification exposes a defect in Tasks 1-2.

**Interfaces:**
- Consumes: running Compose services and configured Weixin credentials.
- Produces: one new real digest delivery record.

- [ ] Run `python -m ruff check src tests`.
- [ ] Run `python -m pytest -q`.
- [ ] Rebuild and restart `api` with `docker compose up --build -d api`.
- [ ] Invoke the scheduled digest entrypoint once inside the API container.
- [ ] Query PostgreSQL for the newest digest and delivery status; reject any content containing deterministic demo phrases.

