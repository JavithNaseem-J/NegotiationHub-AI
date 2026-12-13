# NegotiationHub AI: Core App and API

This repository contains the buyer Core App (`apps/app`) and FastAPI negotiation service (`apps/api`). Buyers can create a demo or custom RFQ, observe bounded supplier negotiations, compare eligible offers, and make the final decision. Mock inference uses synthetic suppliers; live Cerebras inference is an explicit API setting. The Landing Showcase is not in this repository revision.

For Vercel, connect the same Git repository to two projects with Root Directory set to `apps/api` and `apps/app` respectively. Keep server secrets in the API project's environment settings; set `VITE_API_BASE_URL` to the API origin in the App project. Before serving a PostgreSQL branch, run the Alembic migrations against that branch and verify the API health endpoint. Test the App-to-API browser flow on Preview before promoting it.

## Local run

Use Python 3.12 with `uv`, and Node.js with `npm`. From the repository root:

```powershell
if (-not (Test-Path -LiteralPath apps/api/.env)) { Copy-Item .env.example apps/api/.env }
uv sync --project apps/api --locked
npm --prefix apps/app ci
Push-Location apps/api
uv run --no-sync alembic upgrade head
uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.main:selector_loop_factory
```

In a second terminal from the repository root:

```powershell
npm --prefix apps/app run dev
```

The example API settings use SQLite and `MODEL_MODE=mock`. The App opens at `http://localhost:5173`; its Vite development proxy sends `/api` to `http://localhost:8000`. The API health endpoint is `http://localhost:8000/api/v1/health`. Keep real credentials only in ignored local environment files or the hosting provider's server-side settings.

## Checks

```powershell
npm run check:api-fast
npm --prefix apps/app run test:cov
npm --prefix apps/app run typecheck
npm --prefix apps/app run lint
npm --prefix apps/app run build
Push-Location apps/api
uv run --no-sync pytest tests
Pop-Location
npm run check:floor
```

The API's PostgreSQL integration suite requires an authorized disposable database. Its fixture clears tables. Do not run it against production data. `npm run check:floor` checks local edits against `HEAD`; compare a release branch with `main` before merging.
