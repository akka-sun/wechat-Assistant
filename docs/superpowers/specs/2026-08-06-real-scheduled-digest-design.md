# Real Scheduled Digest Design

## Problem

The production scheduler falls back to `LearningLoopSystem` when no `digest_handler` is injected. That system uses `DeterministicResearchModel`, so a technically successful delivery contains fixed demo copy instead of subscription-driven research.

## Design

Create a production digest handler that loads the target user's subscription, builds an objective from its topics and exclusions, and runs the existing conversation Agent with the configured live collectors and model. Deliver the rendered result through the existing Weixin delivery client. Application composition must select this handler by default; `LearningLoopSystem` remains available only to explicit demo endpoints and tests.

The handler will fail clearly when a user has no subscription or the Weixin account cannot deliver to that user. It must never silently emit deterministic demo content. Scheduler retry and Redis locking remain unchanged.

## Data flow

`scheduled_digest_entrypoint` -> `JobRunner.run_digest` -> production digest handler -> subscription repository -> conversation Agent/live tools -> Weixin client.

## Verification

Add a regression test proving the default scheduled path does not construct `LearningLoopSystem`, plus focused tests for subscription-derived objectives and delivery. Run unit tests and lint, rebuild the API container, then manually trigger one digest and verify a new sent delivery and non-demo content in PostgreSQL.

