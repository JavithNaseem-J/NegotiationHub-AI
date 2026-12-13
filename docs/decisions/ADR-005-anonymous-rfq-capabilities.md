# ADR-005 — Anonymous RFQ owner and vendor seat capabilities

**Status:** Accepted for the P0 security slice
**Date:** 2026-12-01
**Baseline:** Requirements 1.1, design D1

## Context and drivers

An anonymous buyer needs private RFQ access, while an invited human vendor needs access to only one seat. Existing app and API deployments use separate origins.

## Options considered

- Explicit HTTPS headers with independent buyer and vendor capabilities.
- A same-origin HttpOnly session with a reverse proxy, CSRF protection, and streaming support across the proxy.

## Decision and rationale

Use header capabilities and authenticated fetch streaming. Generate independent 32-byte values with a CSPRNG and encode them as unpadded base64url with role prefixes. A buyer sends `Authorization: Bearer buy_…` from launch onward. Buyer ownership is bound to each RFQ by a server-side SHA-256 digest until its existing 30-day retention deadline or explicit revocation. A linked rerun inherits the buyer capability and has its own retention deadline. The browser keeps credentials only in memory. Restore access by re-entering a retained credential. There is no account-based recovery. The API does not set an auth cookie or accept ambient credentials, so browser consumers use explicit headers and `credentials: "omit"`. SSE uses the same bearer and the existing replay contract. CORS permits only configured origins.

The live thread UUID doubles as an opaque seat locator. Use `X-Vendor-Seat-Token: vnd_…` on dedicated seat routes. The buyer generates and shares the vendor token separately from the locator. The buyer registers its SHA-256 digest with the invitation's current generation. The API returns metadata only. Repeating the same digest and generation recovers a lost response without extending expiry. A distinct digest rotates the invitation, and clearing it revokes it. Both increment the generation. The database prevents a registered digest from being used on more than one seat. Invitations expire after at most 24 hours. Owner revocation also revokes that RFQ's live invitation.

Vendor responses select a fixed set of fields and render buyer messages from validated published offer terms and safe templates. Buyer rule thresholds, ranking, internal audit and model prose are private. Published commercial terms can coincide with a buyer threshold. That value represents only the offer, with no threshold label or rule context.

Each human turn gets an opaque reference. A database condition claims the waiting, unexpired turn before graph resume. The reply key is scoped to the authenticated seat credential and the payload includes the turn reference. Completed retries replay the restricted receipt. Requests with uncertain execution fail closed and cannot advance a later turn.

## Consequences and risks

Existing RFQs have no enrolled buyer capability. Old buyer URLs and legacy vendor replies fail closed. Anonymous owners who lose the credential must create a new RFQ. The vendor uses a seat locator and separately entered masked token. Authenticated streams are bounded and recheck owner authorization while open. [ADR-006](ADR-006-durable-negotiation-execution.md) defines recovery for an accepted human turn and preserves its authorization and idempotency contract.

## Evidence and verification approach

Exercise migrated SQLite with mock inference and assert exact response fields, revocation, expiry, replay isolation, timeout races, CORS, and credential-safe persistence. Verify PostgreSQL and hosted streaming during the separately authorized milestone smoke.

## Reconsideration triggers

Revisit transport if a future app requires account recovery, native third-party EventSource, or persistent server-managed sessions.

## Related requirement IDs, docs and ADRs

`FR-04`, `SEC-01`–`SEC-05`, `NG-05`, `CON-01`, [ADR-001](ADR-001-langgraph-neon-checkpoints.md), [ADR-002](ADR-002-three-unit-vercel-milestone-split.md), [API contract](../design/API-contract.md), [Security design](../security-design.md).
