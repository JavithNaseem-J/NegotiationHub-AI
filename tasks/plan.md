# Implementation Plan: Multi-Agent AI Procurement & Negotiation Platform (V1)

- **Source spec:** [SPEC.md](../SPEC.md)
- **Requirements baseline:** [PRD.md](../docs/PRD.md) and [SRS.md](../docs/SRS.md) (`Requirements revision: 1.1`)
- **Design baseline:** [HLD.md](../docs/design/HLD.md), [LLD.md](../docs/design/LLD.md), [database-design.md](../docs/design/database-design.md), [API-contract.md](../docs/design/API-contract.md), [security-design.md](../docs/security-design.md), and ADRs in [docs/decisions/](../docs/decisions/README.md) (`Design revision: D1`)
- **Quality & agent contracts:** [CONSTRAINTS.md](../CONSTRAINTS.md), [AGENTS.md](../AGENTS.md)
- **Task list target:** [tasks/todo.md](./todo.md)

## Overview

Build an auditable, `$0` cloud-native multi-agent procurement negotiation platform in two strict milestones (`CON-02`). **Milestone 1** delivers the Python `FastAPI` + `LangGraph` + `Cerebras gpt-oss-120b` negotiation backend (`apps/api`) backed by Neon Serverless Postgres (with offline SQLite + `MockModelAdapter` parity) and the decoupled sleek 4-screen Core App (`apps/app`). **Milestone 2** begins strictly after Milestone 1 passes verification and delivers the 3D/animated public Landing Showcase (`apps/landing`) with `Home`, `About`, `Working Process`, graceful non-WebGL fallback, and `See Demo` redirect into `apps/app`.

## Architecture Decisions
- **`ADR-001`:** `LangGraph` (`StateGraph`, `Send` parallel branches, dedicated pure `interrupt()` pause nodes) + Neon Postgres checkpoints + persisted `turn_deadline_at` over Temporal or in-memory sleep timers.
- **`ADR-002`:** Three-unit Vercel monorepo split (`apps/app`, `apps/api`, `apps/landing`), building Milestone 1 completely before Milestone 2 (`CON-02`).
- **`ADR-003`:** Neon Serverless Postgres (`-pooler` + SQLAlchemy `NullPool` + `PostgresSaver`) with SQLite + optimistic `version` parity for offline tests.
- **`ADR-004`:** `ModelAdapter` seam wrapping Cerebras `gpt-oss-120b` (`AsyncOpenAI` strict `json_schema` only, zero `tools`, tight `max_completion_tokens`) + `$0` `MockModelAdapter` for deterministic CI tests.

## Task List

*(Detailed acceptance criteria, verification commands, dependencies, and `<= 5`-file scopes live in [tasks/todo.md](./todo.md).)*

### Milestone 1A: Foundation & 100%-Tested Safety Core
- [x] Task 1: Initialize Git, Python 3.12 `.venv` (`uv`), slim manifests, and env templates
- [x] Task 2: Add `scripts/floor-guard.mjs` and activate `CONSTRAINTS.md` quality gates
- [x] Task 3: Implement `GuardrailValidator` with 100% unit and adversarial coverage (`AC-02`)
- [x] Task 4: Implement `UtilityScorer` and preloaded demo fixtures with 100% coverage (`AC-01`, `AC-04`)

### Checkpoint 1: Foundation & Safety Core
- [x] `ruff`, `mypy`, `floor-guard`, and `100%` coverage on `GuardrailValidator` & `UtilityScorer` pass

### Milestone 1B: Persistence, AI Adapter & `LangGraph` Engine
- [x] Task 5: Implement SQLAlchemy models, Alembic migrations, `AuditRepository`, `Idempotency`, and `RateLimiter` (`ADR-003`, `AC-04`, `AC-08`)
- [x] Task 6: Implement `ModelAdapter` (`CerebrasAdapter` + `MockModelAdapter`) and `CheckpointerFactory` (`ADR-004`, `AI-01`–`AI-04`)
- [x] Task 7: Implement `NegotiationEngine` (`LangGraph` parallel rounds, pure `interrupt()` nodes, 3-min deadlines, `No Deal` clone) and run offline benchmark (`AC-03`, `AC-05`, `AC-06`)

### Checkpoint 2: Negotiation Engine & Benchmark
- [x] Offline `MockModelAdapter` + SQLite benchmark passes (`>= 90%` clean termination, `>= 5%` utility delta, `100%` guardrails & audit logs)

### Milestone 1C: `FastAPI` Backend, Sleek 4-Screen Core App & Milestone 1 Gate
- [x] Task 8: Build `FastAPI` core REST endpoints, schemas, CORS allowlist, and uniform error envelope (`AC-01`, `AC-04`, `AC-08`)
- [x] Task 9: Build `FastAPI` SSE stream (`/stream`), live vendor `/reply` + `/check-timeouts`, JSON logs, and `Langfuse`/`Sentry` hooks (`AC-03`, `AC-05`)
- [x] Task 10: Scaffold `apps/app` (React + Vite + TS + Tailwind CSS), typed API client, `/health` warmup banner, and Screen 1 (`1-Click Demo` & `5-Field RFQ`) (`AC-01`)
- [x] Task 11: Build `apps/app` Screens 2 & 3 (`Live SSE Feed` + `Compare & Approve` / `No Deal` recovery) with `vitest` tests (`AC-04`, `AC-05`)
- [ ] Task 12: Build `apps/app` Screen 4 (`Live Vendor Seat`), configure `apps/api/vercel.json` (`300s` + daily cleanup cron), and verify live Neon + Cerebras smoke run + `< 500 MB` bundle

### Checkpoint 3 (Milestone 1 Gate — Required Before Milestone 2)
- [ ] `AC-01`–`AC-06` and `AC-08` verified passing; `CONSTRAINTS.md` gates green; user signs off Milestone 1

### Milestone 2: Public 3D Landing Showcase (`apps/landing`)
- [ ] Task 13: Scaffold `apps/landing`, layout, `/health` warmup ping, `See Demo` redirect, and `WebGLWrapper` fallback (`FR-11`, `NFR-04`)
- [ ] Task 14: Add `@react-three/fiber` 3D/shader hero, `About` & `Working Process` pages, `AC-07` verification, and final `README.md` / evaluation docs

### Checkpoint 4: Release Ready
- [ ] All `AC-01`–`AC-08` met; all `CONSTRAINTS.md` external & suite gates pass; ready for `/review` and `/ship`

## Risks and Mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| Cerebras `gpt-oss-120b` `429` limits or `tools`+`response_format` error | High | Use `AsyncOpenAI` `response_format` strict `json_schema` only (zero `tools`), explicit `max_completion_tokens`, bounded backoff, and `$0` `MockModelAdapter` in CI (`ADR-004`) |
| Vercel Python `> 500 MB` bundle size or `300s` timeout | High | Ban `torch`/`pandas`/`numpy` (`CONSTRAINTS.md`), verify unzipped venv size in Tasks 1 & 12, advance Live Human turns in single ~1–2s `POST /reply` steps (`ADR-001`) |
| `gitleaks` missing on local Windows PATH | Medium | Verify `gitleaks` availability in Task 2; request explicit user approval before any installation or fallback setup |
| Scope creep into Milestone 2 3D shaders early | Medium | Hard Milestone 1 Gate (`Checkpoint 3`) enforced in `AGENTS.md` and `CON-02` |

## Open Questions
- Confirm user authorization to run **Task 1** (`git init`, `uv` `.venv`, and installing dev/test packages in `.venv`) before `/build` starts.
- Confirm whether `gitleaks` will be installed locally or run in GitHub CI if missing on Windows PATH during Task 2.
