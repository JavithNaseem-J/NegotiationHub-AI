# NegotiationHub AI

NegotiationHub AI is an agentic procurement sandbox for comparing supplier offers across price, delivery time, and payment terms. A buyer sets the rules, LangGraph coordinates separate supplier negotiations, and Cerebras generates structured offers and counteroffers. The application checks and ranks eligible offers. The buyer makes the final award decision.

[Live](https://negotiationhub-ai.vercel.app/)

## Negotiation walkthrough

1. Start with a preset or create a request for quotes (RFQ). Set a budget ceiling, delivery limit, allowed payment terms, and scoring weights.
2. Start the negotiation and follow supplier progress as the application streams committed events. Each supplier has up to five rounds. A buyer can invite a person to participate through a private vendor seat.
3. Compare eligible offers, including their opening and final terms when both are available. Approve the recommendation, choose another eligible offer, or reject all offers.

The built-in scenarios use synthetic supplier personas. A run can end without an award when no offer qualifies.

## Architecture

```mermaid
flowchart TD
    Landing["React landing showcase"] -->|Opens the demo| Core["React Core App"]
    Core -->|RFQs, vendor replies, and decisions| API["FastAPI"]
    API -->|Committed events via SSE| Core
    API -->|Starts or continues a run| Engine["LangGraph supplier threads"]
    Engine -->|Structured AI turns| Cerebras["Cerebras"]
    Engine -->|Offer validation and ranking| Policy["Deterministic commercial policy"]
    API -->|Reads and writes RFQs and audit records| DB["Neon Cloud PostgreSQL"]
    Engine -->|Records negotiation turns| DB
    Engine -->|Saves and resumes graph state| Checkpoints["LangGraph PostgreSQL checkpoints"]
```

**Neon PostgreSQL** backs application persistence and LangGraph checkpoints across hosted deployments and database-backed local tests/benchmarks (`TEST_POSTGRES_URL` targets a separate disposable Neon database). The API uses Neon's pooled endpoint with SQLAlchemy `NullPool` for application queries and a bounded `psycopg_pool` for `AsyncPostgresSaver`. See the [database engine](apps/api/app/db/models.py) and [checkpointer factory](apps/api/app/ai/checkpointer.py).

## AI design and guardrails

| Decision | Implementation |
| --- | --- |
| Coordinate suppliers independently | LangGraph fans out one thread per supplier with `Send` and uses interrupts for human vendor turns and buyer approval. [Graph](apps/api/app/engine/graph.py) |
| Constrain LLM output | Cerebras is the runtime inference provider. The adapter requests strict JSON Schema output from a configurable model, `gpt-oss-120b` by default. It bounds retries and limits concurrent model calls per event loop. [Adapter](apps/api/app/ai/adapter.py) |
| Enforce commercial rules in code | Deterministic checks enforce price, delivery, and payment limits before an offer is eligible. The scorer ranks eligible offers on a 0–100 utility scale using buyer weights. [Guardrails](apps/api/app/domain/guardrails.py) · [Scoring](apps/api/app/domain/scoring.py) |
| Ground comparison in recorded offers | The comparison view uses stored rounds and scored offers. The final decision is a separate buyer action. [Comparison](apps/api/app/engine/comparison.py) · [Decision page](apps/app/src/pages/CompareDecidePage.tsx) |

## Reliability and access

- **Resume bounded work.** Execution leases coordinate continuation requests. PostgreSQL checkpoints support resuming interrupted graph work. [Engine](apps/api/app/engine/graph.py) · [Checkpointer](apps/api/app/ai/checkpointer.py)
- **Replay committed progress.** The Core App reads server-sent events (SSE) and reconnects using a per-RFQ cursor. Execution and observation use separate API endpoints. [Stream API](apps/api/app/api/routes_stream.py) · [Stream client](apps/app/src/api/auditStream.ts)
- **Scope access and writes.** Buyer and vendor capabilities authorize different views. Idempotency keys support safe retries for selected writes, and version checks guard concurrent decisions. [API authorization](apps/api/app/api/dependencies.py) · [Vendor routes](apps/api/app/api/routes_vendor.py) · [Decision route](apps/api/app/api/routes_rfqs.py)

## Evaluation and verification

Local verification on **December 16, 2026** covered the following suites. Workflow tests use scripted provider responses and consume no Cerebras quota.

| Local suite | Tests passed |
| --- | ---: |
| API, including guardrails, scoring, and workflow | 167 |
| Buyer Core App | 87 |
| Landing showcase | 35 |

Both frontend production builds also passed locally. The test suites and benchmark runner are kept in local development folders outside the published source tree.

**Recorded Neon staging check on December 14, 2026.** Alembic migrated the staging database through `005_request_ids`. The hosted staging API passed its database health check, then created and read a draft RFQ. A SQL query confirmed that the draft was stored in Neon. The check stopped at draft persistence. For the current revision, the full hosted negotiation and SSE flow and the PostgreSQL integration suite remain unverified.

**Benchmark design.** A rule-based buyer provides a baseline for a Cerebras buyer on the same synthetic RFQ. Suppliers use Cerebras in both arms, so their responses can vary between runs. The scorecard checks eligibility, ranking, approval, audit replay, and the round limit. It compares unit price and utility when both arms produce an eligible offer. Earlier benchmark results used a different supplier setup. The revised benchmark has no verified live result yet.

## Run locally

Use **Python 3.12** with `uv`, **Node.js 22.12 or newer** with npm, and a Cerebras API key. The commands below use PowerShell.

1. From the repository root, install the dependencies and create the local API configuration.

   ```powershell
   uv sync --project apps/api --locked
   npm --prefix apps/app ci
   npm --prefix apps/landing ci
   if (-not (Test-Path -LiteralPath apps/api/.env)) {
       Copy-Item .env.example apps/api/.env
   }
   ```

2. Set `DATABASE_URL` (your Neon Cloud `-pooler` connection string) and `CEREBRAS_API_KEY` in `apps/api/.env` (see [the example](.env.example)), keeping credentials out of git and logs. Set `TEST_POSTGRES_URL` only in your test environment pointing to a separate disposable Neon database. Run the migration and start the API from the repository root.

   ```powershell
   Set-Location apps/api
   uv run --no-sync alembic upgrade head
   uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.main:selector_loop_factory
   ```

3. In a second terminal at the repository root, start the Core App. Open `http://localhost:5173` and choose a demo RFQ.

   ```powershell
   npm --prefix apps/app run dev
   ```

4. To run the landing showcase, use another terminal at the repository root. Open `http://localhost:5174`.

   ```powershell
   $env:VITE_DEMO_APP_URL = 'http://localhost:5173'
   npm --prefix apps/landing run dev -- --port 5174
   ```

Check `http://127.0.0.1:8000/api/v1/health` for DB readiness and `llmMode: "cerebras"`. A negotiation request verifies provider connectivity. Store credentials only in the API environment or its ignored local `.env` file.

### Build checks

```powershell
npm --prefix apps/app run typecheck
npm --prefix apps/app run build
npm --prefix apps/landing run build
```

## Project status and source guide

| Unit | Source |
| --- | --- |
| FastAPI service | [`apps/api`](apps/api) contains the negotiation engine, adapters, API routes, and Alembic migrations. |
| Buyer and vendor workspaces | [`apps/app`](apps/app) contains RFQ setup, live progress, offer comparison, and the vendor seat. |
| Landing showcase | [`apps/landing`](apps/landing) contains the product overview and demo entry point. |

The repository configures three separate Vercel roots. Set `VITE_API_BASE_URL` for the Core App and `VITE_DEMO_APP_URL` for the landing site. Set `DATABASE_URL` on the API deployment to the target Neon database's pooled connection string and keep it server-side. Before routing traffic, apply the Alembic migrations to that database using its direct connection in the migration shell. Hosted inference on this revision and the revised live benchmark remain unverified.

## License and attribution

[MIT License](LICENSE). See the [Core App notices](apps/app/public/third-party-licenses.txt) and [landing asset notes](apps/landing/README.md) for third-party assets and attribution.
