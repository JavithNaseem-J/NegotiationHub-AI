# Implementation Plan

> Status: Approved for Task Execution (Pending Task 1 Setup Authorization)
> Requirements revision: 1.1 ([SPEC.md](../SPEC.md), [PRD.md](./PRD.md), [SRS.md](./SRS.md))
> Design revision: D1 ([HLD.md](./design/HLD.md), [LLD.md](./design/LLD.md), [database-design.md](./design/database-design.md), [API-contract.md](./design/API-contract.md), [security-design.md](./security-design.md))
> Constraints & Agent Rules: [CONSTRAINTS.md](../CONSTRAINTS.md), [AGENTS.md](../AGENTS.md)
> Canonical execution task list: [tasks/todo.md](../tasks/todo.md)

## Delivery scope and priorities

- **Milestone 1 (`Tasks 1–12`, P0/P1 Core Product):**
  - Python `FastAPI` + `LangGraph` + `Cerebras gpt-oss-120b` backend (`apps/api`) with `GuardrailValidator` & `UtilityScorer` (`100%` test coverage), Neon Postgres (`-pooler` + `NullPool`) + offline SQLite parity, `MockModelAdapter` (`$0` CI), REST + SSE endpoints, and rate/quota limiter.
  - Sleek 4-screen Core App (`apps/app`: React + Vite + TypeScript + Tailwind CSS) decoupled behind OpenAPI contracts ([frontend-design.md](./design/frontend-design.md)).
- **Milestone 2 (`Tasks 13–14`, P1 Portfolio Showcase — Strict Gate `CON-02`):**
  - Separate public Landing Showcase (`apps/landing`: React + Vite + `@react-three/fiber` + `Framer Motion`) with `Home`, `About`, `Working Process`, automatic `WebGLWrapper` 2D fallback, `/health` warmup ping, and `See Demo` redirect into `apps/app`.
  - **Gate rule:** Milestone 2 cannot begin until Milestone 1 passes `Checkpoint 3` (`AC-01`–`AC-06`, `AC-08`) and user sign-off.

## Backlog and requirement links

| Milestone / Task Group | PRD Capabilities | SRS & Design Traceability |
|---|---|---|
| **M1A (`Tasks 1–4`):** Setup, `floor-guard`, `GuardrailValidator`, `UtilityScorer`, Demo Fixtures | `CAP-01`, `CAP-04`, `CAP-05` | `FR-01`, `FR-05`–`FR-07`, `AI-02`, `BR-01`–`BR-03`, `CON-03`, `CON-04`, `AC-02`, `AC-04` |
| **M1B (`Tasks 5–7`):** Neon/SQLite DB, `ModelAdapter` (`Cerebras`/`Mock`), `LangGraph` Engine | `CAP-03`, `CAP-06`, `CAP-07` | `FR-03`, `FR-04`, `FR-09`, `FR-10`, `FR-12`, `AI-01`, `AI-03`, `AI-04`, `NFR-01`–`NFR-03`, `NFR-06`, `ADR-001`, `ADR-003`, `ADR-004`, `AC-03`, `AC-05`, `AC-06` |
| **M1C (`Tasks 8–12`):** `FastAPI` REST/SSE + `apps/app` 4 Screens + Vercel/Neon Smoke Gate | `CAP-02`, `CAP-08`, `CAP-09` | `FR-02`, `FR-08`, `NFR-04`, `NFR-05`, `SEC-01`–`SEC-05`, `CON-01`, `ADR-002`, `AC-01`, `AC-08` |
| **M2 (`Tasks 13–14`):** `apps/landing` (`Home`, `About`, `Process`, 3D + Fallback, `See Demo`) | `CAP-11` | `FR-11`, `NFR-04`, `NFR-05`, `CON-02`, `ADR-002`, `AC-07` |

## Task dependencies and milestones

- Bottom-up vertical sequence: `Task 1 -> Task 2 -> Task 3 -> Task 4` (**Checkpoint 1**) -> `Task 5 & Task 6` -> `Task 7` (**Checkpoint 2**) -> `Task 8 -> Task 9` & `Task 10` -> `Task 11 -> Task 12` (**Checkpoint 3: Milestone 1 Gate**) -> `Task 13 -> Task 14` (**Checkpoint 4: Release Ready**).
- Full per-task acceptance criteria, `<= 5`-file scopes, and verification commands are maintained in [tasks/plan.md](../tasks/plan.md) and [tasks/todo.md](../tasks/todo.md).

## Repository and environment approach

- **Monorepo Layout:**
  - `apps/api/` — Python `3.12` FastAPI + LangGraph service (`uv` + `.venv` + committed `uv.lock`; tests in `apps/api/tests/`).
  - `apps/app/` — Milestone 1 Core 4-Screen React SPA (`npm` + `package-lock.json`).
  - `apps/landing/` — Milestone 2 Public 3D Landing SPA (`npm` + `package-lock.json`).
  - `scripts/` — `floor-guard.mjs` quality gate script.
  - `docs/`, `tasks/`, `CONSTRAINTS.md`, `AGENTS.md`, `SPEC.md` — authoritative documentation and task state. *(Empty `init-project` placeholders `src/.gitkeep`, `tests/.gitkeep`, `deployment/.gitkeep` remain preserved or cleaned up only when explicitly reviewed.)*
- **Pre-Task-1 Status:** Local workstation already has `Python 3.12.10`, `uv 0.11.15`, `Node v24.5.0`, `npm 11.5.1`, `ruff 0.16.0`, and `pytest 8.4.2`. `.git`, `.venv`, lockfiles, and `mypy`/`pytest-cov`/`pip-audit`/`gitleaks` are NOT yet initialized/installed and await user authorization on Task 1.

## Agent responsibilities and review boundaries

- Follow [AGENTS.md](../AGENTS.md): read [CONSTRAINTS.md](../CONSTRAINTS.md) before writing code; apply **Ponytail Minimalism Ladder** (`YAGNI -> reuse -> stdlib -> platform -> installed dep -> smallest clear code`) and surgical debugging without sacrificing validation, security, or tests.
- Execute via `/build` one small `S`/`M` task at a time using **TDD (`RED -> GREEN -> REFACTOR`)**; do not skip checkpoints or advance into Milestone 2 before Milestone 1 sign-off.

## CI and quality gates

- Enforced per [CONSTRAINTS.md](../CONSTRAINTS.md) (`block` on failure; fast edit check `< 5s`; no time cap on full task-end checks):
  - **Floor (`floor-guard.mjs`):** `0` suppressions, stubs, skipped tests, weakened thresholds, or secrets.
  - **Safety Core (`GuardrailValidator`, `UtilityScorer`):** `100%` line coverage.
  - **All other changed code:** `>= 85%` coverage (`pytest-cov`, `vitest`), `0` `ruff`/`mypy`/`tsc`/`eslint` errors, `0` high/critical `pip-audit`/`npm audit` advisories, `0` leaked secrets (`gitleaks --redact`).
  - **Vercel Python Guard:** `.venv` runtime site-packages verified `< 500 MB` uncompressed (`Task 1` & `Task 12`).

## Definition of done

Every task in [tasks/todo.md](../tasks/todo.md) clears both its task-specific Acceptance Criteria and the standing Definition of Done:
1. Failing test written first (`RED`), minimum clear code passes (`GREEN`), refactored cleanly (`Ponytail`).
2. Zero regressions across existing unit/integration tests and linters/typecheckers.
3. Security boundaries validated (`SEC-01`–`SEC-05`); no secrets, stubs, or suppression comments added.
4. All [CONSTRAINTS.md](../CONSTRAINTS.md) checks pass; [testing-and-evaluation.md](./testing-and-evaluation.md) updated at checkpoints with exact observed results.

## Progress, risks and changes

- **2026-11-28:** Initialized implementation plan (`14` small vertical tasks across Milestone 1 and Milestone 2, `rev 1.1` / `D1`). Zero code or dependencies installed yet; awaiting user go-ahead to begin Task 1 under `/build`.
- **Key execution risks:** Cerebras `429` free-tier saturation (mitigated by `$0` `MockModelAdapter` for CI), Vercel 500 MB Python bundle limit (mitigated by slim dependency policy), and local `gitleaks` availability on Windows (verified in Task 2).
