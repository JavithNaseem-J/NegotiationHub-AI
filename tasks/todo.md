# Task Checklist (`tasks/todo.md`)

> Baseline: [SPEC.md](../SPEC.md) (`Requirements rev 1.1`) | [HLD.md](../docs/design/HLD.md) (`Design rev D1`) | [CONSTRAINTS.md](../CONSTRAINTS.md) | [AGENTS.md](../AGENTS.md)
> Discipline: TDD (`RED -> GREEN -> REFACTOR`), Ponytail Minimalism Ladder, `S`/`M` tasks (`<= 5` files), explicit Checkpoints.

---

## Milestone 1A: Foundation & Safety Core

### Task 1: Initialize Git, Python 3.12 `.venv` (`uv`), slim manifests, and env templates
**Description:** Initialize repository version control, `.gitignore`, `.env.example`, and the Python `3.12` virtual environment inside `apps/api` using `uv` with slim runtime dependencies (`< 500 MB` unzipped) plus dev tools (`mypy`, `pytest-cov`, `pip-audit`).

**Acceptance criteria:**
- [x] `.git` repository initialized cleanly without committing `.env*` secrets; `.gitignore` and placeholder-only `.env.example` exist.
- [x] `apps/api/pyproject.toml` and committed `apps/api/uv.lock` contain slim runtime deps (`fastapi`, `uvicorn`, `langgraph`, `langgraph-checkpoint-postgres`, `openai`, `sqlalchemy`, `psycopg[binary]`, `alembic`, `pydantic`, `pydantic-settings`) and zero `torch`/`pandas`/`numpy`.
- [x] Local `.venv` resolves Python `3.12.x`, `ruff`, `mypy`, `pytest-cov`, and `pip-audit` cleanly.

**Verification:**
- [x] Commands pass: `uv sync --project apps/api && uv run --project apps/api ruff --version && uv run --project apps/api mypy --version && uv run --project apps/api pip-audit --version`
- [x] Bundle sanity check: Verify `.venv/Lib/site-packages` uncompressed footprint stays well under `500 MB`. (`114.65 MB` including dev tools; `pip-audit` `0` vulnerabilities after upgrading `langgraph==1.2.24` and `langgraph-checkpoint-postgres==3.2.1`.)

**Dependencies:** Explicit user authorization to initialize `.git` and install `.venv` dependencies.

**Files likely touched:**
- `.gitignore`
- `.env.example`
- `apps/api/pyproject.toml`
- `apps/api/uv.lock`
- `apps/api/app/__init__.py`

**Estimated scope:** Medium (5 files)

---

### Task 2: Add `scripts/floor-guard.mjs` and activate `CONSTRAINTS.md` quality gates
**Description:** Adapt the diff-scoped floor guard script from `constraint-driven-development` for Python/TypeScript patterns, add root convenience check commands, and verify `gitleaks` availability (ask user if install is needed) plus baseline green run against a clean control and deliberate test violation.

**Acceptance criteria:**
- [x] `scripts/floor-guard.mjs` detects suppression comments, unimplemented stubs, skipped/deleted tests, stripped assertions, and weakened `CONSTRAINTS.md` thresholds, returning exit codes `0`/`1`/`2` accurately.
- [x] Baseline check passes (`exit 0`) on clean repo state, and fails closed (`exit 1`) on a temporary deliberate suppression/stub test (then reverted).
- [x] Secret scanning (`gitleaks --redact`) is verified working locally or flagged for explicit user install/CI decision. (`gitleaks` absent on local PATH -> documented CI-only + `floor-guard` literal secret check locally.)

**Verification:**
- [x] Command passes: `node scripts/floor-guard.mjs --base HEAD` (or configured merge base) -> `exit 0` (`npm run check:floor` & `npm run check:api-fast` exit `0`)
- [x] Manual check: Deliberate `# noqa` test triggers exit `1`; clean revert returns exit `0` (`missing-base` verified exit `2`).

**Dependencies:** Task 1

**Files likely touched:**
- `scripts/floor-guard.mjs`
- `package.json`

**Estimated scope:** Small (2 files)

---

### Task 3: Implement `GuardrailValidator` with 100% unit and adversarial coverage
**Description:** Build the pure stateless `GuardrailValidator` and `TurnProposal` Pydantic models (`unit_price > 0`, `delivery_days >= 1`, `payment_terms` enum, hard buyer limits `BR-01`, prompt-injection boundary checks `AI-02`, and 1-retry signaling `FR-05`/`FR-06`).

**Acceptance criteria:**
- [x] Rejects offers exceeding `max_unit_price`, `max_delivery_days`, or disallowed `payment_terms` deterministically outside any LLM text.
- [x] Signals 1 retry on missing/malformed AI fields and blocks prompt-injection override attempts (`AC-02`).
- [x] Achieves `100%` line coverage across `apps/api/app/domain/guardrails.py`.

**Verification:**
- [x] Tests pass: `uv run --project apps/api pytest apps/api/tests/unit/test_guardrails.py --cov=app.domain.guardrails --cov-fail-under=100`
- [x] Lint & types pass: `uv run --project apps/api ruff check . && uv run --project apps/api mypy apps/api`

**Dependencies:** Task 2

**Files likely touched:**
- `apps/api/app/domain/guardrails.py`
- `apps/api/tests/unit/test_guardrails.py`

**Estimated scope:** Small (2 files)

---

### Task 4: Implement `UtilityScorer` and preloaded demo fixtures with 100% coverage
**Description:** Implement buyer-anchored multi-term utility scoring (`BALANCED` `50/30/20`, `LOWEST_COST` `75/15/10`, `FASTEST_DELIVERY` `30/55/15`, custom 100% split), payment ranking (`NET_60 > NET_45 > NET_30 > NET_15 > UPFRONT`), deterministic tie-breaking, single-winner ranking (`FR-07`, `BR-02`, `BR-03`), and read-only preloaded tail-spend demo scenarios (`FR-01`).

**Acceptance criteria:**
- [x] Buyer-anchored scoring works with 1 or more compliant offers without peer division-by-zero bugs.
- [x] Validates custom weight sums (`== 100%`), ranks 1 recommended winner + alternatives, and returns deterministic preloaded demo fixtures with diverse vendor personas.
- [x] Achieves `100%` line coverage across `apps/api/app/domain/scoring.py` and `demos.py`.

**Verification:**
- [x] Tests pass: `uv run --project apps/api pytest apps/api/tests/unit --cov=app.domain --cov-fail-under=100` (`21 passed`, `162/162` stmts = `100.00%`)
- [x] Lint & types pass: `uv run --project apps/api ruff check . && uv run --project apps/api mypy apps/api` (`7 files` clean)

**Dependencies:** Task 3

**Files likely touched:**
- `apps/api/app/domain/scoring.py`
- `apps/api/app/domain/demos.py`
- `apps/api/tests/unit/test_scoring.py`

**Estimated scope:** Small (3 files)

---

### Checkpoint 1: Foundation & Safety Core
- [x] `ruff check`, `ruff format --check`, `mypy`, `floor-guard`, and `100%` coverage on `GuardrailValidator` & `UtilityScorer` pass.

---

## Milestone 1B: Persistence, AI Adapter & `LangGraph` Engine

### Task 5: Implement SQLAlchemy models, Alembic migrations, `AuditRepository`, `Idempotency`, and `RateLimiter`
**Description:** Implement the database layer supporting Neon Postgres (`NullPool` + `-pooler`) and SQLite test parity (`ADR-003`): `rfqs`, `vendor_threads`, `negotiation_rounds`, `audit_events`, `idempotency_keys`, `rate_limit_buckets`, Alembic initial migration, optimistic `version` concurrency control, `BR-04` immutability lock, hashed `X-Vendor-Seat-Token`, and `FR-12` quota checks.

**Acceptance criteria:**
- [x] Atomic `Idempotency-Key` claim replays completed results, rejects mismatched payload with `422`, and returns `409` for in-flight duplicates.
- [x] Optimistic `version` lock prevents concurrent reply/timeout collisions (`409`); `Approved`/`Rejected` RFQs block mutations (`BR-04`); `RateLimiter` returns `429` past IP/daily cap (`FR-12`).
- [x] Test coverage on repository/rate-limit code is `>= 85%`.

**Verification:**
- [x] Migration & tests pass: `uv run --project apps/api pytest apps/api/tests/integration/test_repository.py --cov=apps/api/app/db --cov-fail-under=85`
- [x] Lint & types pass: `uv run --project apps/api ruff check . && uv run --project apps/api mypy apps/api`

**Dependencies:** Checkpoint 1

**Files likely touched:**
- `apps/api/app/db/models.py`
- `apps/api/app/db/repository.py`
- `apps/api/alembic/env.py`
- `apps/api/alembic/versions/001_initial_schema.py`
- `apps/api/tests/integration/test_repository.py`

**Estimated scope:** Medium (5 files)

---

### Task 6: Implement `ModelAdapter` (`CerebrasAdapter` + `MockModelAdapter`) and `CheckpointerFactory`
**Description:** Implement `ModelAdapter` interface with `CerebrasAdapter` (`AsyncOpenAI` `base_url="https://api.cerebras.ai/v1"`, model `gpt-oss-120b`, `response_format` strict `json_schema` only, zero `tools`, explicit `max_completion_tokens`, bounded `429` retries per `ADR-004`), deterministic `$0` `MockModelAdapter` (`AI-04`), and `CheckpointerFactory` (`PostgresSaver` on Neon with `ConnectionPool(max_size<=5)` / `MemorySaver` in tests).

**Acceptance criteria:**
- [x] `CerebrasAdapter` payload construction asserts zero `tools` parameter, `strict: true`, `additionalProperties: false`, all fields in `required`, and explicit `max_completion_tokens`.
- [x] Transient `429`/timeout errors perform bounded retries then raise typed `UpstreamLLMError` for per-thread isolation (`AI-03`).
- [x] `MockModelAdapter` runs deterministically offline (`>= 85%` line coverage).

**Verification:**
- [x] Tests pass: `uv run --project apps/api pytest apps/api/tests/unit/test_model_adapter.py --cov=app.ai --cov-fail-under=85`
- [x] Lint & types pass: `uv run --project apps/api ruff check . && uv run --project apps/api mypy apps/api`

**Dependencies:** Task 3

**Files likely touched:**
- `apps/api/app/ai/adapter.py`
- `apps/api/app/ai/mock_adapter.py`
- `apps/api/app/ai/checkpointer.py`
- `apps/api/tests/unit/test_model_adapter.py`

**Estimated scope:** Medium (4 files)

---

### Task 7: Implement `NegotiationEngine` (`LangGraph`) and run offline evaluation suite
**Description:** Build `NegotiationEngine` using `LangGraph StateGraph`, `Send` parallel vendor branches capped at 5 rounds, 1 malformed-output retry, single-thread `Error` isolation (`AI-03`), dedicated zero-LLM pure `interrupt()` pause nodes (`await_human_vendor`, `await_buyer_decision`), persisted `turn_deadline_at` 3-min expiry handling, `No Deal` clone support, and run the offline `MockModelAdapter` benchmark (`AC-02`, `AC-03`, `AC-05`, `AC-06`).

**Acceptance criteria:**
- [x] Resuming `interrupt()` via `Command(resume=...)` never re-invokes `ModelAdapter` or duplicates `negotiation_rounds` (`ADR-001`).
- [x] Single-vendor failure isolates to `Error` while sibling vendors finish; 3-minute expired `turn_deadline_at` transitions only the human thread to `TimedOut`.
- [x] Offline benchmark passes `100%` guardrail compliance, `100%` audit completeness, `>= 90%` clean termination, and `>= 5%` median utility delta on cooperative mock personas (`AC-06`).

**Verification:**
- [x] Tests & benchmark pass: `uv run --project apps/api pytest apps/api/tests/integration/test_engine.py --cov=apps/api/app/engine --cov-fail-under=85`
- [x] Lint & types pass: `uv run --project apps/api ruff check . && uv run --project apps/api mypy apps/api`

**Dependencies:** Tasks 4, 5, 6

**Files likely touched:**
- `apps/api/app/engine/graph.py`
- `apps/api/app/engine/state.py`
- `apps/api/tests/integration/test_engine.py`
- `apps/api/tests/fixtures/eval_scenarios.json`

**Estimated scope:** Medium (4 files)

---

### Checkpoint 2: Negotiation Engine & Benchmark
- [x] Full `pytest` suite (`100%` safety/scoring core, `>= 85%` DB/AI/engine), `mypy`, `ruff`, `pip-audit`, and `floor-guard` pass offline.

---

## Milestone 1C: `FastAPI` Backend, 4-Screen Core App & Milestone 1 Gate

### Task 8: Build `FastAPI` core REST endpoints, schemas, CORS, and uniform error envelope
**Description:** Implement `apps/api/app/main.py` and core REST routes (`/api/v1/health`, `/demos`, `POST /rfqs/demo`, `POST /rfqs`, `GET /rfqs/{id}`, `POST /rfqs/{id}/decision`, `POST /rfqs/{id}/rerun`), Pydantic camelCase contracts, explicit `ALLOWED_ORIGINS` CORS, security headers, and unified `{ error: { code, message, details, requestId } }` handler (`API-contract.md`).

**Acceptance criteria:**
- [x] Invalid buyer inputs fail at Pydantic boundary with `422 VALIDATION_ERROR`; `No Deal` rerun clones into new `rfq_id` with `parent_rfq_id` preserving Attempt 1.
- [x] `POST /decision` locks RFQ immutable (`BR-04`), returning `409 RFQ_IMMUTABLE` on subsequent attempts.
- [x] TestClient contract suite passes `>= 85%` coverage.

**Verification:**
- [x] Tests pass: `uv run --project apps/api pytest apps/api/tests/integration/test_api_rest.py --cov=apps/api/app/api --cov-fail-under=85`
- [x] Lint & types pass: `uv run --project apps/api ruff check . && uv run --project apps/api mypy apps/api`

**Dependencies:** Checkpoint 2

**Files likely touched:**
- `apps/api/app/main.py`
- `apps/api/app/api/schemas.py`
- `apps/api/app/api/routes_rfqs.py`
- `apps/api/tests/integration/test_api_rest.py`

**Estimated scope:** Medium (4 files)

---

### Task 9: Build `FastAPI` SSE stream, live vendor reply/timeout routes, and telemetry hooks
**Description:** Add `GET /api/v1/rfqs/{id}/stream` (SSE with `X-Accel-Buffering: no`), `POST .../vendors/{thread_id}/reply` (enforcing `X-Vendor-Seat-Token`), `POST .../check-timeouts`, redacted structured JSON logging (`request_id`, `rfq_id`), and optional env-gated `Langfuse` + `Sentry` instrumentation (`API-contract.md`, `security-design.md`).

**Acceptance criteria:**
- [x] SSE stream emits `round_started`, `vendor_offer_parsed`, `guardrail_checked`, `thread_terminal`, and completion events incrementally without buffering headers.
- [x] Missing/wrong `X-Vendor-Seat-Token` returns `403 INVALID_SEAT_TOKEN`; valid reply advances single buyer counter-turn (~1–2s in mock/live) and persists checkpoint.
- [x] Logs and telemetry redact secrets/tokens (`SEC-04`); test coverage `>= 85%`.

**Verification:**
- [x] Tests pass: `uv run --project apps/api pytest apps/api/tests/integration/test_api_stream.py --cov=apps/api/app/api --cov-fail-under=85`
- [x] Audit & lint pass: `uv run --project apps/api ruff check . && uv run --project apps/api mypy apps/api && uv run --project apps/api pip-audit`

**Dependencies:** Task 8

**Files likely touched:**
- `apps/api/app/api/routes_stream.py`
- `apps/api/app/telemetry.py`
- `apps/api/tests/integration/test_api_stream.py`

**Estimated scope:** Small (3 files)

---

### Task 10: Scaffold `apps/app` (React + Vite + TS + Tailwind CSS) and Screen 1
**Description:** Initialize `apps/app` with `package.json` + `package-lock.json` + `vitest` + `eslint` + `tsc` + Tailwind CSS v4 (`@tailwindcss/vite`), configure monochrome design tokens (`frontend-design.md`), build typed API client against `API-contract.md`, `/health` cold-start status banner, and Screen 1 (`1-Click Preloaded Demo` launcher + `5-Field Custom RFQ` form with preset/custom 100% weight toggle).

**Acceptance criteria:**
- [x] `apps/app` launches with 0 login steps, shows cold-start warmup cleanly, launches preloaded demos in 1 click, and validates the 5-field custom RFQ form + 100% weight constraint before POST.
- [x] Zero negotiation/guardrail logic inside frontend components (`NFR-05`).
- [x] `tsc --noEmit`, `npm run lint`, `npm audit --audit-level=high`, and `vitest` coverage `>= 85%` pass.

**Verification:**
- [x] Checks pass: `npm --prefix apps/app run build && npm --prefix apps/app exec tsc -- --noEmit && npm --prefix apps/app run lint && npm --prefix apps/app run test:cov`

**Dependencies:** Task 8

**Files likely touched:**
- `apps/app/package.json`
- `apps/app/package-lock.json`
- `apps/app/src/api/client.ts`
- `apps/app/src/pages/LaunchRfqPage.tsx`
- `apps/app/src/__tests__/LaunchRfqPage.test.tsx`

**Estimated scope:** Medium (5 files)

---

### Task 11: Build `apps/app` Screens 2 & 3 (`Live SSE Feed` + `Compare & Approve` / `No Deal`)
**Description:** Implement live incremental SSE round feed (`EventSource`/fetch stream), ranked vendor comparison cards with utility breakdown vs. Round 1, replayable audit log drawer, `Approve` / `Switch Compliant Vendor` / `Reject All` actions, and clean `No Deal` rule-failure explanation with `Adjust Limits & Re-run` flow (`CAP-05`, `CAP-06`, `CAP-07`).

**Acceptance criteria:**
- [x] Vendor offers/blocks render incrementally as SSE events arrive without full-page reloads (`NFR-04`), escaping all vendor text safely (`THR-02`, zero `dangerouslySetInnerHTML`).
- [x] `Compare & Approve` handles `PendingApproval`, immutable `Approved`/`Rejected`, and `NoDeal` limit-edit re-run transitions cleanly.
- [x] `vitest` component/mock-API tests achieve `>= 85%` coverage on changed files.

**Verification:**
- [x] Checks pass: `npm --prefix apps/app exec tsc -- --noEmit && npm --prefix apps/app run lint && npm --prefix apps/app run test:cov`

**Dependencies:** Tasks 9, 10

**Files likely touched:**
- `apps/app/src/pages/NegotiationWorkspacePage.tsx`
- `apps/app/src/components/CompareDecisionSection.tsx`
- `apps/app/src/components/AuditAndRulesRail.tsx`
- `apps/app/src/__tests__/NegotiationFeed.test.tsx`

**Estimated scope:** Medium (4 files)

---

### Task 12: Build `apps/app` Screen 4 (`Live Vendor Seat`), Vercel config, and Milestone 1 Gate
**Description:** Build interactive `Live Vendor Seat` screen with live 3-minute countdown (`POST /check-timeouts` on expiry) and `X-Vendor-Seat-Token` submission, add `apps/api/vercel.json` (`maxDuration: 300`, daily cleanup cron `0 3 * * *` + cleanup endpoint) and `apps/app/vercel.json`, verify Neon migrations + live Cerebras `gpt-oss-120b` smoke test, and record actual measurements in `testing-and-evaluation.md` & `CONSTRAINTS.md`.

**Acceptance criteria:**
- [x] Live Vendor Seat enforces countdown, submits valid counter-offers or walk-aways, and handles `409` timeout races cleanly.
- [x] `apps/api/vercel.json` sets `"maxDuration": 300` and daily cleanup cron (`0 3 * * *`) plus `apps/app/vercel.json`; Python bundle verified `< 500 MB`.
- [ ] Full `AC-01`–`AC-06` and `AC-08` tests + live Neon & Cerebras smoke run pass; user approves Milestone 1 gate before Milestone 2 begins (`CON-02`).

**Verification:**
- [ ] Full Milestone 1 check: Backend `pytest --cov` + `mypy` + `ruff` + `pip-audit`, Frontend `tsc` + `lint` + `vitest --coverage` + `npm audit`, `node scripts/floor-guard.mjs`, and live smoke verification (`AC-01`–`AC-06`, `AC-08`).

**Dependencies:** Task 11

**Files likely touched:**
- `apps/app/src/pages/LiveVendorSeatPage.tsx`
- `apps/app/src/__tests__/LiveVendorSeat.test.tsx`
- `apps/api/vercel.json`
- `apps/api/app/api/routes_cron.py`
- `apps/app/vercel.json`

**Estimated scope:** Medium (5 files)

---

### Checkpoint 3 (Milestone 1 Gate — Required Before Milestone 2)
- [ ] All Milestone 1 acceptance criteria (`AC-01`–`AC-06`, `AC-08`) and all `CONSTRAINTS.md` checks pass; human signs off Milestone 1.

---

## Milestone 2: Public 3D Landing Showcase (`apps/landing`)

### Task 13: Scaffold `apps/landing`, layout, `/health` warmup ping, `See Demo` redirect, and `WebGLWrapper`
**Description:** Initialize separate `apps/landing` Vite + React + TypeScript + Tailwind + `Framer Motion` workspace (`package-lock.json`, `vercel.json`), create navigation (`Home`, `About`, `Working Process`, `See Demo` CTA targeting `VITE_APP_URL`), add silent `GET /api/v1/health` warmup ping on mount (`ADR-002`), and implement `WebGLWrapper` with WebGL detection and context-loss static gradient fallback (`FR-11`, `NFR-04`).

**Acceptance criteria:**
- [ ] Clicking `See Demo` navigates directly to `VITE_APP_URL` (`apps/app`) with zero login friction (`FR-11`).
- [ ] When `webgl2`/`webgl` is unavailable or `webglcontextlost` fires, `WebGLWrapper` renders clean static/2D fallback without crashing (`NFR-04`).
- [ ] `tsc --noEmit`, `eslint`, `npm audit --audit-level=high`, and `vitest` (`>= 85%`) pass.

**Verification:**
- [ ] Checks pass: `npm --prefix apps/landing run build && npm --prefix apps/landing exec tsc -- --noEmit && npm --prefix apps/landing run lint && npm --prefix apps/landing run test:cov`

**Dependencies:** Checkpoint 3 (Milestone 1 Gate approved)

**Files likely touched:**
- `apps/landing/package.json`
- `apps/landing/package-lock.json`
- `apps/landing/vercel.json`
- `apps/landing/src/components/WebGLWrapper.tsx`
- `apps/landing/src/__tests__/WebGLWrapper.test.tsx`

**Estimated scope:** Medium (5 files)

---

### Task 14: Build 3D/shader hero, `About` & `Working Process` pages, `AC-07` verification, and final docs
**Description:** Add `@react-three/fiber` lazy-loaded 3D geometric/shader hero scene (`chunkSizeWarningLimit` + vendor chunk splitting), implement `Home`, `About`, and `Working Process` routes with accessible contrast/keyboard nav, verify `AC-07` in browser (with WebGL enabled + disabled), and finalize [README.md](../README.md) & [testing-and-evaluation.md](../docs/testing-and-evaluation.md).

**Acceptance criteria:**
- [ ] `Home`, `About`, and `Working Process` render cleanly on desktop/mobile viewports with keyboard-accessible navigation and `See Demo` CTA (`AC-07`).
- [ ] `README.md` documents verified setup, environment variables, architecture links, and exact test/evaluation evidence (`testing-and-evaluation.md`).
- [ ] All project-wide `CONSTRAINTS.md` gates pass (`>= 85%` landing coverage, `0` audit highs, `floor-guard` exit `0`).

**Verification:**
- [ ] Full check: `npm --prefix apps/landing run build && npm --prefix apps/landing exec tsc -- --noEmit && npm --prefix apps/landing run lint && npm --prefix apps/landing run test:cov && npm --prefix apps/landing audit --audit-level=high` + browser `AC-07` verification.

**Dependencies:** Task 13

**Files likely touched:**
- `apps/landing/src/components/HeroScene3D.tsx`
- `apps/landing/src/pages/HomePage.tsx`
- `apps/landing/src/pages/AboutProcessPages.tsx`
- `apps/landing/src/__tests__/LandingPages.test.tsx`
- `README.md`

**Estimated scope:** Medium (5 files)

---

### Checkpoint 4: Release Ready
- [ ] All `AC-01`–`AC-08` acceptance criteria verified with real command output; `CONSTRAINTS.md` gates 100% green; ready for `/review` and `/ship`.
