# ADR-007 — Canonical buyer snapshots and audit stream

**Status:** Accepted for the bounded P0 contract slice
**Date:** 2026-12-01
**Baseline:** Requirements 1.1, design D1

## Context and drivers

The earlier stream emitted several frames for one audit ID. A connection that dropped between those frames could resume beyond an incomplete update. PostgreSQL can also allocate global sequence values in a different order from commit visibility. Buyer hydration must describe one committed view so the browser can safely resume from its cursor.

## Decision

- Keep the durable audit ID and add a per-RFQ cursor. Allocate each new cursor by updating the RFQ row in the same transaction as the audit and associated changes. The lock stays held through commit. Thread writes that publish an event follow the same RFQ-first lock order. Both the counter and audit roll back on failure.
- Read a standalone RFQ projection from one snapshot. PostgreSQL uses a repeatable-read transaction. SQLite explicitly begins the read transaction before its first query. Write paths that return an in-transaction projection already hold the RFQ row.
- Use one `audit` frame per record, with a discriminated envelope shared with the buyer snapshot. A transport-only delivery flag distinguishes replay from observed live activity. Comments provide heartbeats without assigning an ID. Unknown historical records retain their identity and position through a typed legacy marker.
- Scope resume IDs to the RFQ and version their syntax. A bad, future, or pre-upgrade cursor yields a typed error. Rehydrate to obtain the new cursor. Buyer bearer authorization and observation-only SSE follow [ADR-005](ADR-005-anonymous-rfq-capabilities.md) and [ADR-006](ADR-006-durable-negotiation-execution.md).

## Migration and alternatives

Preserve existing audit IDs and payloads. During migration 004, stop old API writers, backfill each RFQ's history in ascending legacy ID order, set the RFQ head, and enforce a non-null unique cursor per RFQ. The ordering of historical records is a deterministic compatibility order. Future records use serialized commit order. Resume using a fresh buyer snapshot after the upgrade.

A shared audit ID with a frame ordinal could protect partial delivery but would leave commit ordering unresolved. Reusing a global sequence would require detecting invisible transactions or repeatedly fetching history. The RFQ row is already used for execution fencing and can also serialize publication for the bounded sandbox.

## Verification and follow-up

Validate wire shapes, SQLite migration, blocked concurrent publication, rollback, consistent hydration, and reconnect with fault injection. Migration SQL also generates offline for the PostgreSQL dialect. Verify live row-lock and repeatable-read behavior with authorized disposable PostgreSQL before the hosted release gate. [ADR-008](ADR-008-commercial-comparison-and-decisions.md) extends the typed lifecycle with the explicit decision action and defines the commercial projections. [API contract](../design/API-contract.md) · [Wire fixtures](../design/fixtures/core-api-v1.json)
