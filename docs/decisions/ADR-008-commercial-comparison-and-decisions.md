# ADR-008 — Commercial offer evidence and buyer decisions

**Status:** Accepted for the bounded P0 comparison and decision slice
**Date:** 2026-12-01
**Baseline:** Requirements 1.1 and design D1

## Context and drivers

The buyer needs to trace each eligible offer, Round 1 comparison, rejected offer, and final choice to persisted evidence. The utility formula and five-round negotiation remain the approved ones.

## Options considered

- Compute metrics from persisted vendor rounds, or add comparison rows that need a backfill and their own consistency rules.
- Finalize through a resumed LangGraph checkpoint, or commit the explicit buyer request directly with its audit and retry receipt.
- Order rejected quotes by failed commercial constraints. Utility ranking would mix policy distance with preferences used to rank eligible offers.

## Decision and rationale

- Rank only settled eligible threads with a final vendor record that passes the recorded and current deterministic rules. Use one ranked set for the engine, buyer snapshot, and decision. Use the same thread's recorded Round 1 vendor terms for analytical scoring. A complete commercially blocked opening quote can be scored for comparison. A missing or unusable opening yields null baseline and deltas.
- On No Deal, show the best commercially blocked quote per supplier. Order by the number of distinct commercial violations, then normalized excess across the failed price and delivery ceilings plus a fixed one-unit penalty for disallowed payment terms. The last ties use supplier key, round number, and round record ID. Keep safety failures and non-offer outcomes in audit.
- Keep the graph's pure buyer pause. Finalize only from the owner-authorized, version-checked REST decision. Commit status, choice, lifecycle audit with `decisionAction`, durable event cursor, and exact-retry receipt in one database transaction. `APPROVE_RECOMMENDED` selects rank 1. `SWITCH_AND_APPROVE` selects an eligible alternative. `REJECT_ALL` records a human rejection without an award.
- Permit linked reruns from `NoDeal` and `Failed`. Preserve the parent, payment rules, scorer settings, and buyer scope. Explicitly supplied scoring changes affect the child. `Rejected` remains read-only and the buyer can start a fresh RFQ.

## Consequences and risks

This uses the existing database and audit history. Historical approvals have a null decision action when the original event did not record the choice. Older clients must hydrate and supply `expectedVersion` for new decisions. A historic commercial price can be rounded to the same display value as the cap while its audit still records a price rule failure. The response preserves both pieces of evidence.

## Evidence and verification approach

Verify comparison provenance and missing data, exact restriction evidence, ranking ties, parallel decisions, audit and receipt rollback, authorized replay, finalized-state behavior, and linked recovery on disposable SQLite. Measure AC-06 using actual opening and final offers. Live PostgreSQL transaction verification and the hosted smoke remain release gates. [Evaluation](../testing-and-evaluation.md)

## Reconsideration triggers

Revisit projection persistence if comparison becomes expensive for a larger approved workload or accepted bids must carry a versioned scoring rule across future scorer changes.

## Related requirements and decisions

`FR-07`–`FR-10`, `BR-02`–`BR-04`, `AC-04`, `AC-06`. [ADR-005](ADR-005-anonymous-rfq-capabilities.md) · [ADR-006](ADR-006-durable-negotiation-execution.md) · [ADR-007](ADR-007-canonical-audit-stream.md) · [API contract](../design/API-contract.md)
