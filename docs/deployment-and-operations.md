# Core App and API deployment and operations

**Scope:** This release candidate deploys `apps/api` and `apps/app` as separate Vercel projects, with the Neon PostgreSQL database selected in [ADR-003](decisions/ADR-003-neon-serverless-postgres.md). The Landing Showcase belongs to a later release. The steps below are prepared from the candidate's source and configuration. Hosted preview results must be recorded against the exact revision deployed.

## 1. Service connection

| Unit | Project root | Required connection |
| --- | --- | --- |
| API | `apps/api` | `DATABASE_URL` points to the chosen PostgreSQL branch. [vercel.json](../apps/api/vercel.json) configures `app/main.py` and the cleanup cron. |
| Core App | `apps/app` | Build with `npm run build` and output `dist`. `VITE_API_BASE_URL` is the public API **origin**, for example `https://api-preview.example.test`. The client adds `/api/v1`; do not include that path in the variable. [vercel.json](../apps/app/vercel.json) serves the SPA and does not proxy `/api`. |

The API must allow the App's exact origin in `ALLOWED_ORIGINS`, for example `https://app-preview.example.test`. Use the origin without a trailing slash or path. Preview hostnames can change between deployments; check the deployed App URL and the API allowlist together. The Vite development proxy in [vite.config.ts](../apps/app/vite.config.ts) only applies to local development. Set `VITE_API_BASE_URL` before building the hosted App, then rebuild after changing it.

## 2. Configuration and secrets

Set these on the **API project**, using environment variables for the intended preview or production environment:

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | Use `preview` for the preview project and `production` for a production release. |
| `DATABASE_URL` | Neon PostgreSQL connection string for the matching database branch. Use its pooled `-pooler` endpoint with `sslmode=require`. Do not point preview tests at production data. |
| `MODEL_MODE` | Set `mock` for the synthetic preview. Set `cerebras` only for an explicitly approved live-provider run with `CEREBRAS_API_KEY` present on the API project. |
| `ALLOWED_ORIGINS` | Comma-separated exact browser origins allowed to call the API. Include the deployed Core App origin. |
| `IP_HASH_SALT` | Independent random server-side secret for rate-limit identifiers. |
| `CRON_SECRET` | Independent server-side secret required by the configured cleanup cron endpoint. |

`RATE_LIMIT_IP_PER_HOUR` (default `20`), `DAILY_RUN_QUOTA` (default `100`), and `MAX_ROUNDS` (default `5`) can be set to the intended operational limits. For live inference, also set `CEREBRAS_BASE_URL` and `CEREBRAS_MODEL` as needed; the defaults are in [settings.py](../apps/api/app/settings.py). `LANGFUSE_*` and `SENTRY_DSN` are optional. In production, `MODEL_MODE=cerebras` without a key fails API startup; the preview should explicitly use `mock` if no live call is intended. The full key template is [`.env.example`](../.env.example).

Set `VITE_API_BASE_URL` on the **Core App project**. It is a public build value, so never put a secret in a `VITE_` variable. Keep the database URL, model key, cron secret, and salt on the API project only. Do not commit populated `.env` files or record secret values in preview evidence.

## 3. Build and release gates

Record the commit and clean-checkout status before building. Run the API test, type, lint and format checks; the App tests, coverage, typecheck, lint and production build; and dependency audits. Scan the reachable Git history, a clean checkout, the unignored source tree, the built App bundle, and deployment artifacts with redacted secret-scanner output (`--redact=100 --no-banner`). [CONSTRAINTS.md](../CONSTRAINTS.md) requires zero leaked secrets and redacted scanner output. Set `TEST_POSTGRES_URL` to an **authorized disposable PostgreSQL database** before running `uv run --no-sync pytest tests_postgres` from `apps/api`; its fixture truncates test tables.

The repository script `npm run check:floor` compares local edits against `HEAD`. Before merging a release branch, run `node scripts/floor-guard.mjs --base main` against the final revision. This first GitHub import is a clean snapshot of the tested Core App/API candidate, so all imported files are additions relative to GitHub's initial `main`. Subsequent changes are checked against the published `main` baseline. A local `HEAD` pass alone is not release clearance.

## 4. Database migrations and rollback

The current migration head is `005_request_ids` in [apps/api/alembic/versions](../apps/api/alembic/versions/). Before directing preview traffic to the API, create or choose a disposable Neon branch, verify its backup or restoration point, set `DATABASE_URL` **in the operator shell** to that branch, and run from `apps/api`:

```powershell
uv run --no-sync alembic current
uv run --no-sync alembic upgrade head
uv run --no-sync alembic current
```

Confirm the final command reports `005_request_ids (head)`. [Alembic's environment file](../apps/api/alembic/env.py) uses `DATABASE_URL` when the config has its default local SQLite URL; verify the selected database before running a migration. Do not run the PostgreSQL test suite against a live or shared database.

For an application rollback, restore the previous verified **compatible API and App deployments together**, then check `/api/v1/health` and one saved RFQ. A code rollback does not reverse a schema migration. If a schema downgrade is necessary, first verify data retention and compatibility against a restored database branch, then apply the tested downgrade to the intended target. Never use `alembic downgrade -1` as an automatic response to a failed preview.

## 5. Hosted preview checklist

Record the deployed revision, API URL, App URL, database branch identifier, migration revision, App build value name, API mode, time, and operator. Record environment variable **names and nonsecret modes only**, not values. Mark each item with its result and a redacted screenshot, request ID, or log reference as evidence.

- [ ] **API readiness:** `GET <API_ORIGIN>/api/v1/health` returns `200`, `status: "ok"`, `database: "ok"`, and `llmMode: "mock"` for the synthetic preview. `GET .../api/v1/demos` returns the six scenarios.
- [ ] **App/API connection:** Open the App preview. In browser Network tools, the App's `/api/v1` requests go to the configured API origin and succeed. Check the actual App origin against `ALLOWED_ORIGINS`; confirm there is no CORS failure or App-origin `/api/v1` 404.
- [ ] **Demo buyer path:** Save a demo draft, start or continue negotiation, observe committed events, and reach `PendingApproval` or the expected `NoDeal` result. Open Compare & Decide and verify an explicit buyer decision produces a saved receipt. Copy the buyer credential privately before reloading, then re-enter it to reopen the RFQ and confirm the result persists. Keep the credential out of screenshots and logs.
- [ ] **Custom buyer path:** Enter and save a custom RFQ. With the demo catalog request blocked or failing in browser Network tools, confirm that Custom RFQ is still usable. Do this on the disposable preview database.
- [ ] **Access and delivery:** An API request for a protected RFQ without a valid buyer capability returns `403`; the App's RFQ deep link prompts for the credential. A vendor seat cannot read buyer-only data. Confirm the Core App response includes its configured CSP, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` for HTML routes. Review browser console and API logs for errors without copying credentials into evidence.
- [ ] **Recovery and rollback:** Confirm saved progress can be continued on the same RFQ after an interrupted execution request. Identify the previous compatible App/API deployments and the tested database restoration point before release.

If any item fails, record the exact revision, failed step, expected and actual result, and relevant redacted request ID. Fix and repeat the affected path before release. This checklist is a procedure; unchecked items are not verified hosted results.

## 6. Operations

The API health endpoint checks database readiness and reports the effective model mode. Structured logs in [telemetry.py](../apps/api/app/telemetry.py) use request identifiers and omit capabilities and raw model replies. [vercel.json](../apps/api/vercel.json) schedules daily retention cleanup at `0 3 * * *`; its route requires `CRON_SECRET`. PostgreSQL checkpoints and durable RFQ records allow bounded continuation after an interrupted request, subject to the lease and attempt budgets in [ADR-006](decisions/ADR-006-durable-negotiation-execution.md). For incident recovery, preserve redacted request IDs and audit events, check health and database state, and use a verified database restoration point before considering a schema reversal.
