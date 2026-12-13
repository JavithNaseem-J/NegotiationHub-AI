# Constraints

> Status: Approved for Engineering Setup
> Last reviewed: 2026-11-28
> Upstream baseline: [SPEC.md](./SPEC.md) (`Requirements rev 1.1`), [HLD.md](./docs/design/HLD.md) (`Design rev D1`)

## Floor (always enforced, no setup required)

- No new suppression comments: `@ts-ignore`, `@ts-nocheck`, `eslint-disable`, `biome-ignore`, `# noqa`, `# type: ignore`, `istanbul ignore`, `nosemgrep`, `gitleaks:allow`, `Stryker disable`
- No unimplemented stubs: `throw new Error("Not implemented")`, `raise NotImplementedError`, empty `except:` / `catch {}`, or `TODO` placeholders in shipped paths
- No skipped or deleted tests (`@pytest.mark.skip`, `.skip`, `.todo`, `xit`, `xdescribe`) and no assertions stripped out of existing tests
- No secrets, API keys, or credentials in source files, logs, or audit tables (`--redact` required on any secret-scanner output)
- This file (`CONSTRAINTS.md`) does not get weakened or edited down in the same task as a failing check

## Environment & Virtual Environment Hygiene

- **Python virtual environment:** Use a project-local `.venv` managed by `uv` (`Python 3.12.x` matching Vercel runtime) and a committed `uv.lock`; never install project dependencies into global/system Python.
- **Node lockfile:** Commit `package-lock.json` (or `pnpm-lock.yaml`) at each frontend boundary (`apps/app`, `apps/landing`); no mixed competing lockfiles.
- **Vercel Python bundle ceiling (`ADR-002` / `CON-01`):** Keep `apps/api` runtime dependencies slim (`< 500 MB` unzipped); heavy ML/data libraries (`torch`, `pandas`, `numpy`) are forbidden in `apps/api` runtime dependencies.
- **Secrets & `.env` hygiene:** `.env*` files containing real credentials must stay listed in `.gitignore`; commit `.env.example` with empty placeholder keys only.

## Enforced with numbers

*(Policy: **Block** on every failure — never downgrade failing checks to warnings. Fast edit-loop checks stay `< 5 seconds`; thorough task-end and CI checks have **no time restriction** per owner preference.)*

### Active Locally Today *(tools verified installed on workstation)*
| Dimension | Rule | Checked by | Runs at | Status |
|---|---|---|---|---|
| Python Lint & Format | `0` lint or formatting errors | `ruff check . && ruff format --check .` | every edit (`< 5s`) & CI | **Installed (`ruff`)** |
| Python Test Suite | `100%` of tests pass (`0` failures) | `pytest` | task end & CI | **Installed (`pytest`)** |

### Pending Task 1 Setup *(activated when `.git`, `.venv`, `pyproject.toml`, and `package.json` are initialized)*
| Dimension | Rule | Checked by | Runs at | Status |
|---|---|---|---|---|
| Safety & Scoring Core Coverage | `== 100%` line coverage on `GuardrailValidator` & `UtilityScorer` (`NFR-01`) | `uv run --project apps/api pytest --cov=apps/api/app/domain --cov-fail-under=100` | task end & CI | **Pending Task 1 (`pytest-cov`)** |
| Changed Lines Coverage | `>= 85%` coverage on all other new/changed lines *(rationale: thorough testing without busywork tests on UI/glue boilerplate)* | `uv run --project apps/api pytest --cov --cov-report=lcov` & `vitest run --coverage` | task end & CI | **Pending Task 1 (`pytest-cov`, `vitest`)** |
| Python Static Types | `0` type errors | `uv run --project apps/api mypy apps/api` | every edit / task end & CI | **Pending Task 1 (`mypy`)** |
| TypeScript Types & Lint | `0` type or lint errors | `tsc --noEmit && npm run lint` | every edit / task end & CI | **Pending Task 1 (`tsc`, `eslint`)** |
| Secrets Scan | `0` leaked secrets in source or diff | `gitleaks dir . --redact --no-banner` | every edit & CI | **Pending Task 1 (`gitleaks`)** |
| Dependency Vulnerabilities *(external check)* | `0` reachable high or critical advisories | `uv run --project apps/api pip-audit` & `npm audit --audit-level=high` | task end & CI | **Pending Task 1 (`pip-audit`, `npm`)** |
| Diff Floor Guard | `0` floor violations (exit `0`; exit `2` fails closed) | `node scripts/floor-guard.mjs` | every edit & CI | **Pending Task 1 (`.git` init + script)** |

*(Optional Milestone 2 addition when `apps/app` / `apps/landing` preview URL is live: `axe` accessibility check targeting `0` critical/serious WCAG violations per `NFR-04`.)*

## Measured, not yet enforced

*(Greenfield repository — `0` source files exist as of 2026-11-28. Record actual baseline measurements here as Milestone 1 builds.)*

| Metric | Today | Direction |
|---|---|---|
| `apps/api` unzipped bundle size | `114.65 MB (incl. dev tools)` | must stay `< 500 MB` |
| Overall test coverage | `TBD (Task 1)` | must not fall (`>= 85%`) |

## Exceptions

| ID | Rule | Path | Reason | Owner | Expires |
|---|---|---|---|---|---|
| *(none)* | — | — | — | — | — |

*(Any temporary exception requires an explicit owner, tracked reason, and expiry `<= 90 days`.)*
