# Spec: Autonomous Tail-Spend Procurement & Negotiation Platform — V1

Spec adapter: PRD-SRS
Status: approved
Requirements revision: SRS 1.2 (PRD 1.1)

## Objective
Read [PRD](docs/PRD.md) rev 1.1 and [SRS](docs/SRS.md) rev 1.2 in full before system design, planning, or implementation. The SRS records the bounded amendments to the original 1.1 baseline (upstream overview: [product-overview.md](docs/product-overview.md)); this file is only a compatibility index. Requirements approval does not approve architecture, technology selection, or implementation.

## Success Criteria
Use the exact SRS acceptance criteria (`AC-01` through `AC-08`) and requirement IDs (`FR-01`–`FR-12`, `AI-01`–`AI-04`, `BR-01`–`BR-04`, `NFR-01`, `NFR-02`, `NFR-03a`, `NFR-03b`, `NFR-04`–`NFR-06`, `CON-01`–`CON-04`). No additional scope is authorized beyond V1 (`Milestone 1: Core Negotiation App`; `Milestone 2: 3D Landing Showcase`, built strictly after `Milestone 1` verification).

## Boundaries
Always: resolve links, confirm approved PRD 1.1 and SRS 1.2 with its bounded amendment history, preserve exclusions (`NG-01`–`NG-05`, `CAP-10`) and traceability; confirm saved baseline in a separate turn; review approved design and plan before build.
Ask first: new requirements, security-sensitive changes, scope changes, conflicting/stale documents, plan regeneration, any production/irreversible action.
Never: treat drafts as approved; invent requirements or technical choices; bypass phase approval or project safety policy.

## Tech Stack / Commands / Project Structure / Code Style / Testing Strategy
Deferred to separately approved system design (`/design` -> `docs/design/`, `docs/security-design.md`, `docs/decisions/`) and engineering setup (`/constraints`, `planning-and-task-breakdown`, `docs/testing-and-evaluation.md`). Read the relevant approved design and implementation/testing documents before execution. Do not invent missing commands or code conventions. Stop if required information is unavailable.

## Out of Scope (Deferred)
See [PRD exclusions](docs/PRD.md#mvp-scope-and-exclusions) (`NG-01`–`NG-05`, `CAP-10` V2 backlog) and [SRS system boundary](docs/SRS.md#purpose-scope-and-system-boundary).
