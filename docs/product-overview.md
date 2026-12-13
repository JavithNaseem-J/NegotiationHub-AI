# Product Overview

> Status: Approved for discovery
> Review date: 2026-11-28
> Discovery decision: Proceed with assumptions

## Problem statement

- **Confirmed input & External evidence (2026-11-28):** Mid-market and enterprise procurement teams spend heavy manual effort negotiating large strategic contracts, leaving **tail spend** (frequent, lower-value, fragmented everyday purchases) under-managed.
- **Difficulty & consequence:** Because buyers cannot spend weeks emailing vendors back and forth for every routine order, organizations often pay supplier list prices, miss better delivery or payment terms, or experience slow fulfillment and off-policy purchasing.
- **Evidence gap:** No direct interviews with corporate buyers or suppliers have been conducted; this problem framing is treated as a sourced hypothesis based on public procurement literature and competitor documentation.

## Target users and stakeholders

- **Primary user (Approved product decision):** **Procurement Buyer / Operations Manager** — defines purchase specifications and commercial rules (maximum budget, delivery window, acceptable payment terms), reviews quote comparisons, and makes the final award decision.
- **Secondary / Demo stakeholder (Approved product decision):** **Supplier / Vendor Persona** — simulated AI vendor agents (plus an optional live human-in-the-loop demo vendor mode) representing competing suppliers with distinct pricing floors, lead times, and negotiation styles.
- **Evaluating stakeholder (Confirmed input):** Technical hiring reviewers for AI Engineer and Python Backend Engineer roles assessing multi-agent coordination, rule safety, auditability, and measurable test outcomes.

## Current alternatives and validation evidence

- **Manual process (Baseline alternative):** Email threads and spreadsheet quote comparisons; slow turnaround, inconsistent negotiation discipline, and poor auditability on routine orders.
- **Commercial platforms (External evidence, accessed 2026-11-28):**
  - **Aerchain (`https://aerchain.io/`, `spendflo.com`):** All-in-one AI-native Source-to-Pay (S2P) platform featuring specialized agents (Intake, Sourcing, Negotiation/Aiden, Contracts, Analytics) and enterprise ERP integrations (SAP, Oracle, NetSuite). Publicly cited pricing bands start around $57k/year (`spendflo.com`). Public case figures (such as ~65% auto-negotiated RFQs at AB InBev) are vendor-reported marketing claims, not independent benchmarks.
  - **Zip (`fairmarkit.com`, `rework.com`):** Focused on employee purchase intake, cross-functional approval orchestration, and governance.
  - **Fairmarkit (`fairmarkit.com`):** Focused on autonomous competitive sourcing and tail-spend RFQ automation.
  - **Pactum (`gartner.com`, `procuretechguide.com`):** Focused specifically on autonomous conversational negotiation for long-tail supplier terms layered onto existing S2P suites.
- **Validation limitation:** Public sources confirm existing market categories and competitors, not buyer demand for a new standalone tool. No primary user interviews, usage telemetry, or live customer metrics exist.

## Product vision and value proposition

- **Product vision (Approved product decision):** Build an auditable multi-agent procurement negotiation platform that takes a buyer's purchase need and policy limits, collects and compares multi-vendor quotes, negotiates **multi-term trade-offs (Price, Delivery Lead Time, and Payment Terms)** across rounds, and presents a ranked, explainable recommendation for mandatory human sign-off.
- **Differentiation & portfolio rationale (Proposed recommendation, accepted):** Instead of cloning a full enterprise S2P suite (intake forms, vendor KYC, invoicing, ERP sync), focusing strictly on **bounded, stateful multi-agent negotiation** highlights core AI engineering and backend rigor—constraint safety, replayable audit logs, and measurable evaluation—without ERP boilerplate.

## Feasibility, assumptions and risks

- **Confirmed constraints:** Solo independent portfolio build targeting AI Engineer and Python Backend Engineer roles.
- **Assumptions (not validated):**
  - *Builder capacity & API budget:* Standard solo-developer capacity with bounded model API spend (exact timeline and budget **Unknown/TBD**).
  - *Negotiation expressiveness:* Routine tail-spend negotiations can be evaluated cleanly using three quantitative terms (price, delivery lead time, payment terms) without custom legal redlining.
- **Key risks and mitigations:**
  1. **Synthetic vendor bias (High):** Simulated AI vendors may concede unrealistically easily, inflating savings results. *Mitigation:* Design diverse, adversarial vendor personas (strict floor/walk-away, fast-delivery premium, multi-term trader) and support live human takeover of a vendor seat during demos.
  2. **Policy or guardrail violation (High):** An autonomous agent could agree to prices above budget, late delivery, or unapproved payment terms. *Mitigation:* Enforce hard buyer limits deterministically outside free-form model text and require mandatory human approval before any award.
  3. **Scope creep into full S2P / helpdesk (Medium):** Expanding into employee chat intake, vendor onboarding, billing, or ERP connectors dilutes core engineering depth. *Mitigation:* Maintain strict v1 exclusions below.
  4. **Run reliability and API cost spikes (Medium):** Multi-round, multi-vendor negotiations can loop or consume excessive tokens. *Mitigation:* Cap maximum negotiation rounds and enforce deterministic termination states.

## Initial scope and exclusions

- **Smallest coherent workflow (Approved v1 MVP):**
  1. Procurement Buyer enters structured purchase requirements (item details, quantity, target and maximum budget, maximum delivery days, acceptable payment terms, and vendor shortlist).
  2. System initializes buyer guardrails and runs parallel multi-round quote collection and negotiation against AI-simulated vendor personas (or an optional live human demo vendor).
  3. Buyer agent evaluates offers across **Price + Delivery Lead Time + Payment Terms**, submits bounded counter-offers, and detects convergence or walk-away states.
  4. System pauses at a mandatory **human-in-the-loop** checkpoint presenting a ranked comparison, full negotiation transcript, and guardrail check summary; human buyer approves, rejects, or overrides the final award.
- **Explicit exclusions (Out of scope for v1):**
  - Employee helpdesk chat intake, vague request triage, and multi-department manager approval routing
  - Legal contract drafting, redlining, and e-signatures
  - Vendor KYC/onboarding, invoicing, 3-way matching, and payment execution
  - Live production integrations with ERPs (SAP, Oracle, Coupa, NetSuite)
  - Real outbound email/SMS dispatch to external companies
  - Auto-awarding purchases without explicit human approval

## Success measures

*(All v1 metrics below are synthetic benchmark/proxy measures for portfolio verification, clearly separated from real-world outcomes. No fabricated baselines or customer results are claimed.)*

| Measure | Type | Definition & Measurement Method | Target | Timeframe |
|---|---|---|---|---|
| **Policy & guardrail compliance rate** | Proxy / Benchmark | % of recommended or finalized deals strictly obeying buyer max budget, max delivery days, and allowed payment terms across automated test scenarios | **100%** | v1 release evaluation |
| **Clean negotiation completion rate** | Proxy / Benchmark | % of valid simulated RFQ runs terminating cleanly (converged deal or explicit walk-away within max rounds without stalling/looping) | **>= 90%** | v1 release evaluation |
| **Full audit & replay coverage** | Proxy / Benchmark | % of negotiation outcomes traceable to recorded round-by-round messages, utility scoring, and guardrail check records | **100%** | v1 release evaluation |
| **Multi-term utility / savings delta** | Proxy / Benchmark | Average % improvement in price and composite utility score from Round 1 quote to final offer across standardized vendor personas | **TBD** *(calibrate against baseline personas)* | v1 evaluation setup |
| **Real buyer time saved & spend reduction** | Real-world outcome | Actual hours saved per RFQ, realized spend savings vs. historical invoices, and buyer trust/acceptance rate | **TBD** *(requires live user validation)* | Post-v1 / TBD |

## Decisions and unresolved questions

- **Confirmed inputs:**
  - Aerchain (`https://aerchain.io/`) serves as domain inspiration.
  - Portfolio objective targets AI Engineer and Python Backend Engineer roles.
- **Approved product decisions:**
  1. **Core wedge:** Autonomous Tail-Spend Quote Collection & Negotiation (rather than full S2P or intake-only triage).
  2. **Primary user & authority:** Procurement Buyer / Operations Manager, with mandatory human approval on every final deal.
  3. **Vendor participation:** Hybrid mode (AI-simulated vendor personas + optional live human vendor mode for interactive demos).
  4. **Negotiation scope:** Multi-term trade-offs across Price, Delivery Lead Time, and Payment Terms.
  5. **Helpdesk exclusion:** Employee Helpdesk Chat stays out of v1 to protect core negotiation depth and avoid role/routing bloat.
- **Deferred items (safe for later phases):**
  - Exact software requirements (PRD/SRS), system architecture (HLD/LLD), database schema, API contracts, UI form factor, and technology stack (Phase 2+).
  - Exact synthetic benchmark savings percentage targets (to be calibrated when building evaluation scenarios).
  - Potential v2 additions (such as a lightweight buyer text-to-form helper or employee intake front door).
- **Blockers:** None blocking transition to Phase 2 (Requirements), provided the stated assumptions and synthetic-vendor simulation boundaries remain documented.
- **Recommended next validation action:** Inspect 2–3 real-world tail-spend/MRO RFQ examples or practitioner discussions to sanity-check realistic payment-term trade-offs (e.g., Net-15 vs. Net-30 vs. Net-60) before finalizing evaluation rules.
