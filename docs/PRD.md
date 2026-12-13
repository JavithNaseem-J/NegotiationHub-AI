# Product Overview Reference & Requirements Document (PRD)

> Status: Approved for Requirements
> Target release: V1 (Milestone 1: Core Negotiation App; Milestone 2: 3D Landing Showcase)
> Requirements revision: 1.1
> Review date: 2026-11-28
> Upstream reference: [product-overview.md](./product-overview.md) (Approved for discovery)

## Product goals and non-goals

### Goals (V1)
- **`G-01` Automate tail-spend quote collection and multi-term negotiation:** Enable a buyer to run multi-round vendor negotiations across **Price, Delivery Lead Time, and Payment Terms** with deterministic guardrail enforcement.
- **`G-02` Keep humans in final commercial control:** Require explicit human approval (or rejection/override) before any deal is awarded, backed by a complete, replayable message and rule-check audit log.
- **`G-03` Showcase production-minded AI + Python backend engineering:** Deliver a sleek, modern 4-screen Core App (`Milestone 1`) decoupled behind a clean API contract so the frontend can be redesigned independently without rewriting the negotiation engine.
- **`G-04` Provide a modern public portfolio entry point:** Deliver a separate 3D/animated Landing Showcase (`Home`, `About`, `Working Process`) with a direct `See Demo` redirect into the Core App (`Milestone 2`, built strictly after `Milestone 1` passes verification), operating within `$0` cloud free-tier constraints.

### Non-goals (V1)
- **`NG-01`** Full enterprise Source-to-Pay (S2P) coverage (vendor KYC/onboarding, invoicing, 3-way matching, payments, or SAP/Oracle/Coupa sync).
- **`NG-02`** Employee helpdesk chat intake, vague request triage, or multi-department manager approval routing.
- **`NG-03`** Legal contract drafting, redlining, e-signatures, or outbound real-world emails/SMS to external companies.
- **`NG-04`** Split-order awards across multiple winners for a single RFQ (deferred to V2).
- **`NG-05`** Multi-user authentication, RBAC, and multi-page enterprise admin spend-analytics suites (deferred to V2).

## Users and needs

| User / Stakeholder | Role in V1 | Core Needs |
|---|---|---|
| **Procurement Buyer / Operations Manager** *(Primary)* | Defines purchase limits, launches RFQs, reviews live rounds, approves/rejects final deal (or adjusts limits after "No Deal") | Fast quote turnaround, strict protection against budget/deadline violations, clear trade-off comparison, full decision reasoning |
| **Simulated AI Vendor Agents** *(Secondary — Automated)* | Represent competing suppliers with private floor prices, lead times, and negotiation styles | Realistic pushback, multi-term counter-offers (e.g., faster delivery or shorter payment terms for price concessions), clean walk-away when limits break |
| **Live Human Demo Vendor** *(Secondary — Interactive)* | Optional human user (e.g., demo presenter or reviewer) taking over one vendor seat live | Simple vendor chat/offer screen showing the buyer agent's current offer and letting a human send real counter-offers |
| **Technical Hiring Reviewer** *(Portfolio Evaluator)* | Evaluates AI Engineer / Python Backend Engineer quality | Zero-friction `See Demo` flow, modern showcase + app UI, transparent agent reasoning, verifiable rule compliance, replayable logs |

## User journeys and use cases

### `UC-01`: 1-Click Preloaded Demo (First-Run Experience)
1. **Trigger:** Reviewer opens the Core App (directly or via `See Demo` from the Landing Showcase) with zero login barrier.
2. **Flow:** Reviewer selects a built-in tail-spend scenario pre-wired with diverse AI vendor personas and clicks **Run Demo**.
3. **Outcome:** System transitions to the Live Negotiation Feed and completes a multi-round negotiation within documented free-tier rate limits. *(Detailed rules: [SRS.md](./SRS.md) `FR-01`, `FR-12`.)*

### `UC-02`: Custom 5-Field RFQ Launch
1. **Trigger:** Buyer opens **New RFQ** in the Core App.
2. **Flow:** Buyer fills 5 structured inputs (Item & Quantity, Target & Max Budget, Max Delivery Days, Preferred/Allowed Payment Terms, and 2–4 Vendors with optional 1-seat Live Human toggle) plus a scoring preset (`Lowest Cost`, `Balanced`, `Fastest Delivery`) or custom weights totaling 100%, then starts the run.
3. **Outcome:** System validates buyer constraints and starts parallel vendor negotiations (`FR-02`, `FR-03`).

### `UC-03`: Live Multi-Round Negotiation & Live Human Vendor Seat
1. **Trigger:** An RFQ enters active negotiation.
2. **Flow:** System runs bounded parallel rounds (max 5 rounds per vendor) and streams live updates (`Negotiating`, `Converged`, `Walked Away`, `Invalid/Blocked`, `Timed Out`). If a seat is assigned to Live Human Vendor, the reviewer opens the **Vendor Seat** screen and submits counter-offers within the 3-minute per-turn window.
3. **Outcome:** All vendor threads reach deterministic terminal states (`FR-03`, `FR-04`, `FR-05`, `FR-06`).

### `UC-04`: Ranked Comparison, Mandatory Approval, or "No Deal" Recovery
1. **Trigger:** All active vendor threads finish.
2. **Flow (Compliant offers >= 1):** System pauses in `Pending Approval` showing 1 primary winner recommendation, ranked runner-up offers, savings/utility breakdown vs. Round 1, and full audit log. Buyer clicks **Approve Deal**, **Switch Compliant Vendor & Approve**, or **Reject All**.
3. **Alternative (`No Deal` — 0 compliant offers):** System never bends hard limits; it stops in `No Deal`, shows closest offers with exact failed rules highlighted, and lets the buyer adjust limits and re-run (`FR-07`, `FR-08`, `FR-09`, `FR-10`).

### `UC-05`: Public Landing Showcase & `See Demo` Redirect (`Milestone 2`)
1. **Trigger:** Visitor opens the public Landing Site.
2. **Flow:** Visitor explores `Home`, `About`, and `Working Process` pages featuring modern 3D/animated visuals (or a clean static/2D fallback when WebGL is unsupported) and clicks **`See Demo`**.
3. **Outcome:** Visitor is redirected directly into the Core Negotiation App (`UC-01` / `UC-02`) without login friction (`FR-11`).

## Product capabilities and priorities

*(Product-level capability map across V1 milestones; software decomposition waits for System Design.)*

| ID | Capability | Goal Link | Priority | Milestone | Description |
|---|---|---|---|---|---|
| `CAP-01` | **Preloaded Demo Scenarios & Personas** | `G-01`, `G-03` | Must (P0) | Milestone 1 | Built-in tail-spend RFQ presets and distinct AI vendor personas launchable in 1 click without setup. |
| `CAP-02` | **5-Field Custom RFQ Creation** | `G-01` | Must (P0) | Milestone 1 | Structured RFQ creation capturing 5 buyer inputs plus scoring preset or custom weight split. |
| `CAP-03` | **Bounded Multi-Term Negotiation Engine** | `G-01` | Must (P0) | Milestone 1 | Stateful multi-round buyer-vendor negotiation balancing Price, Delivery Lead Time, and Payment Terms (depends on `CAP-01`/`CAP-02`). |
| `CAP-04` | **Deterministic Policy Guardrails** | `G-01`, `G-02` | Must (P0) | Milestone 1 | Hard buyer rules enforced in deterministic code outside LLM text generation (depends on `CAP-03`). |
| `CAP-05` | **Single-Winner Ranking & Mandatory Approval** | `G-02` | Must (P0) | Milestone 1 | Ranks compliant offers into 1 recommended winner and requires explicit human click to finalize (depends on `CAP-04`). |
| `CAP-06` | **Clean "No Deal" Fallback & Re-run** | `G-02` | Must (P0) | Milestone 1 | Terminates safely when 0 offers pass guardrails, explains rule failures, and allows limit adjustment and retry (depends on `CAP-04`). |
| `CAP-07` | **Full Replayable Audit Log** | `G-02`, `G-03` | Must (P0) | Milestone 1 | Persists every round message, parsed offer, utility breakdown, rule check, and human decision (depends on `CAP-03`–`CAP-06`). |
| `CAP-08` | **Sleek 4-Screen Core App Frontend** | `G-03` | Should (P1) | Milestone 1 | Modern SaaS UI (`Demo / New RFQ`, `Live Feed`, `Compare & Approve`, `Live Vendor Seat`) decoupled behind API contracts (depends on `CAP-01`–`CAP-07`). |
| `CAP-09` | **Interactive Live Human Vendor Mode** | `G-03` | Should (P1) | Milestone 1 | Lets a human control 1 vendor seat live against the buyer agent with bounded turn timeout (depends on `CAP-03`, `CAP-08`). |
| `CAP-10` | **V2 Backlog (Out of V1)** | — | Deferred (P2) | V2 | Buyer natural-language "Text-to-Form" RFQ helper, spend analytics charts, split-order multi-winner awards, user auth/RBAC, employee helpdesk intake, ERP integrations. |
| `CAP-11` | **Public 3D Landing Showcase & Demo Redirect** | `G-04` | Should (P1) | Milestone 2 | Separate public frontend (`Home`, `About`, `Working Process`, modern 3D/animated visuals, `See Demo` -> Core App) built strictly after Milestone 1 passes (depends on `CAP-08`). |

## MVP scope and exclusions

### Included in V1
- **Build sequence (Strict Gate):** **Milestone 1** (AI Negotiation Backend + Sleek 4-Screen Core App) must pass verification before **Milestone 2** (3D Landing Showcase) starts.
- **Core wedge:** Autonomous tail-spend quote collection and multi-term negotiation (Price, Delivery Lead Time, Payment Terms).
- **UI surfaces:** Two decoupled web frontends—Core 4-Screen App (Milestone 1) and 3D Landing Showcase (`Home`, `About`, `Working Process`, `See Demo` redirect — Milestone 2), both communicating cleanly over documented backend contracts so UI styling remains redesignable.
- **First-run & abuse protection:** Zero login wall for demo reviewers, protected by IP/daily run rate limits (`FR-12`) to safeguard `$0` free-tier AI quota.
- **Award model:** Single winning vendor per RFQ; mandatory human-in-the-loop sign-off; strict `No Deal` stop when rules fail.

### Explicitly Excluded from V1 (`NG-01`–`NG-05` / V2 Backlog)
- Employee self-service helpdesk chat intake and manager approval routing.
- Multi-page enterprise admin portals (spend analytics charts, vendor directory CRUD, role settings).
- Natural-language buyer text-to-form parser, split-order awards, and user registration/RBAC (`CAP-10`).
- Legal contract generation/redlining, KYC/onboarding, invoicing, payments, real outbound emails, and ERP sync (SAP/Oracle/NetSuite/Coupa).

## Success metrics and measurement

*(All V1 targets are synthetic benchmark and product-readiness measures; real-world buyer outcomes remain out of scope / TBD until live user studies. No live customer data or fabricated baselines exist.)*

| Metric | Type | Definition & Measurement Method | V1 Target |
|---|---|---|---|
| **Hard guardrail compliance** | Proxy / Automated Test | % of recommended or approved awards obeying max budget, max delivery days, and allowed payment terms across automated scenarios | **100%** |
| **Clean termination rate** | Proxy / Automated Test | % of valid negotiation runs ending cleanly (`Pending Approval` or `No Deal` / `Walked Away`) within max rounds under normal free-tier limits | **>= 90%** |
| **Audit & replay completeness** | Proxy / Automated Test | % of runs storing complete round transcripts, parsed offers, utility scores, rule checks, and human decisions | **100%** |
| **Multi-term utility / price improvement** | Proxy / Synthetic Benchmark | Median % utility/price improvement from Round 1 opening quote to final compliant offer across standardized cooperative/flexible vendor personas (excluding hard walk-away scenarios) | **>= 5%** *(proposed synthetic test target; calibrate in evaluation setup)* |
| **1-Click demo launch usability** | Product Readiness | Time from clicking `See Demo` (or opening Core App) to launching a live multi-vendor negotiation | **<= 60 seconds** (0 account setup) |
| **Real-world buyer savings & time saved** | Real-world Outcome | Actual hours saved per RFQ and realized spend reduction vs. historical invoices | **TBD** *(requires external user testing)* |

## Dependencies and assumptions

- **Scope alignment note with Discovery:** [product-overview.md](./product-overview.md) defines the tail-spend negotiation wedge and core buyer/vendor workflow. Adding `CAP-11` (Milestone 2 Showcase Landing Site) extends only the public showcase entry surface while preserving the core problem, target actors, and non-S2P exclusions.
- **Zero-cost (`$0`) cloud-native constraint:** Hosting, database, AI inference, and observability must operate within `$0` cloud free tiers, accepting free-tier rate limits and cold-start wakes.
- **Decoupled API/UI boundary:** Frontends contain zero negotiation/guardrail logic so visual redesigns do not require rewriting core backend logic.
- **Synthetic validation boundary:** AI vendor personas are sandboxed simulations and do not represent measured enterprise supplier behavior or market validation.

## Open questions and change history

### Non-Blocking Deferred Items
- **To `docs/design/` (Phase 3 `/design`):** Specific cloud hosting platforms, database provider, LLM inference provider/model, backend/frontend frameworks, API schemas, and 3D component strategy.
- **To `docs/testing-and-evaluation.md`:** Standardized benchmark persona definitions and calibration dataset for the `>= 5%` synthetic benchmark target.

### Change History
- **2026-11-28 (rev 1.1):** Formalized under `/spec` product mode: added Goal/Use-Case IDs (`G-01`–`G-04`, `UC-01`–`UC-05`), `CAP-11` (Milestone 2 3D Landing Showcase + `See Demo` redirect, built after Core App), `$0` free-tier constraint & abuse rate-limit alignment, proposed `>= 5%` synthetic benchmark target on flexible personas, and matching revision header for root `SPEC.md` compatibility bridge.
- **2026-11-28 (rev 1.0):** Initial PRD V1 approved following discovery ([product-overview.md](./product-overview.md)) and requirements interview.
