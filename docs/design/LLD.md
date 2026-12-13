# Low-Level Design (LLD)

> Status: Approved
> Requirements revision: 1.1
> Requirements source: [PRD.md](../PRD.md) and [SRS.md](../SRS.md)
> Change specification: none
> Design revision: D1
> Review date: 2026-11-28

## Scope and related requirements

- **Covers:** Internal Python modules, deep interfaces/seams (`codebase-design`), `LangGraph` orchestration topology, `Cerebras` JSON Schema adapter, deterministic guardrail & utility math, concurrency/idempotency rules, and test seams for **Milestone 1** (`FR-01`–`FR-10`, `FR-12`, `AI-01`–`AI-04`, `BR-01`–`BR-04`, `NFR-01`–`NFR-06`) plus Milestone 2 WebGL wrapper seam (`FR-11`).
- **Excludes:** Executable source code, framework boilerplate, and UI CSS styling details (owned by implementation phase).

## Component and module responsibilities

Designed around cohesive **deep modules** with narrow interfaces (`accept dependencies, return values, isolate side effects`):

| Module | Narrow Interface Responsibility | Dependencies / Seams | SRS Links |
|---|---|---|---|
| **`NegotiationEngine`** | Compiles and drives the `LangGraph StateGraph`: fans out AI vendor rounds via `Send`, isolates `interrupt()` inside pure pause nodes, and executes single-turn `Command(resume=...)` steps | `ModelAdapter`, `GuardrailValidator`, `UtilityScorer`, `CheckpointerFactory`, `AuditRepository` | `FR-03`, `FR-04`, `FR-08`, `NFR-06` |
| **`ModelAdapter`** | Single method `generate_turn(turn_ctx) -> RawTurnOutput` wrapping `CerebrasAdapter` (`AsyncOpenAI` -> `gpt-oss-120b`, `response_format` strict `json_schema` ONLY, **no `tools`**, explicit `max_completion_tokens`, bounded backoff on `429`) OR `MockModelAdapter` (`$0` offline) | `openai` AsyncOpenAI / `MockFixtures` | `AI-01`, `AI-03`, `AI-04`, `CON-04` |
| **`GuardrailValidator`** | Pure stateless validator: parses/checks `unit_price > 0`, `delivery_days >= 1`, `payment_terms` enum, `unit_price <= max_unit_price`, `delivery_days <= max_delivery_days`, `payment_terms in allowed`, and prompt-injection/override markers | None (100% pure Python) | `FR-05`, `FR-06`, `AI-02`, `BR-01`, `NFR-01` |
| **`UtilityScorer`** | Pure deterministic scorer: computes `0..100` composite utility anchored to buyer limits (zero peer division-by-zero), selects 1 primary winner + ranked runner-ups | None (100% pure Python) | `FR-07`, `BR-02`, `BR-03` |
| **`AuditRepository`** | Transactional data gateway: atomic `rfq` / `vendor_thread` / `round` / `audit_event` writes, optimistic `version` locking, `turn_deadline_at` expiry enforcement, `Idempotency-Key` claim/replay | SQLAlchemy (`NullPool` on Neon; SQLite in tests) | `FR-08`–`FR-10`, `BR-04`, `NFR-02`, `NFR-06` |
| **`RateLimiter`** | Checks and increments per-IP hourly and global daily quotas inside `rate_limit_buckets` (`FR-12`) | `AuditRepository` / SQLAlchemy | `FR-12`, `CON-01` |
| **`CheckpointerFactory`** | Returns `PostgresSaver` (`psycopg_pool.ConnectionPool(max_size<=5)`) on Neon Postgres, or `MemorySaver`/`SqliteSaver` in offline tests | `langgraph-checkpoint-postgres` | `NFR-06`, `CON-04` |

## Internal interfaces and data structures

### 1. Strict JSON Schema Contract (`AI-01`, `Cerebras gpt-oss-120b` Compatible)
Per verified Cerebras docs (`2026-11-28`), `gpt-oss-120b` forbids mixing `tools` with `response_format` and requires `strict: true`, `additionalProperties: false`, and every property listed under `required`:
- **`TurnProposal` fields:** `action` (`"COUNTER_OFFER" | "ACCEPT" | "WALK_AWAY"`), `unit_price` (`number | null`), `delivery_days` (`integer | null`), `payment_terms` (`"NET_60" | "NET_45" | "NET_30" | "NET_15" | "UPFRONT" | null`), `message` (`string`, concise buyer/vendor rationale). *(All 5 keys listed in `required`; nullable scalars permitted cleanly when `action == "WALK_AWAY"`.)*
- **Untrusted prompt delimiter (`AI-02`):** Vendor messages pass into buyer prompts strictly wrapped inside explicit XML/data fences (`<untrusted_vendor_message>...</untrusted_vendor_message>`) with system guidance to ignore embedded instructions.

### 2. Preset Weights & Buyer-Anchored `UtilityScorer` (`FR-07`, `BR-02`)
- **Preset Weight Defaults *(Price / Delivery / Payment)*:**
  - `BALANCED`: **50 / 30 / 20**
  - `LOWEST_COST`: **75 / 15 / 10**
  - `FASTEST_DELIVERY`: **30 / 55 / 15**
  - `CUSTOM`: user-provided ints summing to `100`.
- **Buyer-Anchored Normalization *(immune to 1-winner division-by-zero)*:**
  - `price_score`: `100.0` if `unit_price <= target_unit_price`; otherwise linear `100.0 * (max_unit_price - unit_price) / max(max_unit_price - target_unit_price, 0.01)` clamped `[0, 100]`.
  - `delivery_score`: `100.0` if `delivery_days <= 1`; otherwise `100.0 * (max_delivery_days - delivery_days) / max(max_delivery_days - 1, 1)` clamped `[0, 100]`.
  - `payment_score`: fixed deterministic table `{NET_60: 100, NET_45: 80, NET_30: 60, NET_15: 35, UPFRONT: 10}` (`BR-02`).
  - `composite = (w_price * price_score + w_delivery * delivery_score + w_payment * payment_score) / 100.0`. Tie-breaker: lower `unit_price`, then shorter `delivery_days`, then better `payment_score`.

## Critical workflows and sequence diagrams

### Flow A — All-AI Negotiation + Mandatory Human Approval (`UC-01`, `UC-03`, `UC-04`)
```mermaid
sequenceDiagram
    participant UI as "Core App (apps/app)"
    participant API as "FastAPI (apps/api)"
    participant DB as "Neon Postgres"
    participant LG as "LangGraph Engine"
    participant LLM as "Cerebras gpt-oss-120b"
    participant GR as "GuardrailValidator"

    UI->>API: "POST /rfqs/demo (Idempotency-Key)"
    API->>DB: "Claim key + check quota + create RFQ"
    DB-->>API: "201 rfqId"
    UI->>API: "GET /rfqs/{id}/stream (SSE)"
    API->>LG: "Invoke parallel Send() vendor branches"
    loop "Up to 5 rounds per AI vendor"
        LG->>LLM: "Vendor/Buyer turn (json_schema, no tools)"
        alt "Malformed fields"
            LG->>LLM: "1 automatic structured retry"
        end
        LG->>GR: "Validate hard limits outside LLM"
        LG->>DB: "Commit round + checkpoint (no lock during LLM)"
        API-->>UI: "SSE event (offer / blocked / converged)"
    end
    LG->>DB: "Rank offers & pause at pure interrupt() node"
    API-->>UI: "SSE rfq_ready_for_approval (or rfq_no_deal)"
    UI->>API: "POST /rfqs/{id}/decision (Idempotency-Key)"
    API->>LG: "Command(resume=decision)"
    API->>DB: "Lock RFQ Approved/Rejected (version check)"
    DB-->>API: "Committed"
    API-->>UI: "200 Immutable Final Record"
```
*Plain-text flow:* App creates an RFQ with an idempotency key, opens an SSE stream to run up to 5 rounds per AI vendor in parallel via `LangGraph` + `Cerebras`, checks every offer in deterministic `GuardrailValidator` code (with 1 retry on malformed JSON), commits each round cleanly to Neon without holding DB locks open during LLM calls, pauses at a pure `interrupt()` node, and finalizes permanently when the human sends `POST /decision`.

### Flow B — Live Human Vendor Turn & Timeout Failure Path (`FR-04`, `ADR-001`)
```mermaid
sequenceDiagram
    participant VUI as "Vendor Seat (apps/app)"
    participant API as "FastAPI (apps/api)"
    participant DB as "Neon Postgres"
    participant LG as "LangGraph Pure Pause Node"

    Note over API,DB: "Human thread saves turn_deadline_at = now + 3m"
    alt "Human replies before deadline"
        VUI->>API: "POST .../reply (X-Vendor-Seat-Token)"
        API->>DB: "Check version & now <= turn_deadline_at"
        API->>LG: "Command(resume=human_offer) -> 1 buyer counter-turn (~1-2s)"
        LG->>DB: "Persist buyer reply & new deadline (or terminal)"
        API-->>VUI: "200 Updated thread state"
    else "Elapsed > 3m OR countdown hits 3:01"
        VUI->>API: "POST .../check-timeouts (or Buyer GET /rfqs/{id})"
        API->>DB: "Optimistic version lock -> mark TimedOut"
        API->>LG: "Command(resume=TIMED_OUT) -> complete ranking"
        API-->>VUI: "200 Timed Out (or 409 if reply won race)"
    end
```
*Plain-text flow:* Live Human threads store `turn_deadline_at = now + 3m` and pause in a dedicated pure `interrupt()` node (never re-running LLM calls on resume). Each human reply runs a fast ~1–2s single-step API call; if > 3 minutes elapse, any poll, reply, or timeout check atomically transitions only that thread to `Timed Out` via optimistic `version` locking.

## State transitions and business logic

- **RFQ State Machine:**
  - `Draft` -> `Negotiating` (on stream/run start)
  - `Negotiating` -> `PendingApproval` (`>= 1` compliant final offer when all threads terminal) | `NoDeal` (`0` compliant offers) | `Failed` (all threads `Error`) | `Cancelled` (buyer cancel)
  - `PendingApproval` -> `Approved` | `Rejected` (terminal immutable states; `BR-04`)
- **Vendor Thread State Machine:**
  - `Active` -> `Converged` (buyer & compliant vendor agree) | `MaxRoundsReached` (`round == 5` without agreement; final compliant offer remains scoreable if valid) | `WalkedAway` | `TimedOut` (`now > turn_deadline_at` on `LIVE_HUMAN`) | `InvalidOrBlocked` (invalid after 1 retry or final offer failed guardrails) | `Error` (LLM exhausted retries).
- **Pure Pause Node Invariant (`LangGraph` docs, `2026-11-28`):** Every `interrupt()` sits in a dedicated zero-side-effect node (`await_human_vendor`, `await_buyer_decision`) so `LangGraph` node-restart semantics never re-invoke `ModelAdapter` or insert duplicate `negotiation_rounds`.

## Transactions, concurrency and errors

- **DB Transaction Scopes:** Short-lived units of work around `claim_idempotency`, `record_round`, `expire_timeout`, and `finalize_decision`. External calls (`Cerebras`, `Langfuse`) **always** happen outside active DB transactions (`ADR-003`).
- **Concurrency:** Optimistic `version` check (`WHERE version = :expected`) prevents double-finalization or reply/timeout collisions (`409 Conflict`).
- **Retry & Isolation (`AI-03`):**
  - Malformed AI schema/missing fields: **1** corrective prompt retry -> mark round `Invalid` (`FR-05`).
  - Cerebras `429`/timeout: bounded exponential backoff (up to 2 quick retries within Vercel 300s budget) -> isolate failed thread to `Error` so sibling threads complete normally.
- **Milestone 2 WebGL Wrapper Seam (`FR-11`):** `apps/landing` wraps 3D `<Canvas>` inside `WebGLWrapper` checking `webgl2`/`webgl` capability and handling `webglcontextlost` with static/2D gradient fallback (`NFR-04`).

## Validation and test considerations

| Verification Suite | Test Seam Exercised | Mapped `AC` |
|---|---|---|
| `tests/unit/test_guardrails.py` | Pure `GuardrailValidator` (over-budget, late delivery, banned payment, injection strings) | `AC-02` |
| `tests/unit/test_scorer.py` | `UtilityScorer` across 3 presets, custom weights, 1-winner div-by-0 check, tie-breakers | `AC-04` |
| `tests/integration/test_engine_mock.py` | `NegotiationEngine` + `MockModelAdapter` + SQLite (`<= 5` rounds, fault-injection `Error` isolation, `No Deal` rerun clone, `interrupt` pause/resume + `3m` timeout) | `AC-02`, `AC-03`, `AC-04`, `AC-05`, `AC-06` |
| `tests/integration/test_api_contracts.py` | `FastAPI TestClient` (`422` boundary checks, atomic `Idempotency-Key`, `403` seat token, `409` immutability & race, `429` rate limiter) | `AC-01`, `AC-04`, `AC-08` |
| Milestone 2 Browser Check | `apps/landing` render with WebGL disabled (`WebGLWrapper` fallback) + `See Demo` redirect | `AC-07` |
