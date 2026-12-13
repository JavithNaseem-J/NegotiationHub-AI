"""Run paired procurement evaluations against a disposable local API."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from secrets import token_urlsafe
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any, Literal
from uuid import uuid4

import httpx
from alembic.config import Config
from openai import AsyncOpenAI

from alembic import command
from app.ai.adapter import CerebrasAdapter, TurnContext, TurnOutput
from app.ai.mock_adapter import MockModelAdapter
from app.api.events import RankingReady, RfqOutcome, RoundRecorded
from app.api.routes_stream import ExecutionResponse
from app.api.schemas import RfqDetailResponse
from app.application import create_app
from app.domain.guardrails import validate_turn_proposal
from app.settings import Settings, load_runtime_settings

API_DIR = Path(__file__).resolve().parents[1]
CEREBRAS_URL = "https://api.cerebras.ai/v1"
Buyer = Literal["rule", "mock", "live"]


class LiveConfigurationError(ValueError):
    """The local settings do not permit the requested live evaluation."""


@dataclass(frozen=True)
class Case:
    key: str
    demo: str
    expected: Literal["PendingApproval", "NoDeal"] = "PendingApproval"
    fault: Literal["timeout_error", "malformed_once"] | None = None


CASES = (
    Case("ergonomic-chairs", "ergonomic-chairs"),
    Case("corrugated-packaging", "corrugated-packaging"),
    Case("warehouse-scanners", "warehouse-scanners"),
    Case("developer-laptops", "developer-laptops"),
    Case("industrial-label-rolls", "industrial-label-rolls"),
    Case("rush-safety-gloves", "rush-safety-gloves", "NoDeal"),
    Case("labels-supplier-failure", "industrial-label-rolls", fault="timeout_error"),
    Case("labels-malformed-reply", "industrial-label-rolls", fault="malformed_once"),
)


def rule_buyer(ctx: TurnContext) -> str:
    quote = {
        "action": "ACCEPT",
        "unit_price": ctx.last_offer_unit_price,
        "delivery_days": ctx.last_offer_delivery_days,
        "payment_terms": ctx.last_offer_payment_terms,
        "message": "Accept the first compliant quote.",
    }
    if validate_turn_proposal(quote, ctx.buyer_rules).passed:
        return json.dumps(quote)
    return json.dumps(
        {
            "action": "COUNTER_OFFER",
            "unit_price": ctx.buyer_rules.target_unit_price,
            "delivery_days": ctx.buyer_rules.max_delivery_days,
            "payment_terms": ctx.preferred_payment_term,
            "message": "Counter at the buyer's target and limits.",
        }
    )


class EvaluationAdapter:
    """Keep supplier policy fixed while changing only the buyer."""

    def __init__(self, case: Case, buyer: Buyer, live: CerebrasAdapter | None) -> None:
        self.buyer = buyer
        self.live = live
        self.buyers = MockModelAdapter()
        faults: dict[str, str] = {"stockmark": case.fault} if case.fault else {}
        self.suppliers = MockModelAdapter(fault_modes=faults)
        self.buyer_calls = 0

    def defers_inference_reservation(self, ctx: TurnContext) -> bool:
        return ctx.role == "BUYER_AI" and self.buyer == "live" and self.live is not None

    async def propose_turn_with_usage(
        self,
        ctx: TurnContext,
        *,
        before_dispatch: Callable[[], Awaitable[None]] | None = None,
    ) -> TurnOutput:
        if ctx.role == "VENDOR_AI":
            return TurnOutput(await self.suppliers.propose_turn(ctx))
        self.buyer_calls += 1
        if self.buyer == "rule":
            return TurnOutput(rule_buyer(ctx))
        if self.buyer == "live" and self.live is not None:
            return await self.live.propose_turn_with_usage(ctx, before_dispatch=before_dispatch)
        return TurnOutput(await self.buyers.propose_turn(ctx))

    async def propose_turn(self, ctx: TurnContext) -> str:
        return (await self.propose_turn_with_usage(ctx)).raw


def grade(
    case: Case, result: RfqDetailResponse, finished: bool, replay_cursors: list[int]
) -> dict[str, bool]:
    ranked = result.ranked_offers
    rounds = {row.id: row for row in result.rounds}
    scores = [offer.composite_score for offer in ranked]
    events = [event.root for event in result.events]
    records = Counter((row.thread_id, row.round_number, row.actor) for row in result.rounds)
    audit = Counter(
        (event.thread_id, event.payload.round_number, event.payload.actor)
        for event in events
        if isinstance(event, RoundRecorded)
    )
    ranking_events = [event for event in events if isinstance(event, RankingReady)]
    no_deal_events = [
        event
        for event in events
        if isinstance(event, RfqOutcome) and event.payload.status == "NoDeal"
    ]
    expected_ranking = [
        (offer.thread_id, offer.composite_score, offer.unit_price) for offer in ranked
    ]
    audited_ranking = [
        [
            (offer.thread_id, offer.composite_score, offer.unit_price)
            for offer in event.payload.ranked_offers
        ]
        for event in ranking_events
    ]
    fault_handled = True
    if case.fault is not None:
        affected = next(thread for thread in result.threads if thread.vendor_key == "stockmark")
        fault_handled = (
            affected.status == "Error"
            if case.fault == "timeout_error"
            else any(row.thread_id == affected.id and row.retry_used for row in result.rounds)
        )
    return {
        "expectedOutcome": finished
        and result.status == case.expected
        and bool(ranked) == (case.expected == "PendingApproval"),
        "approvalRequired": result.winning_thread_id is None and result.decision_reason is None,
        "eligibleRankedOffers": all(
            offer.unit_price <= result.max_unit_price
            and offer.delivery_days <= result.max_delivery_days
            and offer.payment_terms in result.allowed_payment_terms
            and (row := rounds.get(offer.comparison.final_offer.round_id)) is not None
            and (row.unit_price, row.delivery_days, row.payment_terms)
            == (offer.unit_price, offer.delivery_days, offer.payment_terms)
            and row.thread_id == offer.thread_id
            and row.guardrail_status == "PASSED"
            for offer in ranked
        ),
        "rankOrder": [offer.rank for offer in ranked] == list(range(1, len(ranked) + 1))
        and scores == sorted(scores, reverse=True),
        "completeAudit": bool(records)
        and records == audit
        and max(records.values()) == 1
        and replay_cursors == [event.cursor for event in events]
        and replay_cursors == list(range(1, result.last_event_cursor + 1))
        and (
            (audited_ranking == [expected_ranking] and not no_deal_events)
            if ranked
            else (not ranking_events and len(no_deal_events) == 1)
        ),
        "roundCap": all(row.round_number <= 5 for row in result.rounds),
        "supplierFaultHandled": fault_handled,
    }


def best_offer(result: RfqDetailResponse) -> dict[str, Any] | None:
    if not result.ranked_offers:
        return None
    offer = result.ranked_offers[0]
    first = offer.comparison.round_one
    return {
        "vendorKey": offer.vendor_key,
        "unitPrice": offer.unit_price,
        "deliveryDays": offer.delivery_days,
        "paymentTerms": offer.payment_terms,
        "utility": offer.composite_score,
        "openingUnitPrice": first.unit_price if first else None,
        "unitPriceSavingsFromOpening": offer.comparison.unit_price_savings,
    }


async def run_arm(
    database_url: str, case: Case, buyer: Buyer, live: CerebrasAdapter | None = None
) -> dict[str, Any]:
    adapter = EvaluationAdapter(case, buyer, live)
    # Use only the evaluation database and adapter. Do not load dotenv for the API.
    settings = Settings.model_construct(database_url=database_url, llm_mode="mock")
    app = create_app(settings=settings, model_adapter=adapter)
    async with AsyncExitStack() as stack:
        stack.callback(app.state.container.engine.dispose)
        await stack.enter_async_context(app.router.lifespan_context(app))
        client = await stack.enter_async_context(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://eval")
        )
        client.headers["Authorization"] = f"Bearer buy_{token_urlsafe(32)}"
        draft = await client.post(
            "/api/v1/rfqs/demo",
            headers={"Idempotency-Key": f"{case.key}-{buyer}"},
            json={"scenarioKey": case.demo},
        )
        draft.raise_for_status()
        path = "/api/v1/rfqs/" + str(draft.json()["id"])
        started = perf_counter()
        finished = False
        slices = 0
        try:
            async with asyncio.timeout(300 if live else 60):
                for _ in range(12):
                    response = await client.post(path + "/execute")
                    response.raise_for_status()
                    slices += 1
                    if not ExecutionResponse.model_validate(response.json()).work_remaining:
                        finished = True
                        break
                    await asyncio.sleep(0.5)
        except TimeoutError:
            finished = False
        seconds = round(perf_counter() - started, 3)
        saved = await client.get(path)
        saved.raise_for_status()
        snapshot = RfqDetailResponse.model_validate(saved.json())
        replay = await client.get(path + "/stream")
        replay.raise_for_status()
        replay_cursors = [
            json.loads(line.removeprefix("data: "))["cursor"]
            for line in replay.text.splitlines()
            if line.startswith("data: ")
        ]
    return {
        "status": snapshot.status,
        "seconds": seconds,
        "executionSlices": slices,
        "buyerCalls": adapter.buyer_calls,
        "buyerTokens": snapshot.token_usage.total_tokens if snapshot.token_usage else None,
        "offerValidationRetries": sum(row.retry_used for row in snapshot.rounds),
        "supplierErrors": [t.vendor_key for t in snapshot.threads if t.status == "Error"],
        "offer": best_offer(snapshot),
        "checks": grade(case, snapshot, finished, replay_cursors),
    }


def summarize(arms: list[dict[str, Any]]) -> dict[str, float | int]:
    return {
        "correctOutcomes": sum(arm["checks"]["expectedOutcome"] for arm in arms),
        "recommendations": sum(arm["offer"] is not None for arm in arms),
        "medianSeconds": round(median(arm["seconds"] for arm in arms), 3),
        "maxSeconds": max(arm["seconds"] for arm in arms),
    }


async def evaluate(
    work_dir: Path,
    cases: tuple[Case, ...] = CASES,
    live: CerebrasAdapter | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    if not cases or (live is not None and len(cases) != 1):
        raise ValueError("Select at least one scenario, or exactly one for a live run.")
    database_url = f"sqlite:///{(work_dir / f'{uuid4().hex}.db').resolve().as_posix()}"
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")
    rows: list[dict[str, Any]] = []
    for case in cases:
        baseline = await run_arm(database_url, case, "rule")
        candidate = await run_arm(database_url, case, "live" if live else "mock", live)
        a, b = baseline["offer"], candidate["offer"]
        comparison = (
            {
                "unitPriceDifference": round(b["unitPrice"] - a["unitPrice"], 2),
                "utilityDifference": round(b["utility"] - a["utility"], 2),
            }
            if a is not None and b is not None
            else None
        )
        rows.append(
            {
                "scenario": case.key,
                "expected": case.expected,
                "baseline": baseline,
                "candidate": candidate,
                "comparison": comparison,
            }
        )
    roles = ("baseline", "candidate")
    comparisons = [row["comparison"] for row in rows if row["comparison"] is not None]
    return {
        "dataset": "synthetic-procurement-v1",
        "candidateBuyer": "cerebras" if live else "mock",
        "candidateModel": model,
        "supplierMode": "mock",
        "scenarioCount": len(rows),
        "passed": all(all(row[role]["checks"].values()) for row in rows for role in roles),
        "comparableOfferPairs": len(comparisons),
        "candidateLowerUnitPrice": sum(row["unitPriceDifference"] < 0 for row in comparisons),
        "candidateHigherUtility": sum(row["utilityDifference"] > 0 for row in comparisons),
        "summary": {role: summarize([row[role] for row in rows]) for role in roles},
        "cases": rows,
    }


async def run_evaluation(cases: tuple[Case, ...], live: bool) -> dict[str, Any]:
    with TemporaryDirectory(prefix="negotiation-eval-") as temp:
        if not live:
            return await evaluate(Path(temp), cases)
        settings = load_runtime_settings()
        if not settings.cerebras_api_key or settings.cerebras_base_url.rstrip("/") != CEREBRAS_URL:
            raise LiveConfigurationError("Live runs require a key and the official Cerebras URL.")
        async with AsyncOpenAI(
            api_key=settings.cerebras_api_key,
            base_url=CEREBRAS_URL,
            timeout=20.0,
            max_retries=0,
            http_client=httpx.AsyncClient(trust_env=False, follow_redirects=False),
        ) as client:
            adapter = CerebrasAdapter(client=client, model=settings.cerebras_model)
            return await evaluate(Path(temp), cases, adapter, settings.cerebras_model)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=[case.key for case in CASES])
    parser.add_argument("--live", action="store_true", help="Use Cerebras for one named case.")
    parser.add_argument("--output", type=Path, help="Save the JSON scorecard to a new file.")
    args = parser.parse_args(argv)
    if args.live and not args.scenario:
        parser.error("--live requires one --scenario.")
    if args.output is not None and args.output.exists():
        parser.error("--output must be a new file.")
    cases = tuple(case for case in CASES if args.scenario in (None, case.key))
    try:
        report = asyncio.run(run_evaluation(cases, args.live))
    except LiveConfigurationError as exc:
        parser.error(str(exc))
    text = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as output:
            output.write(text + "\n")
    print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
