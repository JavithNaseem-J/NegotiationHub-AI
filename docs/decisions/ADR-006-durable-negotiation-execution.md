# ADR-006 — Request-triggered negotiation recovery

**Status:** Accepted for the bounded P0 recovery slice
**Date:** 2026-12-01
**Baseline:** Requirements 1.1 and design D1

## Context and drivers

An observer disconnect used to cancel the initial negotiation. A process could also finish a database write before LangGraph saved its checkpoint. The next invocation must reconcile both cases without repeating committed business records.

## Decision and rationale

`POST /api/v1/rfqs/{id}/execute` starts or continues an owned RFQ. Each call gives the negotiation graph a 35-second work budget. `GET .../stream` observes persisted events only. A competing request receives a conflict while an RFQ has a valid 60-second database lease. Each takeover increments a generation. Every execution write verifies that generation and expiry while locking the same RFQ row in the transaction. There are no database locks held during model calls. Cancellation of the execution request can leave durable work for the next authorized invocation. Process death releases ownership through lease expiry.

**2026-12-11 timing clarification.** This decision originally documented a 45-second work budget. The current implementation and [API contract](../design/API-contract.md#execution-and-continuation) use 35 seconds under the same 60-second lease.

[ADR-007](ADR-007-canonical-audit-stream.md) specifies observation cursors and snapshot consistency on the same RFQ lock.

LangGraph still fans out independent vendors, joins their outcomes, and records human pauses. Each execution lease writes to a generation-specific checkpoint thread. Re-entry dispatches from committed actor rounds, thread state, and any accepted human reply. This prevents stale checkpoint writes from becoming business state. A round, its audit event, and associated thread projection commit together. Ranking and the RFQ outcome commit together.

Reserve one logical inference attempt durably before calling the adapter for an actor and round. Allow at most three logical attempts for that actor-turn, including its original attempt. The existing adapter retry and one schema-correction call remain bounded within each logical attempt. Three consecutive expired leases without a business commit also exhaust the recovery budget, even before the first checkpoint. The next owner records errors for unfinished work in its scope. Healthy siblings can still rank, and all errors produce `Failed`. A provider call in flight at interruption can repeat. Committed turns and related audit records are unique.

The authenticated vendor reply atomically claims its exact turn, records its validated reply and audit, and associates its scoped idempotency intent. An accepted reply can finish on vendor retry or buyer execution. Publishing the resulting seat state and its restricted receipt is atomic. A due waiting turn can time out, while a reply accepted within the window retains the right to finish. The next three-minute deadline begins at publication.

## Alternatives and consequences

Detached process tasks cannot survive instance termination. An external queue or always-running worker changes the approved deployment. Recovery is request-triggered, including after a buyer returns. The SRS NFR-06 requires state survival and no hung threads across restart. The implementation treats this as safe continuation on the next relevant request, consistent with the lazy deadline handling already approved in [ADR-001](ADR-001-langgraph-neon-checkpoints.md).

## Verification

Disposable SQLite fixtures cover process loss, concurrent claim and takeover, before/after-commit boundaries, stale owners, replay, and deadline races. PostgreSQL evaluates ownership expiry with its database clock, and hosted Neon behavior still requires an authorized PostgreSQL fixture. The anonymous capability and vendor publication contract in [ADR-005](ADR-005-anonymous-rfq-capabilities.md) still applies.
