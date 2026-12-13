# ADR-003: Neon Serverless Postgres (-pooler + NullPool) with SQLite Test Parity

- **Status:** Accepted
- **Date:** 2026-11-28
- **Design revision:** D1
- **Requirements revision:** 1.1

## Context and drivers
- System requires ACID persistence for RFQ state machines, idempotency keys, rate-limit counters, audit logs (`FR-10`, `NFR-02`), and LangGraph checkpoints (`NFR-06`) on a `$0` free tier (`CON-01`), while remaining offline-testable without live cloud dependencies (`CON-04`).

## Options considered
1. **Render Free Postgres:** `$0`, but expires after 30 days (`render.com`, `2026-11-28`), risking portfolio demo breakage.
2. **Supabase Free Postgres:** `$0` (500 MB), but pauses entire project after 7 days of inactivity requiring manual dashboard restoration (`supabase.com`, `2026-11-28`), risking silent demo failure for recruiters.
3. **Neon Free Serverless Postgres + Local SQLite Test Parity (Selected):** `$0` (1 GB storage, 100 CU-hours/mo), never expires, and wakes automatically on incoming SQL queries after 5-min idle sleep (`neon.com`, `2026-11-28`).

## Decision and rationale
Use **Neon Serverless Postgres** in cloud deployments (`-pooler` PgBouncer connection string + SQLAlchemy `NullPool` for app queries + small `psycopg_pool.ConnectionPool(max_size<=5)` for `PostgresSaver`) paired with **SQLite + optimistic `version` concurrency control** for local offline automated tests (`CON-04`).
- Using an explicit `version` integer column (`UPDATE ... WHERE id=:id AND version=:v`) instead of relying solely on `SELECT ... FOR UPDATE` prevents SQLite test crashes while still using row locks cleanly on Postgres.
- A daily Vercel Hobby Cron cleans expired `>24h` idempotency keys and `>30-day` anonymous demo runs to stay well under Neon's 1 GB limit.

## Consequences and risks
- **Positive:** Zero 30-day expiry or 7-day manual pause traps; prevents Vercel serverless connection storms via `-pooler` + `NullPool`; offline test suite runs in seconds without network access.
- **Negative / Risk:** First SQL query after > 5 minutes idle incurs a brief ~few-second Neon cold start alongside Vercel's `/health` wake-up.

## Evidence and verification approach
- Verified Neon (`1 GB`, `100 CU-hr`, auto-wake, `-pooler`), Render (`30-day` expiry), and Supabase (`7-day` pause) limits (`2026-11-28`).
- Verify during Milestone 1 via Alembic migration check, `AC-03`/`AC-05` persistence tests on SQLite + Neon integration smoke check.

## Reconsideration triggers
- Exceeding Neon's 100 CU-hour/mo or 1 GB storage limits under heavy traffic, or needing dedicated read replicas.

## Related requirement IDs, docs and ADRs
- Requirements: `FR-10`, `FR-12`, `BR-04`, `NFR-02`, `NFR-06`, `CON-01`, `CON-04`
- Docs: [database-design.md](../design/database-design.md), [HLD.md](../design/HLD.md), [LLD.md](../design/LLD.md)
