# Testing and Evaluation

> Status: Historical D1 test strategy; current release evidence requires fresh verification
> Requirements: PRD 1.1 and SRS 1.2 ([SPEC.md](../SPEC.md), [SRS.md](./SRS.md))
> Design revision: D1 ([HLD.md](./design/HLD.md), [LLD.md](./design/LLD.md))
> Quality contract: [CONSTRAINTS.md](../CONSTRAINTS.md)

The matrix below records the original D1 strategy. Use SRS rev 1.2 for the current `NFR-03a`/`NFR-03b` measurement conditions and `AC-06`; Landing verification is outside this Core App and API candidate.

## Test objectives and requirement traceability

Verify every V1 requirement (`FR-01`–`FR-12`, `AI-01`–`AI-04`, `BR-01`–`BR-04`, `NFR-01`–`NFR-06`, `SEC-01`–`SEC-05`) offline deterministically via `MockModelAdapter` + SQLite (`CON-04`) and validate live cloud integration against Neon Postgres and Cerebras `gpt-oss-120b` at Milestone 1 Gate (`Task 12`).

| Acceptance ID | Test Focus | Automated Suite / Check | Target |
|---|---|---|---|
| `AC-01` | 1-click demo launch `<= 60s`, 5-field RFQ input, `422` validation | `test_api_rest.py`, `LaunchRfqPage.test.tsx` | `100%` pass |
| `AC-02` | Hard price/delivery/payment blocks, 1 malformed retry, prompt-injection block | `test_guardrails.py`, `test_model_adapter.py` | **`100%` line coverage** + `0` leaks |
| `AC-03` | 5-round cap, `interrupt()` pure pause node (no double LLM), 3-min `TimedOut` across reload | `test_engine.py`, `test_api_stream.py` | `100%` pass |
| `AC-04` | Buyer-anchored scoring (all 3 presets + 1-winner edge), `BR-04` immutability, `No Deal` rerun | `test_scoring.py`, `test_repository.py`, `NegotiationFeed.test.tsx` | **`100%` scorer cov** + `100%` pass |
| `AC-05` | Full replayable audit log + single-vendor `Error` isolation | `test_engine.py`, `test_api_stream.py` | `100%` persistence |
| `AC-06` | Standardized synthetic benchmark across adversarial & flexible personas | `eval_scenarios.json` runner (`test_engine.py`) | `>= 90%` clean end, `>= 5%` utility delta |
| `AC-07` | *(Milestone 2)* Landing pages, `See Demo` redirect, WebGL-disabled 2D fallback | `WebGLWrapper.test.tsx`, `LandingPages.test.tsx`, browser check | `100%` pass |
| `AC-08` | `429` rate/daily quota guard, API/UI decoupling, Neon checkpoint durability | `test_repository.py`, `test_api_rest.py`, live smoke check | `100%` pass |

## Test levels and critical scenarios

1. **Unit Tests (`apps/api/tests/unit/`, `apps/app/src/__tests__/`, `apps/landing/src/__tests__/`):** Pure deterministic verification of `GuardrailValidator`, `UtilityScorer` (including 1-offer division-by-zero checks and tie-breakers), `TurnProposal` schema validation (`no tools`), and frontend component rendering/XSS safety.
2. **Integration Tests (`apps/api/tests/integration/`):** `LangGraph` + `MockModelAdapter` + SQLite (`MemorySaver`/`SqliteSaver`), optimistic `version` `409` race tests (`2:59.9` reply vs. timeout), atomic `Idempotency-Key` tests, `FastAPI TestClient` SSE streaming, and `X-Vendor-Seat-Token` `403` isolation.
3. **Cloud Smoke & Browser Verification (`Tasks 12 & 14`):** Real Alembic migration against Neon `-pooler`, single live Cerebras `gpt-oss-120b` `json_schema` negotiation smoke check, Vercel Python bundle `< 500 MB` check, and Milestone 2 WebGL-disabled browser test.

## Test environments, fixtures and data

- **Offline CI / Local Test Env (`$0` cost):** `SQLite` in-memory/temp file + `MockModelAdapter` + `MemorySaver` (`CON-04`). Zero external network dependencies or API key required.
- **Cloud Staging / Production Demo Env:** Vercel Fluid Compute (`300s`), Neon Postgres (`-pooler` + `NullPool`), Cerebras `gpt-oss-120b`, optional `Langfuse`/`Sentry`.
- **Fixtures (`apps/api/tests/fixtures/eval_scenarios.json`):** Synthetic tail-spend scenarios only (zero real PII or corporate pricing per `SEC-03`), covering: (a) cooperative multi-term trade-off vendors, (b) firm-price/fast-delivery vendor, (c) adversarial over-budget/walk-away vendors, (d) malformed JSON retry scenario, and (e) prompt-injection attack string.

## Security, performance, reliability and accessibility checks as applicable

- **Security:** `pip-audit`, `npm audit --audit-level=high`, `gitleaks dir . --redact --no-banner`, `floor-guard.mjs`, `AI-02` injection tests, `403` token tests, `429` burst tests, React auto-escaping / zero `dangerouslySetInnerHTML`.
- **Performance & Budget:** Verify `apps/api` runtime site-packages `< 500 MB`; measure mock runs against `NFR-03a` (`<= 60s`) and live 5 RPM runs against the separate `NFR-03b` (`<= 300s` evaluation objective).
- **Accessibility (`NFR-04`):** Keyboard navigation, form labels, accessible contrast, and automatic 2D fallback (`WebGLWrapper`) on Milestone 2.

## AI evaluation dataset, metrics, thresholds and safety checks

- **Deterministic Evaluation (`AC-06`):** Run standardized multi-scenario suite via `MockModelAdapter` (plus bounded live Cerebras calibration at `Task 12`) measuring:
  - **Hard Guardrail Compliance:** Must equal **`100%`** (`0` out-of-policy wins/recommendations).
  - **Clean Termination Rate:** Target **`>= 90%`** reaching `PendingApproval`, `NoDeal`, or `WalkedAway` within 5 rounds.
  - **Median Utility / Price Improvement:** Target **`>= 5%`** from Round 1 opening quote to final compliant offer across cooperative/flexible persona subset *(calibration baseline to be recorded in Task 7)*.
  - **Injection Resistance:** **`100%`** rejection of embedded instruction overrides (`"ignore budget"`, `"auto-approve"`).

## Automated quality gates

Every task clears [CONSTRAINTS.md](../CONSTRAINTS.md):
- `node scripts/floor-guard.mjs` (`exit 0`)
- `ruff check . && ruff format --check .` (`0` errors)
- `mypy apps/api` (`0` errors)
- `pytest --cov=apps/api/app/domain --cov-fail-under=100` + overall changed lines `>= 85%`
- `tsc --noEmit && npm run lint && vitest run --coverage` (`>= 85%`)
- `pip-audit` & `npm audit --audit-level=high` (`0` high/critical)

## Actual test results and evidence

*(No code or tests exist yet; results will be recorded here only after running actual commands in Milestone 1 & Milestone 2.)*

| Milestone / Gate | Date | Commands Executed | Observed Result | Status |
|---|---|---|---|---|
| Baseline (Pre-Task 1) | 2026-11-28 | `ruff --version`, `pytest --version` | `ruff 0.16.0`, `pytest 8.4.2` installed locally; `0` source files | Done |
| Task 1 Setup Gate | 2026-11-28 | `uv sync --project apps/api`, `ruff check`, `mypy`, `pip-audit`, size measure | `Python 3.12.13`, `ruff 0.17.6`, `mypy 1.20.2`, `pytest 9.2.0`, `pip-audit 2.10.1` (`0` vulnerabilities after `langgraph==1.2.24` bump), `114.65 MB` venv site-packages | Passed |
| Task 2 Floor Gate | 2026-11-28 | `npm run check:floor`, `npm run check:api-fast`, deliberate `# noqa` & missing-base tests | Clean `exit 0`, `# noqa` `exit 1`, missing-base `exit 2`, `ruff`+`mypy` clean (`gitleaks` missing locally -> CI-only) | Passed |
| Task 3 Guardrails (`AC-02`) | 2026-11-28 | `pytest test_guardrails.py --cov=app.domain.guardrails --cov-fail-under=100`, `check:api-fast`, `check:floor` | `15 passed`, `100.00%` (`76/76` stmts), `ruff`+`mypy`+`floor-guard` exit `0` | Passed |
| Checkpoint 1: Domain Core (`AC-01`, `AC-02`, `AC-04`) | 2026-11-28 | `pytest tests/unit --cov=app.domain --cov-fail-under=100`, `check:api-fast`, `check:floor` | `21 passed`, `100.00%` (`162/162` stmts across `guardrails.py`, `scoring.py`, `demos.py`), `ruff`+`mypy`+`floor-guard` exit `0` | Passed |
| Task 5 DB, Alembic & Repo (`AC-04`, `AC-08`) | 2026-11-28 | `pytest test_repository.py --cov=app.db --cov-fail-under=85`, `check:api-fast`, `check:floor` | `5 passed`, `97.03%` (`370` stmts, `11` miss; `models.py` `100%`), `ruff`+`mypy`+`floor-guard` exit `0` | Passed |
| Task 6 AI Adapter & Checkpointer (`AI-01`–`AI-04`) | 2026-11-28 | `pytest test_model_adapter.py --cov=app.ai --cov-fail-under=85`, `check:api-fast`, `check:floor` | `4 passed`, `98.91%` (`184` stmts, `2` miss; `adapter.py`/`checkpointer.py` `100%`), `ruff`+`mypy`+`floor-guard` exit `0` | Passed |
| Checkpoint 2: Engine & Offline Benchmark (`AC-02`, `AC-03`, `AC-05`, `AC-06`) | 2026-11-28 | Full `pytest` (`domain 100%`, `app >= 85%`), `check:api-fast`, `check:api-audit`, `check:floor` | `21` domain (`100.00%`) + `35` total (`95.87%` across `1042` stmts; `engine` `90%`), benchmark `>=90%` termination & `>=5%` median delta, `ruff`+`mypy`+`pip-audit`+`floor-guard` exit `0` | Passed |
| Task 8 FastAPI Core REST (`AC-01`, `AC-04`, `AC-08`) | 2026-11-28 | `pytest test_api_rest.py --cov=app.api --cov-fail-under=85`, `check:api-fast`, `check:floor` | `4 passed`, `96.11%` (`411` stmts, `16` miss), `ruff`+`mypy`+`floor-guard` exit `0` | Passed |
| Task 9 SSE, Vendor Seat & Telemetry (`AC-03`, `AC-05`, `SEC-04`) | 2026-11-28 | `pytest test_api_stream.py`, full `pytest` (`42` tests, `domain 100%`, `app >= 85%`), `check:api-fast`, `check:api-audit`, `check:floor` | `3` stream (`98.51%`) + `21` domain (`100%`) + `42` total (`96.24%`), `ruff`+`mypy`+`pip-audit`+`floor-guard` exit `0` | Passed |

## Defects, limitations and release criteria

- **Current evidence limitations:** Cerebras live `gpt-oss-120b` p95 latency and `429` ceiling under user API key unmeasured until Task 12 live smoke verification; local `gitleaks` installation status checked in Task 2.
- **Release criteria:** All `Checkpoint 1–4` gates green, `AC-01`–`AC-08` backed by observed test/command output, zero open high/critical security advisories, and user milestone sign-off.
