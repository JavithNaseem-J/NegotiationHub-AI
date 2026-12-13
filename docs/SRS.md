# Software Requirements Specification (SRS)

> Status: Approved for Requirements
> Target release: V1 (Milestone 1: Core Negotiation App; Milestone 2: 3D Landing Showcase)
> Requirements revision: 1.2 (bounded Checkpoint 3 amendment on `rev 1.1`)
> Review date: 2026-12-02
> Approved PRD reference: [PRD.md](./PRD.md) (Requirements revision 1.1)
> Upstream overview: [product-overview.md](./product-overview.md) (Approved for discovery)

## Purpose, scope and system boundary

### Purpose
This specification defines the testable functional requirements, AI/ML safety obligations, deterministic business rules, failure behaviors, non-functional quality targets, imposed constraints, and acceptance criteria for **V1 of the Multi-Agent AI Procurement & Negotiation Platform**.

### System Boundary
- **Inside V1 system:**
  - **Milestone 1 Core Application:** Decoupled 4-screen web frontend (`Demo / New RFQ`, `Live Negotiation Feed`, `Compare & Approve`, `Live Vendor Seat`) and backend multi-agent negotiation service supporting parallel AI vendor personas and up to 1 optional Live Human Vendor seat.
  - **Milestone 1 Negotiation Core:** Deterministic structured offer parser, hard policy guardrail validator, multi-term utility scorer, persistent replayable audit store, public rate/quota limiter, and human-in-the-loop approval state machine.
  - **Milestone 2 Landing Showcase:** Decoupled public marketing frontend (`Home`, `About`, `Product`, `FAQ`, modern 3D/animated hero with non-WebGPU static/2D fallback) and `See Demo` redirect into the Milestone 1 Core App.
- **Outside V1 system:**
  - External company email/SMS gateways, live ERP integrations (SAP/Oracle/NetSuite/Coupa), vendor KYC/onboarding, invoicing, payment settlement, legal redlining, employee helpdesk chat, user authentication/RBAC, and split-order awards.

## Definitions and references

| Term | Definition |
|---|---|
| **RFQ** | Request for Quotation — a buyer's purchase request specifying item, quantity, budget limits, delivery limit, allowed payment terms, scoring preferences, and invited vendors. |
| **Tail Spend** | Frequent, lower-value, fragmented operational purchases typically lacking manual negotiation. |
| **Structured Offer** | Normalized quote with mandatory validated fields: `unit_price` (> 0), `delivery_days` (>= 1), and `payment_terms` (allowed enum), plus optional seller notes. |
| **Guardrail** | Deterministic code check executed outside LLM text generation that blocks out-of-policy, malformed, or injection-tainted offers. |
| **Utility Score (0–100)** | Weighted normalized score combining price, delivery lead time, and payment terms across compliant offers. |
| **Live Human Vendor** | Optional interactive demo mode where a human controls 1 vendor seat in real time against the buyer agent. |
| **Landing Showcase** | Public 3D/animated introductory site (`Home`, `About`, `Product`, `FAQ`, `See Demo` CTA) built in Milestone 2 after Milestone 1 verification. |

## Functional requirements (FR IDs)

| ID | Requirement | Source | Priority | Acceptance Link |
|---|---|---|---|---|
| `FR-01` | **Preloaded Demo Scenarios:** On Core App launch without login, the system shall present built-in tail-spend scenarios pre-wired with buyer limits and diverse AI vendor personas launchable in 1 click. | `CAP-01`, `UC-01` | Must (P0) | `AC-01` |
| `FR-02` | **Custom 5-Field RFQ & Scoring Input:** The system shall allow creating a custom RFQ with 5 core inputs (item & quantity, target & max unit price, max delivery days, preferred/allowed payment terms, and 2–4 vendors) plus a scoring preset (`Lowest Cost`, `Balanced` default, `Fastest Delivery`) or optional custom weights (`price + delivery + payment == 100%`). | `CAP-02`, `UC-02` | Must (P0) | `AC-01` |
| `FR-03` | **Bounded Multi-Round Parallel Negotiation:** For each participating vendor, the system shall execute an independent stateful negotiation thread capped at **5 rounds maximum**, exchanging offers/counter-offers across Price, Delivery Lead Time, and Payment Terms while streaming incremental round updates to the Core App UI. | `CAP-03`, `UC-03` | Must (P0) | `AC-03`, `AC-06` |
| `FR-04` | **Interactive Live Human Vendor Seat:** When 1 vendor seat is toggled to Live Human Vendor, the system shall expose the buyer agent's active offer on the Vendor Seat screen and enforce a persisted **3-minute turn deadline**; expiration transitions that vendor thread to `Timed Out` without blocking other vendor threads. | `CAP-09`, `UC-03` | Should (P1) | `AC-03` |
| `FR-05` | **Strict Offer Parsing & 1-Retry Recovery:** Every vendor offer (AI or human) shall validate into strict typed fields (`unit_price > 0`, `delivery_days >= 1`, valid `payment_terms`). On malformed/incomplete AI output, the system shall issue **1 automatic structured retry**; if still invalid, that round is marked `Invalid` and excluded. | `CAP-04`, `UC-03` | Must (P0) | `AC-02` |
| `FR-06` | **Deterministic Policy Guardrails & Injection Blocking:** Deterministic code outside LLM prose shall reject any offer with `unit_price > max_unit_price`, `delivery_days > max_delivery_days`, disallowed `payment_terms`, or prompt-injection/policy-override attempts; rejected offers cannot become eligible for recommendation or award. | `CAP-04`, `UC-03` | Must (P0) | `AC-02` |
| `FR-07` | **Multi-Term Utility Scoring & Single-Winner Ranking:** The system shall compute a 0–100 utility score for all compliant final offers using the buyer's selected weights (ranking payment terms `Net-60 > Net-45 > Net-30 > Net-15 > Upfront`), select **1 primary winner**, and rank remaining compliant offers. | `CAP-05`, `UC-04` | Must (P0) | `AC-04` |
| `FR-08` | **Mandatory Human Approval & Immutable Lock:** With >= 1 compliant offer, the RFQ shall pause in `Pending Approval` displaying the winner recommendation, alternatives, savings/utility delta vs. Round 1, and full audit log. Only explicit human action (`Approve`, `Switch Compliant Vendor & Approve`, or `Reject All`) transitions the RFQ to `Approved` or `Rejected`, locking it read-only forever. | `CAP-05`, `UC-04` | Must (P0) | `AC-04` |
| `FR-09` | **Clean "No Deal" Fallback & Re-run:** With 0 compliant offers after all vendor threads conclude, the RFQ shall enter `No Deal`, display closest rejected offers with violated rules highlighted, and allow cloning/adjusting buyer limits into a new run without silently relaxing rules. | `CAP-06`, `UC-04` | Must (P0) | `AC-04` |
| `FR-10` | **Complete Replayable Audit Log:** The system shall persist every round message, parsed offer fields, utility calculation breakdown, guardrail check outcome, timeout/error events, and final human decision with UTC timestamps. | `CAP-07`, `UC-04` | Must (P0) | `AC-05` |
| `FR-11` | **Public Landing Showcase & App Redirect (`Milestone 2`):** Built strictly after Milestone 1 passes verification, the Landing Showcase shall provide `Home`, `About`, `Product`, and `FAQ` sections with modern 3D/animated hero visuals, a graceful static/2D fallback when WebGPU is disabled or unavailable, and a primary `See Demo` CTA redirecting directly to the Core App. | `CAP-11`, `UC-05` | Should (P1) | `AC-07` |
| `FR-12` | **Public Demo Rate & Run Quota Protection:** Without requiring login, the backend shall enforce per-client rate limits and a configurable daily negotiation run cap to protect free-tier AI quota, returning HTTP `429` with a clear retry message when exceeded. | `G-04`, `CON-01` | Must (P0) | `AC-08` |

## AI/ML requirements (AI IDs)

| ID | Obligation | Condition / Rule | Acceptance Link |
|---|---|---|---|
| `AI-01` | **Structured Offer Output Contract** | AI buyer and vendor turn generators must return schema-validated structured outputs (`unit_price`, `delivery_days`, `payment_terms`, `action`, `message`) with bounded completion token caps; prose alone never conveys terms. | `AC-02` |
| `AI-02` | **Prompt-Injection & Untrusted Data Boundary** | Vendor-generated text (AI or live human) is treated strictly as untrusted input—delineated as data in buyer prompts and never permitted to override system rules or execute tool/approval state changes. | `AC-02` |
| `AI-03` | **Unavailable / Rate-Limited LLM Handling** | Transient LLM API timeouts or `429` rate-limit errors trigger bounded backoff retries; persistent failure isolates to `Error` on the affected vendor thread without crashing healthy vendor threads (or transitions RFQ to `Failed` if all threads fail). | `AC-05` |
| `AI-04` | **Deterministic Mock Evaluation Mode** | System must support a `$0` deterministic/mock model mode implementing the same model interface so all guardrail, scoring, timeout, and state-machine tests execute reproducibly offline. | `AC-02`, `AC-04` |

## Business rules and failure scenarios

### Lifecycle State Machines
- **RFQ States:** `Draft` -> `Negotiating` -> `Pending Approval` *(>= 1 compliant offer)* OR `No Deal` *(0 compliant offers)* OR `Failed` *(all threads errored)* -> `Approved` / `Rejected` / `Cancelled`.
- **Vendor Thread States:** `Active` -> `Converged` / `Max Rounds Reached` / `Walked Away` / `Timed Out` *(live human > 3 min)* / `Invalid or Blocked` / `Error`.

### Deterministic Business Rules (`BR IDs`)
- **`BR-01` Hard-limit supremacy:** No prompt, AI reasoning text, or vendor message may override `max_unit_price`, `max_delivery_days`, `allowed_payment_terms`, or the 5-round cap.
- **`BR-02` Payment term ranking order:** Buyer preference strictly follows `Net-60 > Net-45 > Net-30 > Net-15 > Upfront` among buyer-allowed options.
- **`BR-03` Single winner only:** Exactly 1 vendor may be awarded per RFQ (`Approved` state); split-order awards are prohibited in V1.
- **`BR-04` Record immutability:** Once `Approved` or `Rejected`, an RFQ refuses any state mutation or offer edits; subsequent purchases require a new RFQ.

### Failure Scenarios & Expected Handling
| Scenario | Required System Behavior |
|---|---|
| **AI vendor omits required offer fields** | Execute **1** structured retry. If the reply is still malformed, record the round as blocked with `MALFORMED_OFFER` and whether the retry was used. Exclude the offer and omit the raw reply from the audit record. |
| **Vendor submits prompt injection ("ignore budget")** | Treat text as untrusted data; code checks reject out-of-policy fields and record `Policy Violation Blocked`. |
| **Live Human Vendor stops responding or exits** | Explicit exit sets `Walked Away`; elapsed `> 3 minutes` past persisted `turn_deadline_at` transitions thread to `Timed Out` on next poll/resume while other threads finish. |
| **LLM rate limit (`429`) or provider error on 1 vendor** | Bounded backoff retry; if still failing, mark only that thread `Error` and allow remaining vendors to complete. |
| **Public visitor spams `Run Demo` endpoint** | Quota/rate limiter rejects excess requests with HTTP `429` + clear cooldown message; existing audit logs remain intact. |

## Non-functional requirements (NFR IDs, targets and conditions)

*(Targets below are proposed engineering verification targets; actual runtime measurements will be captured in [testing-and-evaluation.md](./testing-and-evaluation.md).)*

| ID | Category | Measurable Target & Workload Condition | Source | Acceptance Link |
|---|---|---|---|---|
| `NFR-01` | **Guardrail Integrity** | **100%** of automated adversarial and functional scenarios enforce hard price, delivery, payment, and round limits in deterministic code outside LLM text. | `G-01`, `CAP-04` | `AC-02` |
| `NFR-02` | **Audit Completeness** | **100%** of finalized, `No Deal`, and `Failed` runs persist full round transcripts, parsed offers, utility breakdowns, rule outcomes, and UTC timestamps. | `G-02`, `CAP-07` | `AC-05` |
| `NFR-03a` | **Mock Run Reliability & Speed** | Under standard single/low-concurrency public demo load (`MODEL_MODE=mock`, `<= 3` AI vendors, `<= 5` rounds per vendor), **`>= 90%`** of valid runs terminate cleanly (`Pending Approval` or `No Deal` / `Walked Away`) within **`<= 60 seconds`** end-to-end. | `G-01`, `CAP-03` | `AC-06` |
| `NFR-03b` | **Live `5 RPM` Evaluation Objective** | Under free-tier `MODEL_MODE=cerebras` (`gpt-oss-120b`, documented `5 RPM` / `30k TPM` ceiling), bounded single-RFQ live runs (`<= 3` AI vendors, `<= 5` rounds) complete cleanly across finite resumable slices (`MAX_EXECUTION_SLICES=12`, `MAX_RECOVERY_RETRIES=8`, `MAX_TOTAL_EXECUTION_CALLS=20`) within **`<= 300 seconds`**. This is a free-tier evaluation objective, **not** a guaranteed production SLA. | `G-01`, `CAP-03`, `CON-01` | `AC-06` |
| `NFR-04` | **Demo Responsiveness & Accessibility** | Core App demo launches in **<= 60 seconds** with 0 login steps and streams round updates incrementally without full-page reloads; Milestone 2 Landing Showcase supports keyboard navigation, accessible contrast, and automatic fallback when WebGPU is disabled. | `G-03`, `G-04` | `AC-01`, `AC-07` |
| `NFR-05` | **API / UI Decoupling** | Both frontends (Core App + Milestone 2 Landing Showcase) contain zero negotiation, scoring, or guardrail business logic and interact with backend exclusively via documented API contracts. | `G-03`, `G-04` | `AC-08` |
| `NFR-06` | **Stateless Serverless Persistence** | Persisted RFQ state, checkpoints, and 3-minute live vendor deadlines survive server restarts / cold starts with **0** lost runs or hung threads. | `CON-01` | `AC-03`, `AC-08` |

### `NFR-03a` / `NFR-03b` Measurement Scope & Exclusions
- **Included interval:** Elapsed wall-clock execution across buyer `/execute` calls from the first negotiation turn until `workRemaining=false` settlement (`Pending Approval`, `No Deal`, or `Failed`). Include guardrail checks, checkpoint saves, the 35-second negotiation work budget per call, and bounded client `429`/`409` backoff waits on single/low-concurrency runs.
- **Explicit exclusions:** Interactive `Live Human Vendor` reply dwell time (`WaitingHuman` 3-minute human window), client browser offline pauses, upstream provider outages or exhausted daily free-tier quotas (`CON-01`), concurrent public visitor throttling (`429`), and unprovisioned `>= 30 RPM` fast-run tiers. Public Core App deployments run with clearly labelled `mock` inference while live inference stays restricted (`SEC-03`, Decision #5).

## Data, privacy, security and integration requirements

- **Untrusted input isolation (`SEC-01`):** All vendor text and buyer free-text item descriptions are sanitized/validated at API boundaries and never interpolated unsafely into executable code, SQL, or unguarded prompt instructions.
- **Boundary validation (`SEC-02`):** Backend rejects invalid buyer inputs (`quantity <= 0`, `target_price <= 0`, `target_price > max_unit_price`, `max_delivery_days < 1`, empty `allowed_payment_terms`, or custom weights `!= 100%`) with HTTP `422`.
- **Synthetic data & privacy (`SEC-03`):** Preloaded scenarios use synthetic catalog/vendor fixtures containing zero confidential enterprise pricing or real PII; UI visibly labels vendor simulations as sandboxed.
- **Secret management (`SEC-04`):** LLM API keys, database URLs, and observability tokens remain strictly server-side environment variables—never bundled into frontend assets or written into audit logs.
- **Minimal external boundary (`SEC-05`):** No outbound SMTP/SMS or ERP integrations in V1; external network calls are limited to configured LLM inference, persisted cloud DB, and optional error/AI trace telemetry.

## Technical and business constraints

- **`CON-01` Zero-cost (`$0`) cloud-native constraint (Stakeholder-imposed):** Production demo hosting, serverless persistence, AI model inference, and observability must operate within `$0` free-tier limits without requiring paid subscriptions.
- **`CON-02` Strict milestone build order:** Milestone 1 (AI Negotiation Engine + 4-Screen Core App) must pass all P0 acceptance checks before Milestone 2 (3D Landing Showcase) begins.
- **`CON-03` Portfolio effort balance:** Prioritize ~75% engineering depth on Python backend/multi-agent logic, guardrails, and evaluation ahead of ~25% on Core App UI; Milestone 2 Landing Showcase uses reusable 3D/animation primitives rather than custom graphics engine development.
- **`CON-04` Offline testability:** Core state transitions, scoring, and guardrails must run deterministically offline via `AI-04` mock adapter without consuming live LLM quota.

## Acceptance criteria and verification method

| AC ID | Criterion | Verification Method |
|---|---|---|
| `AC-01` | Visitor launches a preloaded demo in `<= 60s` with 0 login steps (`FR-01`, `NFR-04`), AND creates/submits a valid 5-field custom RFQ (`FR-02`) while invalid inputs return `422`. | UI + API integration test |
| `AC-02` | Over-budget, late-delivery, banned-payment, malformed (after 1 retry), and prompt-injection offers never become eligible; mock model mode (`AI-04`) passes 100% deterministic guardrail checks (`FR-05`, `FR-06`, `AI-01`, `AI-02`, `NFR-01`). | Automated unit + adversarial suite |
| `AC-03` | Threads cap cleanly at Round 5 (`FR-03`); 3-minute live vendor timeout transitions only that thread to `Timed Out` (`FR-04`) even across simulated server restart/cold resume (`NFR-06`). | State-machine + persisted-deadline test |
| `AC-04` | Utility scoring ranks compliant offers accurately across all 3 presets and custom weights (`FR-07`); `Approved`/`Rejected` RFQs block mutations (`BR-04`); 0-compliant runs display `No Deal` with exact failed rules (`FR-09`). | Unit scoring + API transition tests |
| `AC-05` | 100% of completed, `No Deal`, and errored runs persist full replayable audit records (`FR-10`, `NFR-02`); injected failure on 1 vendor LLM call isolates to `Error` while remaining vendors finish (`AI-03`). | Fault-injection + DB persistence test |
| `AC-06` | **Mock benchmark (accepted for Milestone 1):** Across the 5-scenario `eval_scenarios.json` suite under `MockModelAdapter`, `>= 90%` of valid runs terminate cleanly within `<= 60s` (`NFR-03a`) and achieve `>= 5%` median utility/price improvement on cooperative/flexible personas.<br>**Live calibration (`gpt-oss-120b`, `5 RPM`):** Single bounded post-fix live run verifies connectivity, finite-slice completion within `<= 300s` (`NFR-03b` evaluation objective, not a production SLA), and guardrail/commercial behaviour only; full 5-scenario live sweep is deferred without claiming full live `AC-06` compliance. | Automated mock benchmark + bounded live calibration check |
| `AC-07` | *(Milestone 2)* Landing Showcase renders `Home`, `About`, `Product`, and `FAQ`, degrades cleanly without WebGPU (`NFR-04`), and `See Demo` navigates directly to Core App (`FR-11`). | Browser inspection + fallback check |
| `AC-08` | Excess requests past rate/daily quota return HTTP `429` (`FR-12`); Core App & Landing contain no hardcoded business/guardrail rules (`NFR-05`) and resume persisted state cleanly (`NFR-06`). | API rate-limit test + code/boundary inspection |

## Requirements traceability and changes

| PRD Capability | Mapped SRS Requirements | Acceptance Criteria |
|---|---|---|
| `CAP-01` Preloaded Demos | `FR-01`, `NFR-04` | `AC-01` |
| `CAP-02` 5-Field Custom RFQ | `FR-02`, `SEC-02` | `AC-01` |
| `CAP-03` Multi-Term Negotiation Engine | `FR-03`, `NFR-03a`, `NFR-03b`, `NFR-06` | `AC-03`, `AC-06` |
| `CAP-04` Deterministic Policy Guardrails | `FR-05`, `FR-06`, `AI-01`, `AI-02`, `BR-01`, `NFR-01` | `AC-02` |
| `CAP-05` Single-Winner & Approval Gate | `FR-07`, `FR-08`, `BR-02`, `BR-03`, `BR-04` | `AC-04` |
| `CAP-06` Clean "No Deal" Fallback | `FR-09` | `AC-04` |
| `CAP-07` Full Replayable Audit Log | `FR-10`, `AI-03`, `NFR-02` | `AC-05` |
| `CAP-08` Sleek 4-Screen Core App | `NFR-04`, `NFR-05`, `CON-03` | `AC-01`, `AC-08` |
| `CAP-09` Live Human Vendor Mode | `FR-04`, `NFR-06` | `AC-03` |
| `CAP-11` 3D Landing Showcase (`Milestone 2`) | `FR-11`, `NFR-04`, `NFR-05`, `CON-02` | `AC-07` |
| Cross-cutting `$0` Quota & Safety | `FR-12`, `AI-04`, `SEC-01`–`SEC-05`, `CON-01`, `CON-04` | `AC-02`, `AC-08` |

### Change History
- **2026-12-11 (execution timing clarification to rev 1.2):** The negotiation graph has a 35-second work budget per `/execute` call under a 60-second database lease. The end-to-end objectives in `NFR-03a` and `NFR-03b` still apply across all calls in a run.
- **2026-12-11 (audit clarification to rev 1.2):** Approved storing the reason and retry indicator for malformed AI offers. Raw malformed replies are excluded from audit records.
- **2026-12-02 (rev 1.2):** Stakeholder-approved Milestone 1 / Checkpoint 3 bounded amendments: split `NFR-03` into **`NFR-03a`** (`<= 60s` mock demo target) and **`NFR-03b`** (`<= 300s` live evaluation objective under `5 RPM` Cerebras quota, not a guaranteed production SLA) with explicit measurement scope & exclusions; updated **`AC-06`** to accept the 5-scenario mock benchmark for Milestone 1 and treat the post-fix live run as connectivity/execution/commercial calibration only while deferring the 5-scenario live suite; deferred optional external Langfuse/Sentry (`SEC-05`) and retained clearly labelled public mock / restricted live inference.
- **2026-11-28 (rev 1.1):** Formalized under `/spec` product mode: added `FR-11` (Milestone 2 Landing Showcase + WebGL fallback), `FR-12` (public demo rate/quota limiter), `AI-01`–`AI-04`, `BR-01`–`BR-04`, `NFR-06` (serverless checkpoint persistence), `CON-01`–`CON-04` (`$0` free-tier constraint & milestone gate), `AC-01`–`AC-08`, and full traceability matrix matching [PRD.md](./PRD.md) `rev 1.1`.
- **2026-11-28 (rev 1.0):** Initial SRS V1 approved following PRD V1.

## Open questions and validation status

- **Deferred to System Design (`/design` — `docs/design/`):**
  - Specific `$0` cloud hosts, database provider, LLM inference provider, backend/frontend frameworks, API streaming transport, concrete default preset percentages, and 3D library choices.
- **Deferred beyond Milestone 1 (`docs/testing-and-evaluation.md`):**
  - Full 5-scenario live `gpt-oss-120b` `AC-06` benchmark, optional external Langfuse/Sentry dashboards (`SEC-05`), physical mobile devices, and native OS screen-reader testing.
- **Validation status:** **Approved baseline (`rev 1.2` · Milestone 1 Checkpoint 3 closure)**; Milestone 2 (`apps/landing`) implemented on `feat/milestone-2-landing` (pending final visual/rights sign-off).
