# NegotiationHub AI

This repository contains the production source for the FastAPI negotiation service (`apps/api`), buyer Core App (`apps/app`), and Landing Showcase (`apps/landing`). Buyers can create a demo or custom RFQ, observe bounded supplier negotiations, compare eligible offers, and make the final decision. Mock inference uses synthetic suppliers; live Cerebras inference is an explicit API setting.

For Vercel, deploy the repository as three separate projects with Root Directory set to `apps/api`, `apps/app`, and `apps/landing` respectively. Keep server secrets in the API project's environment settings; set `VITE_API_BASE_URL` in `apps/app` and `VITE_DEMO_APP_URL` in `apps/landing`. Before serving a PostgreSQL branch, run the Alembic migrations against that branch and verify `/api/v1/health`.

## Local run

Use Python 3.12 with `uv`, and Node.js with `npm`. From the repository root:

```powershell
if (-not (Test-Path -LiteralPath apps/api/.env)) { Copy-Item .env.example apps/api/.env }
uv sync --project apps/api --locked
npm --prefix apps/app ci
npm --prefix apps/landing ci
Push-Location apps/api
uv run --no-sync alembic upgrade head
uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.main:selector_loop_factory
```

In separate terminals from the repository root:

```powershell
npm --prefix apps/app run dev
npm --prefix apps/landing run dev -- --port 5174
```

The example API settings use SQLite and `MODEL_MODE=mock`. The App opens at `http://localhost:5173` (proxying `/api` to `http://localhost:8000`), and the Landing Showcase opens at `http://localhost:5174`. The API health endpoint is `http://localhost:8000/api/v1/health`. Keep real credentials only in ignored local environment files or the hosting provider's server-side settings.

## Production build checks

```powershell
npm --prefix apps/app run typecheck
npm --prefix apps/app run build
npm --prefix apps/landing run build
```
