# High-Level Design (HLD)

> Status: Approved
> Original D1 design baseline: requirements revision 1.1; current SRS: 1.2
> Requirements source: [PRD.md](../PRD.md) and [SRS.md](../SRS.md) (bridge: [SPEC.md](../../SPEC.md))
> Change specification: none
> Design revision: D1
> Review date: 2026-11-28

## Requirements and design drivers

- **Requirements history:** D1 was approved against [PRD.md](../PRD.md) and [SRS.md](../SRS.md) rev 1.1. The current SRS rev 1.2 records bounded later amendments; [ADR-006](../decisions/ADR-006-durable-negotiation-execution.md) and the [test strategy](../testing-and-evaluation.md) address the execution timing and evaluation changes. This HLD is not a new approval of the separate Landing design.
- **Primary architecture drivers:**
  - **`FR-03` / `FR-04` / `NFR-06` (Stateful Parallel Negotiation + Serverless Durability):** Bounded 5-round multi-vendor negotiation plus optional 3-minute Live Human Vendor seat that survives serverless scale-to-zero without dropping state or timers.
  - **`FR-05` / `FR-06` / `AI-01`–`AI-04` / `NFR-01` (Deterministic Guardrails & AI Safety):** Untrusted vendor prose never bypasses hard budget, delivery, or payment limits; schema validation and limit enforcement execute in Python code outside the LLM.
  - **`FR-08` / `FR-10` / `BR-04` / `NFR-02` (Human Approval & Audit Integrity):** Mandatory human sign-off locks finalized deals read-only with 100% replayable round/check logs.
  - **`CON-01` / `FR-12` (`$0` Cloud-Native Free Tier & Quota Protection):** Zero paid subscriptions across hosting, Postgres, LLM inference, and observability, protected by per-IP and daily run quotas.
  - **`G-03` / `G-04` / `NFR-05` / `CON-02` (Decoupled Two-Frontend Milestone Split):** Build Milestone 1 Core App + AI Backend first (~75% AI/backend, ~25% UI), then Milestone 2 3D Landing Showcase (`See Demo` -> Core App), keeping UI redesignable without backend rewrites.
- **Explicit workload assumptions *(not measured production telemetry)*:**
  - `0` registered user accounts in V1 (`NG-05`); estimated ~20–200 monthly demo visitors and **1–5 concurrent active demo runs** (original D1 workload assumption; current `NFR-03a`/`NFR-03b` targets apply per run).

## System context and boundaries

```mermaid
flowchart LR
  B["Procurement Buyer / Reviewer"] -->|"Milestone 2: Browse & See Demo"| L["Landing Showcase (apps/landing)"]
  L -->|"Redirect + /health warmup"| A["4-Screen Core App (apps/app)"]
  B -->|"Direct / 1-Click Demo"| A
  HV["Live Human Vendor (Demo Seat)"] -->|"Submit Counter-Offer"| A
  A -->|"HTTPS REST + SSE (/api/v1)"| API["Negotiation Backend (apps/api)"]
  API -->|"TLS Pooled SQL + Checkpoints"| DB[("Neon Postgres")]
  API -->|"HTTPS JSON Schema (no tools)"| LLM["Cerebras gpt-oss-120b API"]
  API -->|"Redacted Traces / Errors"| OBS["Langfuse + Sentry"]
```
*Plain-text summary:* Buyers/reviewers enter directly via the 4-Screen Core App (`Milestone 1`) or through the 3D Landing Showcase (`Milestone 2`, `See Demo` redirect); Live Human Vendors use the Vendor Seat view inside the Core App. Only `apps/api` (`FastAPI + LangGraph`) communicates with **Neon Postgres**, **Cerebras `gpt-oss-120b`**, and **Langfuse/Sentry**. External ERP systems, SMTP/SMS gateways, legal e-signatures, and user logins remain strictly outside V1. *(Diagram syntax text-checked; visual rendering unverified until previewed.)*

## Architecture diagram and major components

```mermaid
flowchart TB
  subgraph DeployableFrontends["Vercel Static Frontends"]
    APP["apps/app (React + Vite + TypeScript + Tailwind)"]
    LAND["apps/landing [Milestone 2] (React + Vite + R3F + Framer Motion)"]
  end

  subgraph Backend["Vercel Python Fluid Compute: apps/api (FastAPI)"]
    GW["REST/SSE Gateway + CORS + Pydantic"]
    RL["RateLimiter (FR-12)"]
    ENG["NegotiationEngine (LangGraph StateGraph + Send + Pure Pause Nodes)"]
    VAL["GuardrailValidator + UtilityScorer (Deterministic Python)"]
    LLM_AD["ModelAdapter (CerebrasAdapter / MockModelAdapter)"]
    REPO["AuditRepository + CheckpointerFactory"]
    GW --> RL --> REPO
    GW --> ENG
    ENG --> VAL
    ENG --> LLM_AD
    ENG --> REPO
  end

  APP -->|"REST + SSE + X-Vendor-Seat-Token"| GW
  LAND -->|"GET /health warmup"| GW
  REPO -->|"SQLAlchemy NullPool (-pooler) + PostgresSaver"| NEON[("Neon Serverless Postgres")]
  LLM_AD -->|"AsyncOpenAI strict json_schema"| CER["Cerebras Inference (gpt-oss-120b)"]
  ENG -->|"Redacted spans"| LF["Langfuse + Sentry"]
```
*Plain-text summary:* A **modular monolith backend (`apps/api`)** paired with **two decoupled static frontends** (`apps/app`, plus `apps/landing` in Milestone 2)—avoiding Kafka/Redis/Temporal complexity while preserving clean module seams (`NegotiationEngine`, `GuardrailValidator`, `UtilityScorer`, `ModelAdapter`, `AuditRepository`, `RateLimiter`).

## Component responsibilities and communication

| Deployable Unit / Module | Responsibility | Communication & Ownership |
|---|---|---|
| **`apps/app` (`Milestone 1`)** | 4-screen SaaS UI (`Demo / New RFQ`, `Live SSE Feed`, `Compare & Approve`, `Live Vendor Seat`); zero business/rule logic (`NFR-05`) | Calls `apps/api` over HTTPS REST + SSE; passes `Idempotency-Key` and `X-Vendor-Seat-Token` |
| **`apps/landing` (`Milestone 2`)** | Public showcase (`Home`, `About`, `Working Process`, 3D hero with `WebGLWrapper` 2D fallback); pings `/health` on load and redirects `See Demo` to `apps/app` | Static CDN assets; zero DB or AI calls (`FR-11`) |
| **`apps/api` (`FastAPI + LangGraph`)** | Validates inputs (`422`), enforces `FR-12` quotas (`429`), runs parallel `LangGraph` rounds (`<= 5`), checks hard guardrails outside LLM, ranks winner, locks `Approved`/`Rejected`, streams SSE events | Owns all reads/writes to Neon Postgres and outbound calls to Cerebras (`gpt-oss-120b`), `Langfuse`, and `Sentry` |

## Data flow and external dependencies

1. **RFQ Launch & AI Negotiation (`UC-01`–`UC-03`):** `apps/app` posts demo/custom RFQ with `Idempotency-Key` -> `apps/api` validates schema, checks `rate_limit_buckets`, commits initial rows (`Draft`), and returns `201` (`+ one-time vendor_seat_token` if Live Human enabled). Opening `GET /api/v1/rfqs/{id}/stream` (SSE with `X-Accel-Buffering: no`) starts `LangGraph` parallel branches (`Send`), running up to 5 rounds via `CerebrasAdapter` (or `MockModelAdapter`), validating every offer in `GuardrailValidator`, committing round rows outside LLM calls, and pausing inside a dedicated pure `interrupt()` node (`PendingApproval` or `NoDeal`).
2. **Live Human Vendor Turn & 3-Min Timeout (`FR-04`, `ADR-001`):** Human vendor submits `POST .../reply` (~1–2s single-step resume via `Command(resume=...)`), ensuring multi-minute human sessions never hit Vercel's 300s `maxDuration`. Expiration (`now > turn_deadline_at`) is checked authoritatively on every `GET`, `reply`, and `POST .../check-timeouts` with optimistic `version` locking (`409` on tie).
3. **Human Decision & `No Deal` Recovery (`UC-04`):** `POST .../decision` atomically resumes final approval node and locks RFQ `Approved`/`Rejected` forever (`BR-04`). `No Deal` clones parameters into a new `rfq_id` (`parent_rfq_id`) preserving Attempt 1's audit trail.
4. **External Dependencies & Limits *(verified 2026-11-28)*:**
   - **Vercel Hobby:** `maxDuration: 300s` (Fluid Compute), `500 MB` uncompressed Python bundle cap (`vercel.json`), daily-only legacy cron (`0 3 * * *` cleanup).
   - **Neon Free Tier:** `1 GB` storage, `100 CU-hr/mo`, 5-min idle auto-sleep + auto-wake; `-pooler` PgBouncer URL + `NullPool` + `PostgresSaver` (`max_size <= 5`).
   - **Cerebras `gpt-oss-120b`:** `https://api.cerebras.ai/v1`, `response_format` strict `json_schema` **only** (never mix `tools`), explicit `max_completion_tokens`.
   - **Langfuse / Sentry Free Tiers:** `50k units/mo (30d)` and `5k errors/mo (30d)`, secrets scrubbed before export.

## Quality attributes and failure handling

| NFR / Risk | Design Mechanism | Verification Approach |
|---|---|---|
| `NFR-01` Guardrail Integrity | `GuardrailValidator` deterministic checks outside LLM + pure `interrupt()` node preventing double-execution | `AC-02` unit + adversarial injection tests (`MockModelAdapter`) |
| `NFR-02` Audit Completeness | Append-only `negotiation_rounds` + `audit_events` committed per step; `No Deal` reruns clone rather than overwrite | `AC-05` persistence & replay tests |
| `NFR-03a` / `NFR-03b` Reliability & Speed | Bounded 5 rounds, tight `max_completion_tokens`, bounded `429` backoff, per-thread `Error` isolation (`AI-03`), and the 35-second execution slice in ADR-006 | `AC-05` fault injection + `AC-06` mock benchmark; live 5 RPM objective remains separate |
| `NFR-04` Responsiveness & Fallback | SSE live feed (`X-Accel-Buffering: no`), `/health` cold-start warmup on Landing, `WebGLWrapper` 2D fallback | `AC-01`, `AC-07` browser & integration checks |
| `NFR-05` / `NFR-06` Decoupling & Durability | OpenAPI-driven REST/SSE boundary; Neon `LangGraph` checkpoints + `turn_deadline_at` + optimistic `version` | `AC-03` simulated restart + `AC-08` boundary inspection |

## Deployment topology and operational considerations

- **Monorepo Layout:** `apps/api` (Vercel Python Fluid Compute + Alembic migrations + daily cleanup cron), `apps/app` (Vercel static Vite SPA — Milestone 1), `apps/landing` (Vercel static Vite + R3F SPA — Milestone 2).
- **Environments & Isolation:** Local dev/test runs offline with `SQLite` + `MockModelAdapter` (`CON-04`); cloud deployment runs on Vercel Preview/Production branches backed by Neon Postgres branches and server-only Vercel Env Vars (`DATABASE_URL`, `CEREBRAS_API_KEY`, `ALLOWED_ORIGINS`, `LANGFUSE_*`, `SENTRY_DSN`).
- **Scaling & Bottleneck Threshold *(Comprehension Check 5)*:** Expected first bottleneck under heavy traffic (`e.g. 100 concurrent Run Demo bursts`) is **Cerebras free-tier `429` rate limits** (followed by Neon CU-hour/connection saturation). Reconsider adding a secondary LLM fallback adapter (`Gemini Flash`/`Groq`) or paid worker queue when `429` rates exceed ~5% of runs in Langfuse/Vercel logs.

## Alternatives, trade-offs and ADR links

### Architecture Decision Index
| ADR | Summary |
|---|---|
| [ADR-001](../decisions/ADR-001-langgraph-neon-checkpoints.md) | `LangGraph` + Neon Postgres Checkpoints & `turn_deadline_at` over Temporal or in-memory timers |
| [ADR-002](../decisions/ADR-002-three-unit-vercel-milestone-split.md) | Three-Unit Vercel Monorepo Split (`apps/app`, `apps/api`, `apps/landing`) & Milestone 2 isolation |
| [ADR-003](../decisions/ADR-003-neon-serverless-postgres.md) | Neon Serverless Postgres (`-pooler` + `NullPool`) with SQLite offline test parity |
| [ADR-004](../decisions/ADR-004-cerebras-json-schema-mock-adapter.md) | Cerebras `gpt-oss-120b` strict JSON Schema (`no tools`) + `$0` MockModelAdapter |

### Design Document Index
- [HLD.md](./HLD.md) — System context, topology, drivers, and readiness record (`rev D1`)
- [LLD.md](./LLD.md) — Deep modules, `LangGraph` sequences, scoring math, state machines, and test seams (`rev D1`)
- [database-design.md](./database-design.md) — Neon/SQLite schema, ER model, concurrency/idempotency, indexes, retention (`rev D1`)
- [API-contract.md](./API-contract.md) — REST/SSE endpoints, error envelope, `Idempotency-Key`, seat token (`rev D1`)
- [security-design.md](../security-design.md) — Trust boundaries, STRIDE/OWASP LLM threat model, CORS, rate limiting (`rev D1`)
- [decisions/README.md](../decisions/README.md) — ADR index and standards (`rev D1`)

### Requirements-to-Design Coverage (`rev 1.1` -> `D1`)
| Requirement Group | Covered By | Status |
|---|---|---|
| `FR-01`–`FR-10`, `BR-01`–`BR-04` | `HLD`, `LLD`, `database-design`, `API-contract`, `ADR-001`, [frontend-design.md](./frontend-design.md) | Covered (`D1` / `FE Approved`) |
| `FR-11` (3D Landing Showcase) | `HLD`, `LLD` (`WebGLWrapper`), `ADR-002` | Covered (`Milestone 2`) |
| `FR-12`, `SEC-01`–`SEC-05` | `security-design`, `database-design` (`rate_limit_buckets`), `API-contract` | Covered (`D1`) |
| `AI-01`–`AI-04`, `NFR-01`–`NFR-06`, `CON-01`–`CON-04` | `LLD` (`ModelAdapter`, `GuardrailValidator`), `ADR-003`, `ADR-004`, `HLD` | Covered (`D1`) |

### Open Risks, Comprehension Status & Readiness Record
- **Design Comprehension Checks (`design/references/grilling-rules.md`):** **All 5 of 5 checks passed** during interactive review on `2026-11-28` (`1.` 3-unit split vs monolith & Neon checkpoints; `2.` E2E `Run Demo` request trace & code guardrails; `3.` `$0` stack constraints, 0 registered users, & Vercel 500 MB bundle limit; `4.` single-vendor `Error` isolation + retries + audit persistence; `5.` Cerebras `429` as first scaling bottleneck).
- **Non-blocking Evidence Limits & Deferred Items:**
  - Exact Cerebras `gpt-oss-120b` p95 latency and `429` ceilings under the user's API key remain to be measured in Milestone 1 evaluation (`docs/testing-and-evaluation.md`).
  - Mermaid diagram syntax is text-verified; visual rendering in an external Markdown viewer has not yet been executed.
  - Benchmark persona calibration for the `>= 5%` synthetic savings target (`AC-06`) waits for engineering setup/evaluation.
- **Baseline Readiness Status:** **Ready for Phase 4 (`/constraints` & `planning-and-task-breakdown`)** — all design docs consistent at `Requirements revision: 1.1` and `Design revision: D1`, with zero blocking issues.
