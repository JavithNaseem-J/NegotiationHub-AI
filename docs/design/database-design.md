# Database and Data Design

> Status: Approved
> Requirements revision: 1.1
> Requirements source: [PRD.md](../PRD.md) and [SRS.md](../SRS.md)
> Change specification: none
> Design revision: D1
> Review date: 2026-11-28

## Data requirements and access patterns

- **Source of truth:** Relational database (**Neon Serverless Postgres** in Vercel cloud; **SQLite** for local offline automated tests per `CON-04`). Preloaded demo presets (`FR-01`) live as read-only code fixtures so anonymous visitors cannot corrupt shared demo templates.
- **Workloads & volume assumptions *(explicitly hypothesized for V1 portfolio — `NG-05` 0 registered user accounts)*:**
  - ~20–200 monthly demo visitors; 1–5 concurrent active negotiations (`NFR-03` test workload).
  - ~15–25 audit/round records per 3-vendor, 5-round RFQ (~15–30 KB per RFQ), fitting comfortably inside Neon's 1 GB free storage tier (`neon.com`, 2026-11-28) when combined with 30-day anonymous run retention.
- **Access patterns:**
  1. Create RFQ + child vendor threads atomically (`POST /rfqs`, `POST /rfqs/demo`).
  2. Stream/read full RFQ state + ordered rounds + latest offer (`GET /rfqs/{id}`).
  3. Claim `Idempotency-Key` atomically before executing side effects.
  4. Check and transition expired `turn_deadline_at` threads or record human decision with optimistic `version` concurrency control.
  5. Check and increment per-IP / daily run quota counters (`FR-12`).
- **Sensitive fields (`SEC-03`, `SEC-04`):** Store capabilities as SHA-256 digests in `rfqs.owner_digest` and `vendor_threads.seat_token_hash`. Launch and invite responses contain no credentials. Authorization uses the RFQ retention deadline and the invitation's own deadline and generation. [ADR-005](../decisions/ADR-005-anonymous-rfq-capabilities.md)

## Entities and relationships / ER diagram

```mermaid
erDiagram
    RFQ ||--o{ VENDOR_THREAD : "has 2..4"
    RFQ ||--o| RFQ : "parent_rfq_id (rerun)"
    VENDOR_THREAD ||--o{ NEGOTIATION_ROUND : "records 0..5"
    RFQ ||--o{ AUDIT_EVENT : "logs"
    RFQ {
        uuid id PK
        uuid parent_rfq_id FK
        string status
        int version
        jsonb buyer_rules
        jsonb weights
        uuid winning_vendor_thread_id
        timestamp created_at
        timestamp finalized_at
        string owner_digest
        timestamp expires_at
    }
    VENDOR_THREAD {
        uuid id PK
        uuid rfq_id FK
        string vendor_key
        string vendor_name
        string mode
        string status
        int current_round
        timestamp turn_deadline_at
        string seat_token_hash
        timestamp seat_token_expires_at
        int invite_version
        uuid turn_ref
        jsonb final_offer
        float utility_score
        int version
    }
    NEGOTIATION_ROUND {
        uuid id PK
        uuid thread_id FK
        int round_number
        string actor
        string raw_message
        jsonb parsed_offer
        boolean guardrail_passed
        jsonb guardrail_violations
        int latency_ms
        timestamp created_at
    }
    AUDIT_EVENT {
        uuid id PK
        uuid rfq_id FK
        uuid thread_id
        string event_type
        jsonb details
        timestamp created_at
    }
```

*Plain-text summary:* Each `RFQ` owns 2–4 `VENDOR_THREAD` records (each holding 0–5 `NEGOTIATION_ROUND` entries) plus append-only `AUDIT_EVENT` rows; `No Deal` re-runs create a new `RFQ` linked back via `parent_rfq_id`. Two supporting operational tables—`idempotency_keys` and `rate_limit_buckets`—plus `LangGraph` `PostgresSaver` checkpoint tables complete the schema. *(Diagram syntax text-checked; visual rendering unverified until previewed.)*

## Schema, identifiers and constraints

### Core Application Tables *(implemented in [models.py](../../apps/api/app/db/models.py) & `apps/api/alembic/versions/001`–`005`)*
1. **`rfqs`:** `id` (`String(36)` PK), `parent_rfq_id` (nullable `String(36)` FK -> `rfqs.id`), `scenario_key` (nullable string), `item_name` (string, max 200), `quantity` (int), `target_unit_price` (`Float`), `max_unit_price` (`Float`), `max_delivery_days` (int), `preferred_payment_term` (string), `allowed_payment_terms` (JSON list), `scoring_preset` (string), `weight_price` / `weight_delivery` / `weight_payment` (integer columns summing to `100`), `status` (`Draft | Negotiating | PendingApproval | NoDeal | Failed | Approved | Rejected | Cancelled`), `winning_thread_id` (nullable `String(36)`), `decision_reason` (nullable text), `version` (int, default 1), `created_at` / `updated_at` / `finalized_at` / `expires_at` (UTC timestamps), plus `execution_generation`, `execution_lease_until`, `execution_abandons`, and `last_event_cursor`. Numeric bounds are enforced in Pydantic/domain code rather than DB `CHECK` constraints.
2. **`vendor_threads`:** `id` (`String(36)`), `rfq_id`, `vendor_key`, `vendor_name`, `mode`, `status`, `current_round`, `latest_unit_price`, `latest_delivery_days`, `latest_payment_terms`, `latest_message`, `price_score`, `delivery_score`, `payment_score`, `composite_score`, `version`, `created_at`, `updated_at`, `inference_key`, `inference_attempts`, and `pending_reply_key`. Live seats use `turn_ref` and `turn_deadline_at` in `WaitingHuman`. `ProcessingHuman` records a claimed reply. Invitation fields are nullable `seat_token_hash`, nullable `seat_token_expires_at`, and separate `invite_version`. Unique constraints cover `(rfq_id, vendor_key)` and registered seat digests.
3. **`negotiation_rounds`:** `id` (`String(36)` PK), `rfq_id` (FK -> `rfqs.id` CASCADE), `thread_id` (FK -> `vendor_threads.id`), `round_number` (`1..5`), `actor` (`BUYER_AI | VENDOR_AI | HUMAN_VENDOR | SYSTEM`), `action`, `message` (text, capped <= 2,000 chars in Python), flattened `unit_price` / `delivery_days` / `payment_terms`, `guardrail_status`, `guardrail_violations` (JSON list of rule codes), `retry_used` (bool), `latency_ms` (nullable int), `request_id` (nullable `String(64)` indexed), `created_at` (UTC timestamp), unique `(thread_id, round_number, actor)`.
4. **`audit_events`:** Append-only log (`id` `Integer` auto-increment PK, `cursor` `Integer`, `rfq_id` FK, `thread_id` nullable `String(36)`, `event_type` string, `payload` JSON — secrets redacted, `request_id` nullable `String(64)` indexed, `created_at` UTC).
5. **`idempotency_keys`:** `idempotency_key` (string, max 128), `endpoint` (string), `request_hash` (SHA-256 hex), `state` (`IN_PROGRESS | COMPLETED`), `status_code` (nullable int), `response_body` (nullable JSON), `expires_at` (UTC timestamp = `created_at + 24h`).
6. **`rate_limit_buckets`:** `bucket_key` (string PK, e.g. `ip:{YYYYMMDDHH}:{ip_hash}` with 2h TTL or `daily:{YYYYMMDD}` with 48h TTL), `count` (int >= 0), `expires_at` (UTC timestamp).
7. **`LangGraph` Checkpointer Tables:** Managed by `langgraph-checkpoint-postgres` (`AsyncPostgresSaver`) on Neon Postgres (`thread_id = f"{rfq_id}:execution:{generation}"`), and `InMemorySaver` locally/in tests (`apps/api/app/ai/checkpointer.py`).

## Transactions and consistency

Migration `002_rfq_capabilities` adds the nullable owner digest, vendor expiry, invitation generation, and current turn reference. Rows from before the migration have no owner digest or active invitation expiry and fail closed on protected routes. Invitation changes use their own version. Claiming a human reply compares the turn version, deadline, and invitation generation before changing the thread to `ProcessingHuman`.

Migration `003_durable_execution` adds RFQ lease expiry and generation, per-thread inference attempt progress, and a scoped pending reply key. The RFQ row fences every execution publication. A vendor round and its audit and projection use one transaction. The accepted human round is itself the durable input for any recomputed buyer response. LangGraph checkpoint threads are scoped to the RFQ ID and execution generation. RFQ retention covers all of its checkpoint generations. [ADR-006](../decisions/ADR-006-durable-negotiation-execution.md)

Migration `004_committed_event_cursors` adds `rfqs.last_event_cursor` and a unique `audit_events(rfq_id, cursor)`. The existing audit primary key remains the event identity. New event writers increment the owning RFQ row within the business transaction. Abort rolls back the cursor and event. Read-only hydration uses one repeatable database view. Stop old writers during migration and obtain new cursors from buyer hydration after upgrade. [ADR-007](../decisions/ADR-007-canonical-audit-stream.md)

- **Serverless connection strategy (`ADR-003`):**
  - Cloud SQLAlchemy uses Neon's **pooled (`-pooler` / port 6432 PgBouncer)** connection string with `poolclass=NullPool` so ephemeral Vercel functions never hold stale connection pools (`neon.com`, 2026-11-28).
  - `AsyncPostgresSaver` uses `psycopg_pool.AsyncConnectionPool` (default `max_size=4`, clamped `1..5`, `prepare_threshold=None`) initialized during FastAPI `lifespan` (`apps/api/app/ai/checkpointer.py`, `apps/api/app/main.py`).
  - **Strict transaction rule:** Never hold a database transaction or row lock open while awaiting a Cerebras LLM API call (`ADR-003`). Commit `Negotiating` / round state -> call LLM -> open short ACID transaction to record result.
- **Race-condition & immutability protection (`FR-04`, `BR-04`):**
  - `rfqs` mutations (`set_invitation`, `transition_rfq_status`) enforce optimistic `version` checks with PostgreSQL `with_for_update()`, while `vendor_threads` mutations serialize via `_lock_rfq` plus optimistic `version` checks. Zero rows affected triggers `409 Conflict` without corrupting state (e.g., `2:59.9` live human submit vs. `3:00.1` timeout check).
  - Finalized immutability (`BR-04`): Updates check `status NOT IN FINALIZED_RFQ_STATUSES` (`Approved`, `Rejected`, `NoDeal`, `Failed`, `Cancelled`) in both service logic and SQL `WHERE` clause.
- **Atomic Idempotency Claim:** Insert `(idempotency_key, state='IN_PROGRESS', request_hash)` first relying on the unique constraint; on conflict, verify matching `request_hash` (`422 IDEMPOTENCY_KEY_REUSED` if mismatch, `409` if still `IN_PROGRESS`, or replay stored response if `COMPLETED`).

## Indexing and performance considerations

| Index | Target Query | Justification |
|---|---|---|
| `ix_vendor_threads_rfq_id` on `vendor_threads(rfq_id)` | Fetch all threads for `GET /rfqs/{id}` & ranking | Fast parent lookup; avoids table scan |
| `ix_idempotency_keys_expires_at`, `ix_rate_limit_buckets_expires_at`, `ix_rfqs_expires_at` | Daily Vercel Cron retention purge (`/api/v1/internal/cleanup`) | Fast range delete without full scan |

## Data ownership, retention and deletion

- **Ownership:** `apps/api` exclusively reads/writes all tables; neither `apps/app` nor `apps/landing` ever accesses Neon directly (`NFR-05`).
- **Retention (`CON-01` 1 GB Neon ceiling):**
  - `idempotency_keys` & expired `rate_limit_buckets`: purged after **24 hours**.
  - Anonymous sandbox `rfqs` (and cascaded threads/rounds/audit events + LangGraph checkpoints): **30-day retention**, purged by a daily Vercel Hobby Cron (`0 3 * * *` UTC).
- **Privacy:** Zero PII collected (`NG-05`); client IP for rate limiting is stored only as a daily salted SHA-256 hash (`bucket_key`), never raw IP addresses.

## Migration and recovery approach

- **Schema evolution:** Versioned **Alembic** migrations run against Neon prior to deploying `apps/api` updates (`expand-and-contract` additive columns first); `AsyncPostgresSaver.setup()` runs idempotently during FastAPI `lifespan` startup.
- **Recovery:** Because Neon maintains point-in-time branch/restore capabilities and `LangGraph` persists checkpoints per step, a failed Vercel function invocation resumes cleanly from the last committed checkpoint (`NFR-06`) via `GET /rfqs/{id}` or retry without duplicating finalized awards.
