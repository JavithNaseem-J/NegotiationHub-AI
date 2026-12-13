# Frontend Design Specification (`apps/app` Milestone 1)

> Status: Approved by User (`Option 2: Tailwind CSS v4 + Native HTML/ARIA`)
> Requirements revision: `1.1` ([PRD.md](../PRD.md), [SRS.md](../SRS.md))
> Backend & System Baseline: [HLD.md](./HLD.md) (`D1`), [LLD.md](./LLD.md), [API-contract.md](./API-contract.md), [security-design.md](../security-design.md)
> Implementation Scope: `apps/app/` Tasks 10–12 (Tailwind CSS v4 rewrite of Screen 1 + Screens 2, 3, and 4).

---

## 1. Content-First Design Principles (Anti-Slop Guardrails)

Derived from real procurement & treasury workflows inspected in browser (`mercury.com` demo, `pactum.com`, `linear.app`, `ramp.com/procurement`, `zip.com`) and mapped strictly to `CON-01`..`CON-04` and `NFR-05`:

1. **Zero invented client math (`NFR-05`):** All pricing scores (`priceScore`, `deliveryScore`, `paymentScore`, `compositeScore`), guardrail violations, winner rankings, and savings baselines come verbatim from `apps/api`. The frontend formats and renders server truth cleanly; it never re-implements scoring or rule checks.
2. **Pure light canvas, hairline structure:** White `#FFFFFF` page surface, `#F8FAFC` subtle panels, `1px` `#E2E8F0` borders, and high-contrast `#18181B` primary CTAs. Zero dark glow cards, decorative gradients, hero fluff, or filler copy (`Lorem ipsum`, `TBD`, `Vendor A`).
3. **Naked headline metrics above the fold (Mercury pattern):** Put key numbers (`Target Unit Price`, `Ceiling`, `Current Best Offer`, `Projected Savings`) in crisp tabular numerals (`font-variant-numeric: tabular-nums`) separated by whitespace and hairlines rather than heavy multi-nested dashboard cards.
4. **Single linear workflow rail (Pactum pattern):** Every screen anchors the user inside one clear stage indicator:
   `1. Setup RFQ` → `2. Live Negotiation` → `3. Compare & Decide` *(plus `4. Live Vendor Seat` utility route)*.
5. **Docked right rail on desktop (Linear pattern):** Screens 2 and 3 keep the buyer's locked rules (`Target`, `Ceiling`, `Deadline`, `Weights`) and chronological `Audit Log` visible beside the live stream and offer table without hiding them behind nested tabs or modals.

---

## 2. Screen Map, URLs & Refresh Survival

| Screen | URL Route | Trigger / Entry | Survives Browser Refresh (`F5`)? |
|---|---|---|---|
| **Screen 1 — Launch RFQ** | `/` | Initial entry or clicking `+ New RFQ` | Yes — reloads `GET /api/v1/health` + `GET /api/v1/demos`; draft custom inputs kept cleanly in form state until submitted |
| **Screen 2 — Live Stream** | `/?rfq=<rfqId>` | `POST /api/v1/rfqs/demo` (`201`) or `POST /api/v1/rfqs` (`201`), while `status` is `Draft` or `Negotiating` | Yes — reads `?rfq=` on mount, calls `GET /api/v1/rfqs/{id}`, renders saved rounds, and opens SSE `GET /api/v1/rfqs/{id}/stream?after_id=<lastAuditId>` if still `Negotiating`/`Draft` |
| **Screen 3 — Compare & Decide** | `/?rfq=<rfqId>` | Automatic transition from Screen 2 when `status` reaches `PendingApproval`, `NoDeal`, `Failed`, `Cancelled`, `Approved`, or `Rejected` | Yes — reads `?rfq=` and hydrates full `rankedOffers`, `threads`, `rounds`, and `events` from `GET /api/v1/rfqs/{id}` |
| **Screen 4 — Live Human Vendor Seat** | `/?rfq=<rfqId>&seat=<threadId>#token=<liveSeatToken>` | Clicking `Open Vendor Seat` inside Screen 2/3, or opening a shared vendor link | Yes — persists capability token in `sessionStorage` keyed by `accord:seat:<rfqId>:<threadId>` and strips `#token=` from the URL bar with `history.replaceState` after capture |

### Capability Token & Security Handling (`SEC`, `FR-04`)
- `POST /api/v1/rfqs` and `POST /api/v1/rfqs/demo` (`includeLiveHuman: true`) return `liveSeatThreadId` and `liveSeatToken` **only once** in the `201` response. Subsequent `GET /api/v1/rfqs/{id}` calls always return `liveSeatToken: null`.
- Never place `liveSeatToken` in URL query parameters (`?token=`) so browser history, reverse proxies, and server request logs do not capture it.
- Opening Screen 4 in the same browser stores the token under `sessionStorage["accord:seat:<rfqId>:<threadId>"]`; sharing across tabs appends `#token=<liveSeatToken>` (fragment never leaves the browser in HTTP requests), which Screen 4 stores in memory/`sessionStorage` and clears from the address bar immediately.
- If someone opens `/?rfq=<id>&seat=<threadId>` without a stored token, Screen 4 renders a single clean **`Enter Vendor Seat Token`** unlock input (`X-Vendor-Seat-Token`) before enabling reply submission.

---

## 3. Content & Priority Per Screen (Real Data Specification)

### Persistent Top Chrome (All 4 Screens)
- **Left:** `Accord` wordmark + thin subtitle (`Tail-Spend Procurement Workbench`).
- **Center (Desktop >= 960px):** Stage tracker (`1. Setup` · `2. Live Stream` · `3. Compare & Decide`). Clicking completed earlier stages switches read-only inspection or prompts `+ New RFQ` if already in a terminal record.
- **Right:**
  - Live service pill from `GET /api/v1/health`:
    - `200`: `API Online · Mock Mode` or `API Online · Cerebras GPT-OSS-120B`
    - `503` / loading: `Backend waking up…` (disables launch actions cleanly until `200`)
  - `+ New RFQ` secondary action (visible on Screens 2, 3, and Screen 4 buyer bar).

### Screen 1 — Launch RFQ (Preset Demo vs Custom 5-Field RFQ)
- **Primary Mode Switch:** `Preloaded Demos` *(default)* | `Custom 5-Field RFQ`.
- **Preloaded Demos View (`FR-01`):** Lists the 3 exact scenarios returned by `GET /api/v1/demos`:
  1. **`200 Ergonomic Mesh Office Chairs`** — Target `$160.00`, Ceiling `$180.00`, Max `14 days`, Preferred `NET_30`, Preset `BALANCED` (`50/30/20`). Opening quotes: `Alpha Office Supply` (`$184`, `9d`), `Swift Seating Co.` (`$179`, `5d`), `Apex Wholesale Group` (`$188`, `13d`).
  2. **`5,000 Custom Shipping Cartons`** — Target `$1.80`, Ceiling `$2.20`, Max `10 days`, Preferred `NET_30`, Preset `LOWEST_COST` (`75/15/10`). Opening quotes: `PackRight Direct` (`$2.25`, `8d`), `BoxCraft Logistics` (`$2.18`, `4d`), `Metro Paperworks` (`$2.14`, `9d`).
  3. **`40 Rugged Barcode Scanners`** — Target `$240.00`, Ceiling `$275.00`, Max `7 days`, Preferred `NET_30`, Preset `FASTEST_DELIVERY` (`30/55/15`). Opening quotes: `RapidGear Tech` (`$278`, `2d`), `Barcodes Plus` (`$270`, `5d`), `Pacific IT Resellers` (`$268`, `8d`).
- **Demo Controls:** `Include 1 Live Human Vendor Seat` toggle switch + scenario vendor table + single primary obsidian CTA (`Start AI Negotiation` / `Start With 1 Live Human Seat`).
- **Custom 5-Field RFQ View (`FR-02`):**
  1. `Item Name` (`2..200` chars) & `Quantity` (`>= 1`)
  2. `Target Unit Price` (`> 0`) & `Max Unit Price Ceiling` (`>= targetUnitPrice`)
  3. `Max Delivery Days` (`>= 1`)
  4. `Allowed Payment Terms` (multi-checkbox subset of `NET_60`, `NET_45`, `NET_30`, `NET_15`, `UPFRONT`) & `Preferred Payment Term` (must be within allowed subset)
  5. `Scoring Priority` (`BALANCED`, `LOWEST_COST`, `FASTEST_DELIVERY`, `CUSTOM` with `price + delivery + payment == 100`)
  - Plus **Vendors (`2..4` rows):** pick `AI` or at most one `LIVE_HUMAN` seat (`mode`).

### Screen 2 — Live Parallel Negotiation Stream (`FR-03`, `FR-04`, `FR-05`, `FR-06`)
- **Top Summary Strip (Naked Metrics, `<= 4` KPIs):**
  - Item & Quantity (`200 Ergonomic Mesh Office Chairs · #rfq-12a4`)
  - RFQ Status (`Negotiating · Attempt 1` or Attempt link if `parentRfqId` set)
  - Best Compliant Offer So Far (`$164.00 · Swift Seating Co.` or `Awaiting valid offer`)
  - Progress (`Active Threads · Round X / 5`)
- **Main Left Column (~66% desktop width):**
  1. **Parallel Vendor Thread Strip (1 row/card per vendor `2..4`):**
     - Vendor name, `AI` vs `LIVE_HUMAN` badge, current status chip (`Active`, `Awaiting Human Turn`, `Converged`, `MaxRoundsReached`, `WalkedAway`, `TimedOut`, `InvalidOrBlocked`, `Error`), latest terms (`$174.00 · 5d · NET_30`), current round (`R3 / 5`), and composite score if valid.
     - Clicking any vendor filters/highlights that thread in the feed (default: `All Threads`).
     - If a vendor has `mode === 'LIVE_HUMAN'` and `status === 'Active'`, shows a clear action strip inside that row: live `MM:SS` countdown derived from `turnDeadlineAt` + **`Open Vendor Seat ↗`** button (copies/opens `?rfq=<id>&seat=<threadId>#token=...`).
  2. **Chronological Round Feed (`rounds` list sorted by sequence / `createdAt`):**
     - Each row displays: `R{roundNumber}` · `Actor` (`Buyer Agent` vs `Vendor Name`) · `Action` (`COUNTER_OFFER` / `OFFER` / `ACCEPT` / `WALK_AWAY`) · `Terms` (`$174.00 · 5 days · NET_30`) · `Latency` (`1.2s`).
     - Escaped plain-text message body (`react` safe text rendering, **never** `dangerouslySetInnerHTML`, protecting against prompt injection / XSS).
     - Deterministic Guardrail Chip (`FR-05`, `FR-06`):
       - `Guardrail: Passed` (subtle green)
       - `Guardrail: Blocked — price $184.00 exceeds $180.00 max · auto-retried` (amber warning showing exact server `guardrailViolations[]` + `retryUsed` badge).
  3. **Live Connection Footer:** Subtle status text (`Live SSE stream connected` or `Stream paused — synced via snapshot` with manual refresh button).
- **Right Docked Rail (~320px desktop; stacked disclosure on mobile):**
  - **Buyer Contract Rules:** Target `$160.00`, Ceiling `$180.00`, Max Delivery `14d`, Allowed Terms `NET_60 / NET_30 / NET_15`, Weights (`50 / 30 / 20`).
  - **Immutable Audit Trail (`events`):** Timestamped compact list (`rfq_created`, `round_started`, `guardrail_checked`, `awaiting_human_vendor`, etc.).

### Screen 3 — Compare Offers & Final Decision (`FR-07`, `FR-08`, `FR-09`, `BR-02`..`BR-04`)

Shows automatically when `rfq.status` leaves `Draft`/`Negotiating`:

#### Mode 3A: `PendingApproval` (`>= 1` compliant offer) or Finalized (`Approved` / `Rejected`)
- **Recommendation Banner:**
  - When `PendingApproval`: `Recommended Winner: Swift Seating Co. — $164.00/unit ($32,800 total · 8.9% under ceiling)` + primary button **`Approve Recommended Winner`**.
  - When `Approved`: Solid green-tinted confirmation header (`Approved & Locked · Decision Final · Swift Seating Co. at $164.00`) (`BR-04` immutable notice — zero approve/switch/reject buttons rendered).
  - When `Rejected`: Neutral confirmation header (`All Offers Rejected · Decision Final`) + button **`Clone & Rerun Attempt 2`** (`POST /rerun`).
- **Side-by-Side Offer Comparison Table (`rankedOffers` merged with `threads` for non-compliant context):**
  - Columns (`tabular-nums`): `Rank`, `Vendor`, `Final Status`, `Unit Price`, `Delivery`, `Payment`, `Price (0–100)`, `Speed (0–100)`, `Terms (0–100)`, **`Total Score`**.
  - Compliant rows appear ranked top-to-bottom (`Rank #1..#N`). Non-compliant / failed / timed-out vendors appear separated below under **`Did Not Qualify`** with their exact server status (`WalkedAway`, `TimedOut`, `InvalidOrBlocked`, `Error`) and last price/reason so the user sees why they lost.
- **Buyer Decision Controls (Visible only while `PendingApproval`):**
  1. **`Approve Recommended Winner`** -> `POST /api/v1/rfqs/{id}/decision` (`APPROVE_RECOMMENDED`, `expectedVersion: rfq.version`).
  2. **`Switch Vendor & Approve`** -> appears only if `rankedOffers.length >= 2`; opens inline radio selection for runner-up compliant vendor + optional `reason` (`0..500` chars) -> `SWITCH_AND_APPROVE`.
  3. **`Reject All Offers`** -> opens inline confirmation with optional `reason` (`0..500` chars) -> `REJECT_ALL`.
- **Inspect Transcript Drawer / Toggle:** Keeps full round-by-round conversation & audit trail accessible below/beside the comparison table so the buyer verifies *why* the winning offer was earned before clicking Approve.

#### Mode 3B: `NoDeal` / `Failed` Recovery (`FR-09`)
- **Headline Banner:**
  - `NoDeal`: `No Deal Reached — 0 vendors met all buyer guardrails.`
  - `Failed`: `Negotiation Stopped — all vendor threads encountered provider errors.`
- **Rejected / Expired Summary Table:** Shows every vendor's last quote & exact blocking gap (e.g., `Alpha Office Supply: $184.00 ($4.00 over ceiling)` or `Apex Wholesale Group: WalkedAway in Round 3`).
- **Adjust Limits & Rerun Panel (`POST /api/v1/rfqs/{id}/rerun`):**
  - Editable fields pre-filled from current RFQ: `Target Unit Price`, `Max Unit Price Ceiling`, `Max Delivery Days`, `Scoring Priority`.
  - Primary CTA: **`Launch Attempt {N+1}`** -> creates new immutable child RFQ (`parentRfqId = rfq.id`), transfers any new `liveSeatToken` cleanly, and navigates to `/?rfq=<newRfqId>` (while retaining a subtle **`View Attempt {N} Log`** breadcrumb).

### Screen 4 — Live Human Vendor Seat (`FR-04`, `ADR-001`)
- **Header Context:** Vendor name (`Swift Seating Co. (Live Human Seat)`), Buyer Item (`200 Ergonomic Mesh Office Chairs`), Allowed Ceiling / Delivery guidance (`Ceiling $180.00 · Within 14 days · Allowed NET_60 / NET_30 / NET_15`).
  - *Clarity rule:* Hides buyer internal `targetUnitPrice` and private scoring weights inside the vendor workspace header so the UI models realistic commercial separation (while keeping a top switcher back to Buyer Monitor for single-browser demos).
- **Turn Timer Bar (`3:00` countdown from `thread.turnDeadlineAt`):**
  - Displays live `MM:SS remaining` (`tabular-nums`, updates cleanly via `setInterval` anchored to server UTC `turnDeadlineAt`).
  - Switches to amber warning at `<= 00:30` (`aria-live="polite"`).
  - At `00:00` (`t+181s`), automatically triggers `POST /api/v1/rfqs/{id}/check-timeouts` once, transitions UI to **`Turn Expired — Seat Timed Out`**, and hides reply inputs.
- **Buyer Counter-Offer & Thread Transcript:**
  - Lists prior rounds for this specific `threadId` ending with the latest **`[Buyer Agent Counter-Offer]`** (`$168.00 · 7 days · NET_30` + message).
- **Vendor Reply Form (Active only while `thread.status === 'Active'` and `rfq.status === 'Negotiating'`):**
  - **Seat Token Check:** Uses stored token silently when present; reveals a clean `Paste Seat Token` field if opened in a fresh incognito/second browser without `#token=`, or if `403 INVALID_SEAT_TOKEN` occurs.
  - **Action Inputs:**
    1. `Unit Price ($)` (`number > 0`)
    2. `Delivery Days` (`integer >= 1`)
    3. `Payment Terms` (`select` from enum)
    4. `Message to Buyer` (`textarea`, `0..500` chars with character counter)
  - **Actions:**
    - Primary button: **`Send Counter-Offer`** (`POST .../vendors/{threadId}/reply`, `action: "OFFER"`; shows `Buyer agent preparing response (~1-2s)…` while awaiting synchronous `200`).
    - Secondary destructive text button: **`Walk Away`** (confirms inline -> `action: "WALK_AWAY"`).
- **Terminal / Waiting States:**
  - If `thread.status !== 'Active'` or `rfq.status !== 'Negotiating'`, renders read-only status (`Offer Accepted / Converged`, `Walked Away`, `Timed Out`, `Negotiation Finished`) with a clean link back to `View Final Comparison`.

---

## 4. User Flows & "What If" State Handling Matrix

| Condition / Failure Mode | API / Client Trigger | Exact UI Behavior |
|---|---|---|
| **Cold start / Neon DB sleeping** | `GET /api/v1/health` slow or `503` | Header badge shows `Backend waking up…`; Launch CTA disables with explanation; auto-retries health every `2s` (max `5` attempts) |
| **Rate limit hit (`FR-12`)** | `429 RATE_LIMIT_EXCEEDED` | Banner shows exact server `message` + `retryAfterSeconds` countdown; prevents retry spam |
| **Idempotency collision / double click** | Rapid double-submit on `demo`, `create`, `decision`, `rerun` | Disable CTA immediately while in-flight; cache `Idempotency-Key` in ref per logical form submission, reset key whenever user edits any input (`422 IDEMPOTENCY_KEY_REUSED` avoided) |
| **Invalid custom inputs (`SEC-02`)** | Client pre-check on blur + `422 VALIDATION_ERROR` | Inline field error directly beneath invalid control (e.g., `Weights must sum to 100`); show server field/message cleanly |
| **Live SSE disconnect mid-run** | `EventSource` error / stream closes while `Negotiating` | Switch footer status to `Reconnecting stream…`, fetch authoritative `GET /api/v1/rfqs/{id}`, reconnect `?after_id=<maxAuditId>` if still active |
| **1 AI vendor fails (`NFR-03`)** | SSE `thread_terminal` (`Error`) on single vendor | Mark only that vendor row `Error (Provider timeout/error)`; continue streaming remaining threads normally |
| **Malformed AI output (`FR-05`)** | `NegotiationRound.retryUsed === true` or `InvalidOrBlocked` | Display explicit badge on that round (`Invalid format — auto-retried` / `Blocked by buyer limits`) so transparency is visible |
| **Human timer hits `3:00` (`FR-04`)** | Client timer `<= 0s` -> `POST .../check-timeouts` | Lock Screen 4 reply form, show `Turn timed out (3m limit exceeded)`, hydrate RFQ so Screen 2/3 advances cleanly |
| **Human replies right as timer expires / concurrent decision (`BR-04`)** | `409 STATE_CONFLICT` or `409 RFQ_IMMUTABLE` | Show non-blocking alert (`State changed in another window — synced latest state`), call `GET /api/v1/rfqs/{id}` cleanly |
| **Invalid/missing `X-Vendor-Seat-Token`** | `403 INVALID_SEAT_TOKEN` or absent session token | Prompt inline for seat token **without clearing** the vendor's typed price/days/message |

---

## 5. Visual System, Responsive Layout & Accessibility Contracts

### Palette & Typography
- **Canvas & Surfaces:** `#FFFFFF` primary background, `#F8FAFC` secondary rail/table header, `#E2E8F0` `1px` borders, `#0F172A` primary text, `#475569` secondary labels.
- **Primary Action Ink:** `#18181B` (hover `#27272A`) white text on obsidian fill (`0` marketing gradients).
- **Muted Semantic Status Accents:**
  - Compliant / Approved / Converged: text `#15803D`, subtle border/bg `#F0FDF4`
  - Active / Live Stream: text `#0369A1`, subtle border/bg `#F0F9FF`
  - Blocked / Countdown Warning: text `#B45309`, subtle border/bg `#FFFBEB`
  - Error / Walked Away / Timed Out: text `#B91C1C`, subtle border/bg `#FEF2F2`
- **Typography:** System sans stack (`-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`) for instant zero-CLS load + `font-variant-numeric: tabular-nums` on every dollar amount, day count, score, and timer.

### Breakpoints & Accessibility (`modern-web-guidance` / WCAG 2.2 AA)
- **Desktop (`>= 960px`):** `max-width: 1200px` centered.
  - Screen 1: Full-width mode bar + uncluttered scenario/custom layout (`<= 2` balanced columns).
  - Screens 2 & 3: CSS Grid `minmax(0, 1fr) 320px` (Main Stream/Table + Right Docked Contract & Audit Rail).
  - Screen 4: Focused single column `max-width: 720px` centered.
- **Mobile (`< 960px`, tested at `390x844`):**
  - Single-column vertical stack, zero horizontal page overflow (`overflow-x` avoided via card-style responsive table or safe table wrapper).
  - Right rail (`Buyer Rules` & `Audit Events`) moves cleanly into collapsible accordions below the primary action/feed so users never scroll past rules before seeing live offers or the Approve button.
  - Interactive touch targets minimum `44x44px` on mobile controls.
  - Live updates (`SSE` new round badge, `30s` human countdown warning, inline validation errors) announce cleanly via `aria-live="polite"` / `role="alert"`.

---

## 6. Clean Screen Sketches (ASCII Wireframes)

### Screen 1 — Launch RFQ (`/` — Preloaded Demos & Custom Toggle)
```text
+-----------------------------------------------------------------------------------+
| Accord   Tail-Spend Workbench     [1.Setup] > 2.Live > 3.Decide     ● API · Mock   |
+-----------------------------------------------------------------------------------+
| Launch Procurement Negotiation                                                    |
| [ Preloaded Demos ]  [ Custom 5-Field RFQ ]     [x] Include 1 Live Human Seat     |
+-----------------------------------------------------------------------------------+
| 200 Ergonomic Chairs   | 5,000 Shipping Cartons | 40 Barcode Scanners             |
| Target $160 · Max $180 | Target $1.80 · Max $2.20| Target $240 · Max $275         |
| 14 days · Balanced     | 10 days · Lowest Cost  | 7 days · Fastest Delivery       |
+-----------------------------------------------------------------------------------+
| Selected Scenario: 200 Ergonomic Mesh Office Chairs                               |
| Alpha Office Supply ($184, 9d) | Swift Seating Co. ($179, 5d) | Apex Group ($188) |
|                                                [ Start With 1 Live Human Seat -> ]|
+-----------------------------------------------------------------------------------+
```

### Screen 2 — Live Parallel Negotiation Stream (`/?rfq=<id>`)
```text
+-----------------------------------------------------------------------------------+
| Accord   #rfq-12a4 · Attempt 1   1.Setup > [2.Live] > 3.Decide   [+ New RFQ]      |
+-----------------------------------------------------------------------------------+
| 200 Chairs · Ceiling $180   |   Best Offer: $164.00 (-8.9%)  |  Round 3 / 5 Active |
+---------------------------------------------------------+-------------------------+
| THREADS [All] [Alpha] [Swift] [Apex]                    | BUYER RULES             |
| > Alpha Office Supply  [Blocked -> Retried]  $181 · 9d  | Target: $160.00         |
| > Swift Seating Co.    [Converged · Score 72.8] $164·5d | Ceiling: $180.00        |
| > Apex Wholesale Group [Awaiting Human 02:14]           | Delivery: <= 14 days    |
|   [ Open Vendor Seat ↗ ]  [ Copy Seat Link ]            | Weights: 50 / 30 / 20   |
|---------------------------------------------------------|-------------------------+
| CHRONOLOGICAL ROUND FEED (Escaped Plain Text)           | LIVE AUDIT TRAIL        |
| R3 Swift Seating   ACCEPT   $164.00 · 5d · NET_30       | 14:02:11 awaiting_human |
|    "We can match $164 with 5-day dispatch." [Passed]    | 14:02:09 buyer_counter  |
| R2 Alpha Office    OFFER    $184.00 · 9d · NET_30       | 14:02:07 guardrail_chk  |
|    [Blocked: Exceeds $180 ceiling · auto-retried]       | 14:02:05 round_started  |
+---------------------------------------------------------+-------------------------+
```

### Screen 3 — Compare Offers & Decide (`/?rfq=<id>`, `PendingApproval` / `NoDeal`)
```text
+-----------------------------------------------------------------------------------+
| Accord   #rfq-12a4 · Pending Approval   1.Setup > 2.Live > [3.Decide] [+ New RFQ] |
+-----------------------------------------------------------------------------------+
| Recommended: Swift Seating Co. — $164.00/unit ($32,800 total · $3,200 under max)  |
| [ Approve Recommended Winner ]   [ Switch Vendor & Approve ]   [ Reject All ]     |
+---------------------------------------------------------+-------------------------+
| RANKED COMPLIANT OFFERS                                 | FINAL RULE SNAPSHOT     |
| # | Vendor            | Price   | Days | Terms  | Score | Target: $160 / Max $180 |
| 1 | Swift Seating Co. | $164.00 | 5d   | NET_30 |  72.8 | Weights: 50 / 30 / 20   |
| 2 | Alpha Office      | $176.00 | 9d   | NET_30 |  33.5 | Decision Version: v7    |
|                                                         |-------------------------|
| DID NOT QUALIFY                                         | AUDIT LOG               |
| - Apex Wholesale Group · TimedOut after 3m human limit  | 14:05:12 ready_approval |
+---------------------------------------------------------+-------------------------+
| (NoDeal Mode replaces banner with: "0 offers passed guardrails -> Adjust & Rerun")|
+-----------------------------------------------------------------------------------+
```

### Screen 4 — Live Human Vendor Seat (`/?rfq=<id>&seat=<threadId>#token=...`)
```text
+-----------------------------------------------------------------------------------+
| Accord · Live Vendor Seat     Swift Seating Co.          [ <- Buyer Monitor View ] |
+-----------------------------------------------------------------------------------+
| RFQ: 200 Ergonomic Mesh Office Chairs   |  Turn Timer: 02:14 remaining (Amber <=30s)|
| Buyer Limits: Ceiling $180.00/unit · Delivery <= 14 days · NET_60 / NET_30 / 15   |
+-----------------------------------------------------------------------------------+
| CONVERSATION WITH BUYER AGENT                                                     |
| R1 Your Opening:  $179.00 · 5 days · NET_30                                       |
| R1 Buyer Counter: $164.00 · 5 days · NET_30  "Can you approach $164 for 200?"     |
+-----------------------------------------------------------------------------------+
| YOUR RESPONSE                                                                     |
| Unit Price ($): [ 168.00 ]   Delivery Days: [ 5 ]   Payment: [ NET_30 v ]         |
| Message (0/500): [ Can do $168/unit today with guaranteed 5-day delivery.      ]  |
| [ Send Counter-Offer ]                                            [ Walk Away ]   |
+-----------------------------------------------------------------------------------+
```

---

## 7. Implementation Toolkit Gate (`Keep Astryx` vs `Switch to Tailwind`)

Task 10 validated Screen 1 inside `apps/app` using **Astryx (`0.7.17`)** cleanly (`0` lint/type/runtime errors, `26 pass / 1 warn` on `astryx doctor`), producing an important measured trade-off to decide before Tasks 10–12 resume:

| Criterion | Option A — Keep Astryx (`0.7.17`, Current Sandbox) | Option B — Switch to Tailwind CSS v4 + Native HTML/ARIA |
|---|---|---|
| **Measured Output / Complexity** | Built bundle is **`1,142.06 kB` JS + `334.58 kB` CSS** (`vite build` >500 kB chunk warning) | Typically **`< 200 kB`** total JS+CSS with zero wrapper abstraction |
| **Screen 1 Status** | Already built, tested (`9/9` unit tests), and visually screenshot-verified | Requires rewriting Screen 1 components (`LaunchRfqPage`, `CustomRfqForm`, theme CSS) |
| **Screens 2–4 Ergonomics** | Prebuilt inputs/banners exist, but layout grids, SSE feed rows, and comparison tables still use plain semantic layout around `@astryxdesign/core` | Total styling precision for hairline Mercury/Linear tables, live SSE strips, and zero-bloat bundle |
| **Vercel Free Tier & Cold Mobile Parse** | Larger single JS bundle (`~1.14 MB`) slower on cold mobile connections | Fast first load well under standard performance budgets |

> **Recommendation (`CON-03` Minimalism vs Rework):**
> - Choose **Switch to Tailwind** if clean fast page load (`< 200 kB`), zero Vite chunk warnings, and crisp editorial hairline tables matter most long-term (small 1-step rewrite of Screen 1 now before building Screens 2–4).
> - Choose **Keep Astryx** if keeping zero Screen 1 rework and existing prebuilt form controls matters more than bundle size.

---

## 8. Acceptance Traceability (`Milestone 1`)

| Requirement / AC | Verified In Screen(s) | Design Element Covering It |
|---|---|---|
| `FR-01`, `AC-01` | Screen 1, Screen 2 | 3 real demo cards -> `POST /rfqs/demo` -> live `<= 5` round SSE playback |
| `FR-02`, `SEC-02`, `AC-01` | Screen 1 | 5-field custom RFQ + custom `100` weight validator + `422` field error binding |
| `FR-03`, `FR-05`, `FR-06`, `AC-02`, `AC-03` | Screen 2 | Parallel vendor stream + `[Blocked -> retried]` guardrail badges + isolated `Error` state |
| `FR-04`, `AC-05` | Screen 2, Screen 4 | Capability `#token=` / `sessionStorage` + `3:00` countdown + `check-timeouts` |
| `FR-07`, `FR-08`, `BR-02`..`BR-04`, `AC-04` | Screen 3A | Score breakdown table + Approve / Switch / Reject + `Approved`/`Rejected` lock |
| `FR-09`, `AC-06` | Screen 3B | `NoDeal` diff view + `Adjust & Rerun` -> Attempt `N+1` linked to parent log |
| `FR-12`, `AC-08` | All Screens | Graceful `429` retry timer, `503` wakeup banner, `409` conflict auto-sync |
