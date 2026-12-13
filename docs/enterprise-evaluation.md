# Enterprise evaluation

## Implementation plan

1. Compare two buyer policies through the same local API. Use the same RFQ, supplier behavior, guardrails, scoring, and approval process in each pair. The baseline accepts the first compliant quote or counters at the buyer's target. The default candidate is the application's mock buyer.
2. Run the six built-in RFQs plus two controlled cases that check supplier failure isolation and malformed reply recovery. Specify expected terminal behavior before running the cases. Check persisted offer terms, approval, event replay, and the round limit. Treat a correct No Deal as a pass.
3. Produce a JSON scorecard with each buyer's outcome, terms, utility, completion time, model calls and tokens. Report commercial deltas only where both buyers receive an eligible recommendation. Keep the initial quote comparison as a separate metric.
4. Provide an opt-in mode for one named live Cerebras buyer case per invocation. Hold the suppliers fixed as simulations. Keep the default suite offline and run both policies against a disposable database.

## Run the evaluation

From `apps/api`, run the offline suite with the existing API environment:

```powershell
uv run --no-sync python -m evaluation.run --output ../../.local-checkpoints/enterprise-eval.json
```

Use a new output filename for each run. The runner prints the same scorecard as JSON and exits with status 1 if a graded check fails. To run one pair, add `--scenario industrial-label-rolls`.

For a deliberate live comparison of one case, add `--live --scenario industrial-label-rolls`. That sends synthetic buyer turns to Cerebras and keeps the suppliers simulated. The candidate execution budget is five minutes with up to 12 API calls to continue saved progress. The offline command uses the mock buyer and reads no provider configuration.

## Read the scorecard

- Compare the **correct outcomes** and **recommendations** counts first. The gloves case expects No Deal. The supplier failure and malformed reply cases expect the healthy workflow to settle with an eligible offer.
- Require the approval, policy, ranking, audit and round checks to pass. The audit check compares saved turn records with the event log and compares streamed cursors with the saved snapshot.
- Compare prices and utility only for the **comparable offer pairs**. The price difference is candidate minus baseline. A negative difference means the candidate's recommended unit price was lower. The opening quote comparison answers a different question and is included per offer.
- Read elapsed times as local API observations for these cases. Buyer calls count turns requested from the buyer adapter, including validation retries. In live mode, token counts come from persisted buyer turns. The scorecard does not estimate provider spend.

## Recorded offline result

Both buyer policies reached the correct outcome in **8 of 8** cases. Each recommended an offer in seven cases and returned No Deal for the gloves. All policy, approval, audit, ranking, and fault checks passed. The mock buyer achieved a lower unit price and higher utility in all seven comparable pairs. In Industrial Label Rolls, the baseline recommended **$12 per roll** and the mock buyer recommended **$11 per roll**, with the same delivery and payment terms.

These observations compare two buyer policies against deterministic suppliers on synthetic requests. A measured company baseline and an enterprise pilot each need their own evidence.

## Recorded live comparison

On 2026-12-11, the live Cerebras buyer and the rule-based buyer ran the Industrial Label Rolls case with the same simulated suppliers. Both passed every check and left the RFQ in Pending Approval.

| Metric | Rule-based buyer | Cerebras buyer |
| --- | ---: | ---: |
| Recommended unit price | $12.00 | $11.00 |
| Delivery and payment | 6 days, Net 60 | 6 days, Net 60 |
| Utility score | 58.33 | 70.83 |
| Execution time | 0.25 s | 38.04 s |

The live buyer improved on the first-compliant baseline by $1 per roll (8.33%) and matched the mock buyer's offer in this case. The live buyer used two execution calls, seven buyer adapter calls, and 4,291 recorded tokens, with zero offer validation retries. This is one synthetic trial.

### Office Chairs (2026-12-11)

The rule-based and live Cerebras buyers both passed all checks and reached Pending Approval, with the same simulated suppliers and Balanced buyer weights. The mock buyer results come from the earlier offline scorecard.

| Buyer | Recommended supplier | Unit price | Delivery | Payment | Utility |
| --- | --- | ---: | ---: | --- | ---: |
| Rule-based | Swift Seating | $179.00 | 5 days | Net 15 | 30.27 |
| Mock | Alpha Office Supply | $163.20 | 9 days | Net 30 | 65.54 |
| Live Cerebras | Swift Seating | $169.00 | 5 days | Net 15 | 55.27 |

Cerebras reduced the baseline price by $10 per chair (5.59%) at the same delivery and payment terms. The mock buyer reached a higher score under the Balanced weights. The live run took 108.56 seconds across four execution calls and recorded 7,968 buyer tokens, with zero offer validation retries. These are observations from a single synthetic comparison for each live scenario.

## Enterprise pilot plan

Before running a company pilot, procurement and security owners should agree on permitted categories, data handling rules, a feasible-offer definition, stop conditions, and success thresholds. Build a held-out dataset from approved anonymized requests, with expected policy outcomes reviewed by a buyer. Record the dataset version, model settings, and the number of independent trials. Test the expected traffic and failure modes in staging.

In shadow mode, compare recommendations with the current procurement process while buyers continue their normal work. Review overrides and mismatches with buyers. In a limited pilot, keep approval with the buyer and compare actual purchasing cost, buyer time, and completion outcomes against the current process. Record who approves rollout, what gets monitored, and how to return to the existing process.
