# Architecture Decision Records (ADRs)

> Status: Approved
> Requirements revision: 1.1
> Requirements source: [PRD.md](../PRD.md) and [SRS.md](../SRS.md)
> Change specification: none
> Design revision: D1
> Review date: 2026-11-28

## Decision index

| ID | Decision Title | Status | Design Rev | Primary Drivers |
|---|---|---|---|---|
| [ADR-001](./ADR-001-langgraph-neon-checkpoints.md) | LangGraph + Neon Postgres Checkpoints over Temporal or In-Memory Timers | Accepted | D1 | `FR-03`, `FR-04`, `NFR-06`, `CON-01` |
| [ADR-002](./ADR-002-three-unit-vercel-milestone-split.md) | Three-Unit Vercel Monorepo Split & Strict Milestone 2 Isolation | Accepted | D1 | `G-03`, `G-04`, `FR-11`, `NFR-05`, `CON-02` |
| [ADR-003](./ADR-003-neon-serverless-postgres.md) | Neon Serverless Postgres (`-pooler` + `NullPool`) with SQLite Test Parity | Accepted | D1 | `FR-10`, `FR-12`, `BR-04`, `NFR-06`, `CON-04` |
| [ADR-004](./ADR-004-cerebras-json-schema-mock-adapter.md) | Cerebras `gpt-oss-120b` Strict JSON Schema Adapter & Deterministic Mock Mode | Accepted | D1 | `FR-05`, `AI-01`–`AI-04`, `NFR-01`, `CON-01` |
| [ADR-005](./ADR-005-anonymous-rfq-capabilities.md) | Anonymous RFQ owner and vendor seat capabilities | Accepted for P0 security | D1 | `FR-04`, `SEC-01`–`SEC-05`, `NG-05` |
| [ADR-006](./ADR-006-durable-negotiation-execution.md) | Request-triggered negotiation recovery | Accepted for P0 recovery | D1 | `FR-03`, `FR-04`, `NFR-06`, `CON-01` |
| [ADR-007](./ADR-007-canonical-audit-stream.md) | Canonical snapshots and per-RFQ audit replay | Accepted for P0 contracts | D1 | `FR-03`, `FR-10`, `NFR-02`, `NFR-05` |
| [ADR-008](./ADR-008-commercial-comparison-and-decisions.md) | Commercial offer evidence and buyer decisions | Accepted for P0 comparison and decision | D1 | `FR-07`–`FR-10`, `BR-03`, `BR-04`, `AC-06` |

## ADR format: context, options, decision, consequences, status and evidence

All ADRs in `docs/decisions/` follow the standard headings below and are indexed in [HLD.md](../design/HLD.md):
- Metadata: `Status`, `Date`, `Design revision`, `Requirements revision`
- `## Context and drivers`
- `## Options considered` *(including simpler baseline)*
- `## Decision and rationale`
- `## Consequences and risks`
- `## Evidence and verification approach` *(verified sources and test criteria; no unverified benchmarks)*
- `## Reconsideration triggers`
- `## Related requirement IDs, docs and ADRs`
