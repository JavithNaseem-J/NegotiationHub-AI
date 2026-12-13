# ADR-001: LangGraph + Neon Postgres Checkpoints over Temporal or In-Memory Timers

- **Status:** Accepted
- **Date:** 2026-11-28
- **Design revision:** D1
- **Requirements revision:** 1.1

The bounded recovery execution path is specified in [ADR-006](ADR-006-durable-negotiation-execution.md). It retains LangGraph and the Postgres saver and resumes from committed actor-turn records in a fresh execution generation.

## Context and drivers
- The negotiation engine must execute up to 5 rounds across 2–4 parallel vendor threads (`FR-03`), support a 1-seat Live Human Vendor with a 3-minute per-turn deadline (`FR-04`), pause cleanly at `Pending Approval` (`FR-08`), and survive serverless cold starts without losing state (`NFR-06`) under a `$0` cloud-native budget (`CON-01`).
- Traditional Vercel Hobby cron runs at most once per day (verified `vercel.com`, 2026-11-28), and Vercel serverless functions do not preserve in-memory `asyncio.sleep(180)` timers across separate HTTP requests.

## Options considered
1. **In-memory Python async tasks + `sleep(180)` (Baseline):** Simplest locally, but fails immediately on serverless request restarts and drops live vendor deadlines.
2. **Temporal / Celery + Redis worker cluster:** Enterprise durability and native sleep timers, but requires always-on cluster/worker processes incompatible with `$0` Vercel Hobby serverless hosting (`CON-01`).
3. **LangGraph `StateGraph` + `PostgresSaver` + Persisted `turn_deadline_at` (Selected):** Expresses parallel vendor rounds (`Send`), pure pause nodes (`interrupt` + `Command(resume=...)`), and ACID DB-persisted checkpoints/deadlines checked on every read, poll, and reply.

## Decision and rationale
Adopt **`LangGraph` (`StateGraph` + `Send` + `PostgresSaver` on Neon, swapped for `MemorySaver`/`SqliteSaver` in offline tests)** combined with an explicit **`turn_deadline_at`** column and optimistic `version` locking in application tables.
- Verified against LangGraph official docs (`2026-11-28`): resuming an `interrupt()` restarts the interrupted node from line 1, so every `interrupt()` is isolated inside a dedicated pure pause node (`await_human_input`) with zero LLM calls or DB writes preceding it.
- Live Human sessions advance one step per `POST /reply` request (~1–2s), preventing multi-minute sessions from exceeding Vercel's 300s `maxDuration`.

## Consequences and risks
- **Positive:** Survives serverless scale-to-zero and restarts (`NFR-06`), avoids always-on worker costs (`CON-01`), and prevents double-billing LLM turns on `interrupt` resume.
- **Negative / Risk:** If a Live Human abandons a browser tab without polling, the `Timed Out` transition happens lazily when the RFQ is next queried/resumed (mitigated by an active UI countdown calling `POST /check-timeouts` at `t + 181s`).

## Evidence and verification approach
- Verified `LangGraph` `interrupt()` restart rule, `Command(resume=...)`, and `PostgresSaver` usage via LangGraph docs (`context7`, `2026-11-28`).
- Verified Vercel Hobby 300s Fluid Compute and daily-only cron limits (`vercel.com`, `2026-11-28`).
- Verify during testing via `AC-03` (simulated mid-run state reload & expired `turn_deadline_at` test).

## Reconsideration triggers
- Moving off `$0` serverless onto paid always-on containers (e.g., if real-time multi-day supplier emails require Temporal/Celery background workers).

## Related requirement IDs, docs and ADRs
- Requirements: `FR-03`, `FR-04`, `FR-08`, `NFR-06`, `CON-01`, `AC-03`
- Docs: [HLD.md](../design/HLD.md), [LLD.md](../design/LLD.md), [database-design.md](../design/database-design.md)
