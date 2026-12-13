# API and Interface Contract

> Status: Approved
> Requirements revision: 1.1
> Requirements source: [PRD.md](../PRD.md) and [SRS.md](../SRS.md)
> Changes: [Capability security](../decisions/ADR-005-anonymous-rfq-capabilities.md), [Durable execution](../decisions/ADR-006-durable-negotiation-execution.md), [Canonical audit stream](../decisions/ADR-007-canonical-audit-stream.md), [Commercial comparison and buyer decision](../decisions/ADR-008-commercial-comparison-and-decisions.md)
> Design revision: D1
> Review date: 2026-11-28

## Interface scope and consumers

The contract here supersedes the draft wire examples in Core App Frontend Design V1. Use the fixtures and OpenAPI definitions for the integration.

- **Producer:** `apps/api` (`FastAPI` REST + SSE service deployed on Vercel Fluid Compute, base prefix `/api/v1`).
- **Consumers:**
  - `apps/app` (Milestone 1 Core 4-Screen App) — consumes all RFQ, SSE streaming, live human vendor reply, and human approval endpoints.
  - `apps/landing` (Milestone 2 Landing Showcase) — calls `GET /api/v1/health` silently on page load to warm up Vercel/Neon cold starts prior to `See Demo` click.
- **Boundary rule (`NFR-05`):** Zero negotiation, scoring, or guardrail logic lives in either frontend; `apps/api` validates all inputs (`SEC-02`) and returns authoritative states and error envelopes.

## Operations / endpoints

| Method & Path | Purpose (`SRS`) | Sync / Async & Side Effects | Status Codes |
|---|---|---|---|
| `GET /api/v1/health` | Liveness + lightweight DB readiness check (`Landing` warmup) | Sync read-only | `200`, `503` |
| `GET /api/v1/demos` | List preloaded tail-spend scenarios & vendor personas (`FR-01`) | Sync read-only (code fixtures) | `200` |
| `POST /api/v1/rfqs/demo` | Create from a preset | Buyer bearer and `Idempotency-Key`. Returns a compact `Draft` receipt. | `201`, `403`, `409`, `422`, `429` |
| `POST /api/v1/rfqs` | Create a validated custom RFQ | Same credential, idempotency, and response as demo launch. | `201`, `403`, `409`, `422`, `429` |
| `GET /api/v1/rfqs/{rfq_id}` | Read the full buyer snapshot | Owner only. Reconciles the persisted human deadline first. | `200`, `403` |
| `POST /api/v1/rfqs/{rfq_id}/execute` | Start or continue a bounded execution request | Owner only. Returns `{status, workRemaining}`. | `200`, `403`, `409` |
| `GET /api/v1/rfqs/{rfq_id}/stream` | Replay or follow committed buyer events (`?follow=true&after=<cursor>`) | Owner only, via fetch SSE. Default `follow=false` closes after replay; observation has no execution side effects. | `200 (text/event-stream)`, `403`, `422` |
| `POST /api/v1/rfqs/{rfq_id}/check-timeouts` | Reconcile expired human turns | Owner only. Returns `expiredThreadIds` and the buyer snapshot. | `200`, `403`, `409` |
| `POST /api/v1/rfqs/{rfq_id}/vendor-seats/{seat_id}/invitation` | Issue, rotate, or revoke a live seat invitation | Owner only. Compare invitation generations and return only metadata. | `200`, `403`, `409`, `422` |
| `POST /api/v1/rfqs/{rfq_id}/owner/revoke` | Revoke access to an owned RFQ and its live invitation | Owner only. Irreversible and scoped to this RFQ. | `204`, `403` |
| `GET /api/v1/vendor-seats/{seat_id}` | Hydrate the scoped vendor view | Seat token only. Reconciles the deadline and returns the same view shape as reply. | `200`, `403` |
| `POST /api/v1/vendor-seats/{seat_id}/reply` | Submit an offer or walk away | Seat token, `turnRef`, and `Idempotency-Key` required. `202` means an accepted reply is still processing. | `200`, `202`, `403`, `409`, `422` |
| `POST /api/v1/rfqs/{rfq_id}/decision` | Submit the buyer's final decision | Owner only. Requires `Idempotency-Key` and the snapshot's `expectedVersion`. Returns the finalized buyer snapshot. | `200`, `403`, `409`, `422` |
| `POST /api/v1/rfqs/{rfq_id}/cancel` | Cancel an active `Draft` or `Negotiating` RFQ | Owner only. Requires `Idempotency-Key` and `expectedVersion`. Returns the `Cancelled` snapshot. | `200`, `403`, `409`, `422` |
| `POST /api/v1/rfqs/{rfq_id}/rerun` | Clone `NoDeal` or `Failed` into a linked `Draft` RFQ | Owner only. Requires `Idempotency-Key`. Inherits the owner credential and creates a fresh, uninvited seat if applicable. | `201`, `403`, `409`, `422`, `429` |
| `GET` / `POST /api/v1/internal/cleanup` | Purge expired RFQ, idempotency, and rate-limit records | Cron secret (`Authorization: Bearer <CRON_SECRET>` or `X-Cron-Secret`). Returns `{deletedRows}`. | `200`, `403` |

## Authentication and authorization

- Health and demo catalog are public. Launch needs no account. The buyer generates 32 random bytes with the browser CSPRNG and sends `Authorization: Bearer buy_` followed by their 43-character unpadded base64url encoding. The RFQ stores a digest. The resulting credential works only for RFQs enrolled with that digest and only until each RFQ expires or is revoked.
- Vendor capabilities use independently generated random bytes with the `vnd_` prefix and the `X-Vendor-Seat-Token` header. The UUID in the vendor route identifies the live seat. It grants no authority on its own. A vendor credential cannot be used in place of a buyer credential. Supply the vendor token via a masked input, separate from the seat URL.
- Keep both credentials in browser memory and send them only to the HTTPS API. Cookie-free requests use explicit headers and no ambient credentials. Use `fetch` with the buyer bearer to consume SSE across the existing origins. Native `EventSource` lacks support for the required custom authorization header. No capability belongs in a URL, fragment, browser storage, or telemetry.
- Protected responses use `Cache-Control: no-store` and API responses use `Referrer-Policy: no-referrer`. An already-open SSE connection rechecks ownership during polling, approximately once per second.

## Request and response schemas

### Key Payload Contracts *(camelCase JSON fields per interface convention; validated by Pydantic)*

Launch and rerun return `id`, `status`, `parentRfqId`, `itemName`, `maxUnitPrice`, `liveSeatThreadId`, and `liveSeatInviteVersion`. The buyer then hydrates with `GET /rfqs/{id}`. That response includes the buyer rules, versions, rankings, lifecycle, thread and round projections, typed audit records, and `lastEventCursor` from one committed view. The vendor response uses its independent allowlist. [Wire fixtures](fixtures/core-api-v1.json)

The buyer snapshot includes nullable `inferenceMode`, derived from adapter provenance recorded atomically with AI turns. Values are `mock`, `cerebras`, or `mixed`. A null value covers an RFQ with no recorded AI turns or incomplete historical provenance. It also includes nullable `tokenUsage` (`promptTokens`, `completionTokens`, `totalTokens`) summed from recorded AI turns when the active provider returns token accounting. The UI displays the recorded mode (and token total when positive) for saved RFQs. The health endpoint's nullable `llmMode` describes the effective current adapter.

#### `POST /api/v1/rfqs` Request

- `itemName` (`string`, 2..200 chars, required)
- `quantity` (`int`, `1..1_000_000`, required)
- `targetUnitPrice` (`decimal > 0`, required)
- `maxUnitPrice` (`decimal >= targetUnitPrice`, required)
- `maxDeliveryDays` (`int`, `1..365`, required)
- `allowedPaymentTerms` (`array[PaymentTerm]`, non-empty subset of `["NET_60","NET_45","NET_30","NET_15","UPFRONT"]`, required)
- `preferredPaymentTerm` (`PaymentTerm` in `allowedPaymentTerms`, required)
- `scoringPreset` (`"BALANCED" | "LOWEST_COST" | "FASTEST_DELIVERY" | "CUSTOM"`, default `"BALANCED"`)
- `customWeights` (optional `{ price: int, delivery: int, payment: int }`, required if `scoringPreset == "CUSTOM"`, must sum to `100`)
- `vendors` (`array[{ vendorKey: string (1..64), mode: "AI" | "LIVE_HUMAN", vendorName?: string (<=120) }]`, length `2..4`, at most 1 `"LIVE_HUMAN"`)

#### Seat invitation

Buyer snapshots include `liveSeatThreadId` and `liveSeatInviteVersion` for a live seat. Send `{expectedVersion, tokenDigest}` to the invitation route with the buyer bearer. The buyer computes `tokenDigest` as lowercase hex SHA-256 over the complete UTF-8 vendor token, including its prefix. Explicit `null` revokes an invitation. Returns `{seatId, version, expiresAt}`. A matching repeat at the immediately preceding version returns the same metadata, including after a lost response. An out-of-date generation or digest already registered to another seat returns `409`. Rotation requires a fresh token. Expiry is the earlier of 24 hours or RFQ expiry. After expiry or token loss, refresh the buyer snapshot and register a fresh digest at the current generation.

New invitation mutations on finalized RFQs return `409 RFQ_IMMUTABLE`. Owner capability revocation remains available to close access to stored history and its live seat.

#### `POST /api/v1/vendor-seats/{seat_id}/reply` Request
- `turnRef` (UUID copied from the current seat view, required)
- `action` (`"OFFER" | "WALK_AWAY"`, required)
- `unitPrice` (`decimal > 0`, required if `action == "OFFER"`)
- `deliveryDays` (`int`, `1..365`, required if `action == "OFFER"`)
- `paymentTerms` (`PaymentTerm`, required if `action == "OFFER"`)
- `message` (`string`, `0..500` chars, optional plain text — sanitized/escaped on render)

Vendor hydrate and reply return exactly `seatId`, `vendorName`, `itemName`, `quantity`, `status`, `round`, `turnRef`, `turnDeadlineAt`, `buyerOffer`, and `transcript`. Offer fields are `unitPrice`, `deliveryDays`, and `paymentTerms`. Transcript fields are `round`, `actor`, `action`, `offer`, `message`, and `outcome`. Messages are templates. Buyer offers include only published terms, and policy feedback gives a generic outcome. `turnRef` is nullable and changes for each new turn. `ProcessingHuman` represents a claimed reply. The server checks that the supplied reference still matches the open checkpoint and claims the waiting, unexpired turn before resuming it.

#### Buyer commercial comparison

- `rankedOffers[].comparison` includes `finalOffer` and nullable `roundOne`. Each offer contains `roundId`, `roundNumber`, `unitPrice`, `deliveryDays`, `paymentTerms`, `utilityScore`, and the recorded `guardrailStatus`. The opening terms come from the same thread's Round 1 vendor actor. A complete commercially blocked quote can be an analytical baseline. An unusable baseline gives null `roundOne`, `unitPriceSavings`, and `utilityImprovementPoints`.
- `unitPriceSavings` is opening unit price minus final unit price in the RFQ's currency. `utilityImprovementPoints` is final utility minus opening utility on the 0–100 scale. A negative result indicates a decrease in savings or utility. Relative utility percent divides the point change by opening utility when it is positive. Price savings percent divides per-unit savings by opening price. Show missing metrics as unavailable. The UI uses the backend's ranks and scores, including zero-weight criteria and ties. [AC-06 evaluation](../testing-and-evaluation.md#ai-evaluation-dataset-metrics-thresholds-and-safety-checks)
- `closestRejectedOffers` is a separate list on `NoDeal` and is empty elsewhere. Each row includes supplier and thread identity, recorded round identity, exact stored terms, and typed violations. Price and delivery violations return `actual`, `maximum`, and `excess`. Payment violations return the recorded term as `actual` and the allowed terms as `allowed`.
- Select each supplier's closest complete, commercially blocked quote. Sort by ascending count of distinct failed rules, then the sum of recorded price excess divided by the maximum price, recorded delivery excess divided by the maximum days, and 1 for a disallowed payment term. Tie-break on supplier key, round number, and stable round ID. Payment has no numeric distance from an allowed term. Historical prices rounded to the cap can show zero excess alongside the recorded violation. Walk-away, timeout and error threads, malformed and unsafe turns, and buyer counters stay in audit. [ADR-008](../decisions/ADR-008-commercial-comparison-and-decisions.md)

#### `POST /api/v1/rfqs/{rfq_id}/decision`

- Send `expectedVersion` as the positive integer from the current `PendingApproval` snapshot and an optional `reason` (up to 500 characters). Supply `selectedThreadId` only for `SWITCH_AND_APPROVE`.
- `APPROVE_RECOMMENDED` awards rank 1. `SWITCH_AND_APPROVE` requires a thread ranked below rank 1. An absent or ineligible selection returns `422 VALIDATION_ERROR`. `REJECT_ALL` commits `Rejected` with a null `winningThreadId`.
- A stale version while approval is available returns `409 STATE_CONFLICT`. A new decision against `Approved` or `Rejected` returns `409 RFQ_IMMUTABLE`. The finalized snapshot and its lifecycle audit commit with the retry receipt. The event records `decisionAction`, `winningThreadId`, and `decisionReason`. Historical lifecycle events may have a null action.

#### `POST /api/v1/rfqs/{rfq_id}/cancel`

- Send `{ expectedVersion, reason? }` (`reason` up to 500 chars) with `Idempotency-Key`. Allowed only while the RFQ is `Draft` or `Negotiating`; finalized RFQs or `PendingApproval` RFQs return `409`. Transitions status to terminal `Cancelled`, sets `finalizedAt`, closes unfinished supplier threads as `Cancelled`, clears live turn references and deadlines, and commits the thread transitions and `RFQ_STATUS_CANCELLED` together. Later timeout checks cannot append timeout records to the cancelled RFQ.

#### `POST /api/v1/rfqs/{rfq_id}/rerun`

Send an empty JSON object to carry the parent settings forward. Optional fields are `targetUnitPrice`, `maxUnitPrice`, `maxDeliveryDays`, `scoringPreset`, and `customWeights`. A `CUSTOM` parent carries its split even if the request explicitly repeats `CUSTOM`. To change the split, send `scoringPreset: "CUSTOM"` and all three weights summing to 100. Choosing `CUSTOM` from a named preset also requires those weights. Other presets use their published splits when changed. Linked attempts inherit preferred and allowed payment terms. Start a fresh RFQ to edit payment terms or start over after `Rejected`.

#### SSE Stream Events (`GET /api/v1/rfqs/{rfq_id}/stream`)

The response uses `text/event-stream` with UTF-8 framing and `Cache-Control: no-store, no-cache`. Each durable record maps to one `event: audit` frame with `id: v1:<rfqId>:<cursor>` and a JSON `data:` line. The data has `eventId` (stable audit record identity), `cursor` (committed position for this RFQ), `rfqId`, nullable `threadId`, `eventType`, UTC `createdAt`, and typed `payload`. SSE adds `delivery: "replay" | "live"`. Events committed at or before the stream's opening head are replay. Events beyond that head are live. Heartbeats are `: heartbeat` comments without IDs or data. [HTML event stream standard](https://html.spec.whatwg.org/multipage/server-sent-events.html)

Use a bearer-authenticated GET with `after=<cursor>` or the complete `Last-Event-ID` value for the same RFQ, plus optional `follow=true` to stay open for live events (default `follow=false` closes after replay). Without a cursor, start from 0. Replay is exclusive. When both inputs are valid, the larger wins. A legacy `after_id`, an invalid or foreign resume ID, or a cursor ahead of the committed head returns `422 INVALID_EVENT_CURSOR`. Hydrate again to recover. A normal EOF means the read finished or the server's follow window ended. It carries no negotiation command.

| Durable `eventType` | Mission Control mapping |
|---|---|
| `RFQ_CREATED` | Show RFQ creation and the initial supplier count. |
| `RFQ_STATUS_*` | Update RFQ lifecycle from `newStatus`. On approval or rejection, hydrate the receipt and use `decisionAction` and `winningThreadId` when present. |
| `ROUND_RECORDED` | Use `actor`, `action`, and `roundNumber` to label the recorded vendor offer or buyer action. Render `guardrailStatus`, `guardrailViolations`, and `retryUsed` from the same frame. |
| `THREAD_STATUS_CHANGED` | Update that supplier lane using the previous status, new status, and round. |
| `HUMAN_TURN_OPENED`, `HUMAN_TIMEOUT` | Show the recorded deadline or expired turn. |
| `RANKING_READY`, `RFQ_NO_DEAL`, `RFQ_FAILED` | Rehydrate comparison or recovery data. Lifecycle still comes from the committed status projection. |
| `THREAD_ERROR` | Show the safe supplier failure label. Raw provider errors are excluded. |
| `EXECUTION_RESUMED` | Show the acquired continuation generation and abandoned-lease count. There is no model-start or typing state. |
| `VENDOR_INVITATION_CHANGED` | Refresh the buyer-only invitation metadata. |
| `LEGACY_EVENT` | Preserve history identity and type. The original payload stays in the database. |

#### Buyer client reconciliation

1. Hydrate the owned RFQ. Seed one view with the snapshot, its `lastEventCursor`, and its known event identities. Use a fetch request with the buyer bearer in `Authorization` and `credentials: "omit"`. Keep all credentials out of URLs.
2. Use one streaming UTF-8 decoder per connection with `TextDecoderStream` or `decode(chunk, {stream: true})`. Keep unfinished text between reads, accept LF and CRLF, and wait for the blank line that ends a complete frame. Discard an incomplete frame at EOF, including an unfinished UTF-8 sequence. A transport comment can update liveness only.
3. Validate the complete `audit` data and require matching RFQ, ID and cursor. Deduplicate by `(rfqId, eventId)`. Advance the confirmed resume cursor after the full event has been applied. If there's a gap or incompatible frame, keep the last confirmed cursor and hydrate. Display replayed events without decorative motion. Use live animation only for newly applied recorded actions.
4. Accept snapshots only for the current RFQ and request generation. Ignore a snapshot whose cursor trails confirmed state. At an equal cursor use the latest request generation. Keep terminal RFQ states monotonic. Refresh on lifecycle transitions that require a full projection and on reconnect or normal EOF. A coherent newer snapshot can replace the view and establish a new resume cursor.
5. For an active session, reconnect after EOF or network loss with bounded jittered delays, for example 1, 2, 4, and 8 seconds before surfacing manual retry. Reset the retry count on committed progress. Close on confirmed terminal state or navigation. On `403`, stop and require a valid capability. A revoked stream can close before it can send an error response. A new hydrated request confirms the denial. Use `POST /execute` as a separate buyer action for eligible recovery.

#### Execution and continuation

Launch returns `Draft`. Send a separate bearer-authenticated `POST .../execute` with an empty body and use authenticated fetch SSE independently. A bounded invocation runs for up to 35 seconds under a 60-second lease. `workRemaining: true` means the buyer can request another slice, including after reconnect or reopen. `false` means execution is complete or waiting for a human. A live lease returns `409 IN_FLIGHT`. Back off and retry while work remains. Relinquished or expired leases can be reclaimed on the same RFQ. No continuous worker is required while the browser is absent.

The vendor reply claims and records the authorized turn before inference. If the request returns `202` or loses its response, retry the same body, key and turn reference. A retry can finish that accepted turn after the previous lease is released or expires. A buyer execution request can also finish it. The next deadline begins when the new counter publishes. Completed retries replay the original restricted `200` receipt. New keys and stale references cannot consume a later turn.

## Validation and error format

All non-2xx responses use one consistent envelope (`api-and-interface-design`):
```json
{
  "error": {
    "code": "RATE_LIMIT_EXCEEDED",
    "message": "Daily demo quota reached. Try again later.",
    "details": { "retryAfterSeconds": 120 },
    "requestId": "req_01J..."
  }
}
```

| HTTP Status | Canonical `error.code` | Retryable? | Meaning |
|---|---|---|---|
| `403` | `INVALID_BUYER_CAPABILITY` / `INVALID_SEAT_TOKEN` / `INVALID_CRON_SECRET` | With a valid capability | Missing, invalid, expired, revoked, or wrong resource/cron secret. Protected routes do not distinguish unknown IDs. |
| `404` | `RFQ_NOT_FOUND` or route not found | No | An unknown public demo key or unavailable route. The legacy vendor reply route is retired. |
| `409` | `STATE_CONFLICT` / `RFQ_IMMUTABLE` / `IN_FLIGHT` | Conditional | Stale decision version, unavailable lifecycle operation, terminal lock, concurrent timeout/reply race, or in-flight work |
| `413` | `PAYLOAD_TOO_LARGE` | No | Request body exceeds the 32 KiB limit (`MAX_BODY_BYTES = 32_768`). |
| `422` | `VALIDATION_ERROR` / `IDEMPOTENCY_KEY_REUSED` | No | Failed Pydantic input check (`SEC-02`) or same key with different payload |
| `422` | `INVALID_EVENT_CURSOR` | After hydration | Bad, obsolete, foreign or future cursor. |
| `404` / `405` | `ROUTE_NOT_FOUND` / `METHOD_NOT_ALLOWED` | No | Routing error with the same envelope. |
| `429` | `RATE_LIMIT_EXCEEDED` | Yes (after backoff) | IP or daily demo quota triggered (`FR-12`) |
| `500` | `INTERNAL_ERROR` | Yes | Unhandled server error (never returns raw stack traces) |
| `502` / `503` | `UPSTREAM_LLM_UNAVAILABLE` / `DB_UNAVAILABLE` | Yes | Total upstream outage (never returns raw stack traces) |

## Pagination, limits and idempotency where applicable

- Require `Idempotency-Key` on launch, rerun, decision, cancel, and seat reply. Authenticate before replay and use the same key and exact request bytes for retries. Buyer keys are scoped to the owner digest, and cached RFQs are rechecked for active ownership. Reply keys are scoped to the seat and invitation generation. Completed replies replay the same restricted result for 24 hours. An in-flight key returns `409`, different request bytes return `422`, and a stale `turnRef` returns `409` even with a new key. Keep raw credentials out of cached bodies and database keys. Launch/rerun quota, RFQ, and receipt commit together.
- Completed decisions replay the original response for 24 hours after ownership is checked. Status, audit, and receipt roll back together on a failed write. Pre-upgrade receipts with a request valid under the current contract are projected in canonical shape. Use the owned buyer snapshot to recover the outcome of an old request that omitted `expectedVersion`. Cached pre-upgrade launch results are projected to the compact receipt without creating another RFQ.
- **Bounds & limits:** Max 4 vendors/RFQ (`<= 5` rounds each), `raw_message` capped `<= 2,000` chars, request body capped `<= 32 KB`; `GET /api/v1/demos` returns bounded preset catalog (`<= 20` items, optional `?limit=`/`?cursor=` ready if expanded later).

## Versioning and compatibility

- This pre-release security change uses the existing `/api/v1` prefix. Earlier RFQs without owner digests fail closed, creation responses omit `liveSeatToken`, and the old vendor reply route returns `404`.
- OpenAPI JSON generated by FastAPI serves as the single contract source for generating/validating TypeScript client types in `apps/app`.
- The SSE operation's `x-sse-data-schema` references the durable audit schema and its transport delivery flag. The HTTP content model is `text/event-stream`.

Comparison and decisions use the existing rows and event history. Older clients must send `expectedVersion` and use the buyer-only fields documented above. The discriminated lifecycle event payload adds nullable `decisionAction`. [Wire examples](fixtures/core-api-v1.json)

## Examples and contract verification

| Example Scenario | Request | Expected Response / Outcome | Acceptance Link |
|---|---|---|---|
| **Valid 1-Click Demo** | `POST /api/v1/rfqs/demo` with buyer bearer and `Idempotency-Key` | `201` with `id` and `status: "Draft"`. The owned execute request starts negotiation and SSE observes it. | `AC-01`, `AC-03` |
| **Invalid Buyer Weights** | `POST /api/v1/rfqs` with `50/30/10` (sum 90) | `422 VALIDATION_ERROR` before creating any DB row | `AC-01`, `SEC-02` |
| **Post-Approval Mutation** | `POST /api/v1/rfqs/{id}/decision` on `Approved` RFQ | `409 RFQ_IMMUTABLE` | `AC-04`, `BR-04` |
| **Spamming Demo Quota** | > IP/daily cap `POST /api/v1/rfqs/demo` | `429 RATE_LIMIT_EXCEEDED` with `retryAfterSeconds` | `AC-08`, `FR-12` |

*Contract verification:* Automated `FastAPI TestClient` / `httpx` schema & contract tests in Milestone 1 (using `MockModelAdapter` + SQLite) plus OpenAPI type-check against `apps/app` client models.
