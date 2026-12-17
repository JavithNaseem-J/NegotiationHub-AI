"""LangGraph StateGraph negotiation orchestrator with parallel Send, guardrails, and interrupts."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Literal, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt
from sqlalchemy.orm import Session

from app.ai.adapter import CerebrasAdapter, ModelAdapter, TokenUsage, TurnContext, UpstreamLLMError
from app.db.models import NegotiationRoundRecord, RfqRecord, VendorThreadRecord, ensure_utc, utc_now
from app.db.repository import (
    FINALIZED_RFQ_STATUSES,
    MAX_ABANDONED_LEASES,
    AuditRepository,
    ConflictError,
    ExecutionLease,
    ImmutableRfqError,
    InFlightIdempotencyError,
    ReplyIntent,
    RfqBundle,
)
from app.domain.demos import VendorPersona
from app.domain.guardrails import (
    BuyerRules,
    GuardrailResult,
    GuardrailStatus,
    PaymentTerm,
    StructuredOffer,
    TurnAction,
    sanitize_untrusted_text,
    validate_turn_proposal,
)
from app.domain.scoring import (
    ScoringPreset,
    ScoringWeights,
    resolve_weights,
    score_offer,
)
from app.engine.comparison import rank_vendor_offers, rules_from_rfq, weights_from_rfq
from app.engine.state import BuyerDecisionAction, ProcurementGraphState
from app.telemetry import ObservabilityStatus, record_llm_generation, redact_sensitive

HumanAction = Literal["OFFER", "WALK_AWAY"]
EXECUTION_SLICE_SECONDS = 35
_UNFINISHED_THREAD_STATES = frozenset({"Active", "ProcessingHuman", "WaitingHuman"})


def human_timeouts_pending(bundle: RfqBundle, now: datetime) -> bool:
    """Detect due deadlines or interrupted timeout settlement without reading history."""
    current_now = ensure_utc(now)
    states = {thread.status for thread in bundle.threads}
    return any(
        thread.mode == "LIVE_HUMAN"
        and thread.status == "WaitingHuman"
        and thread.turn_deadline_at is not None
        and thread.turn_deadline_at <= current_now
        for thread in bundle.threads
    ) or (
        bundle.rfq.status == "Negotiating"
        and "TimedOut" in states
        and not (states & _UNFINISHED_THREAD_STATES)
    )


def execution_remaining(bundle: RfqBundle) -> bool:
    if bundle.rfq.status == "Draft":
        return True
    states = {thread.status for thread in bundle.threads}
    return bundle.rfq.status == "Negotiating" and (
        bool(states & {"Active", "ProcessingHuman"}) or "WaitingHuman" not in states
    )


def _recorded_offer(row: NegotiationRoundRecord) -> GuardrailResult:
    status = GuardrailStatus(row.guardrail_status)
    offer = None
    if (
        status in {GuardrailStatus.PASSED, GuardrailStatus.BLOCKED}
        and row.unit_price is not None
        and row.delivery_days is not None
        and row.payment_terms
    ):
        offer = StructuredOffer(
            unit_price=row.unit_price,
            delivery_days=row.delivery_days,
            payment_terms=cast(PaymentTerm, row.payment_terms),
            message=row.message,
        )
    return GuardrailResult(
        status=status,
        passed=status == GuardrailStatus.PASSED,
        needs_retry=False,
        violations=row.guardrail_violations,
        offer=offer,
    )


class _ScoreFields(TypedDict):
    price_score: float | None
    delivery_score: float | None
    payment_score: float | None
    composite_score: float | None


def _empty_scores() -> _ScoreFields:
    return {
        "price_score": None,
        "delivery_score": None,
        "payment_score": None,
        "composite_score": None,
    }


def _yellow_round1_counter_offer(
    rules: BuyerRules,
    counterpart: StructuredOffer,
    preferred_term: PaymentTerm,
) -> StructuredOffer:
    """Build a compliant Round-1 counteroffer toward buyer target when above target."""
    terms = (
        preferred_term
        if preferred_term in rules.allowed_payment_terms
        else counterpart.payment_terms
    )
    target_price = round(rules.target_unit_price, 2)
    delivery_days = max(1, min(counterpart.delivery_days, rules.max_delivery_days))
    return StructuredOffer(
        unit_price=target_price,
        delivery_days=delivery_days,
        payment_terms=terms,
        message=f"Round 1 counter toward target ${target_price:.2f}/unit and {terms}.",
    )


def _latest_passed_vendor_offer(bundle: RfqBundle, thread_id: str) -> StructuredOffer | None:
    """Return a thread's latest guardrail-passed supplier offer without rival leaks."""
    for row in reversed(bundle.rounds):
        if (
            row.thread_id == thread_id
            and row.actor in {"VENDOR_AI", "HUMAN_VENDOR"}
            and row.guardrail_status == GuardrailStatus.PASSED.value
        ):
            parsed = _recorded_offer(row)
            if parsed.offer is not None:
                return parsed.offer
    return None


def _competitive_hint(
    bundle: RfqBundle,
    thread_id: str,
    round_num: int,
    rules: BuyerRules,
    weights: ScoringWeights,
) -> str | None:
    """Build anonymized competitive feedback for Round 2+ without revealing rival data."""
    if round_num < 2:
        return None
    closed_inactive = {"WalkedAway", "InvalidOrBlocked", "Error", "TimedOut"}
    other_scores: list[tuple[float, float]] = []
    for other in bundle.threads:
        if other.id == thread_id or other.status in closed_inactive:
            continue
        other_offer = _latest_passed_vendor_offer(bundle, other.id)
        if other_offer is None:
            continue
        scored = score_offer(other_offer, rules, weights)
        other_scores.append((scored.composite_score, -other_offer.unit_price))

    if not other_scores:
        return None
    best_other = max(other_scores)
    mine = _latest_passed_vendor_offer(bundle, thread_id)
    if mine is None:
        return (
            "Market standing (anonymous): Other compliant supplier quotes are already on file; "
            "offer competitive unit price and terms."
        )
    my_scored = score_offer(mine, rules, weights)
    if best_other > (my_scored.composite_score, -mine.unit_price):
        return (
            "Market standing (anonymous): Another compliant offer is currently more "
            "competitive; sharpen unit price or commercial terms to win."
        )
    return (
        "Market standing (anonymous): Currently leading or tied among quoted suppliers; "
        "confirm your strongest final terms."
    )


def _score_fields(
    offer: StructuredOffer | None,
    rules: BuyerRules,
    weights: ScoringWeights,
) -> _ScoreFields:
    if offer is None:
        return _empty_scores()
    breakdown = score_offer(offer, rules, weights)
    return {
        "price_score": breakdown.price_score,
        "delivery_score": breakdown.delivery_score,
        "payment_score": breakdown.payment_score,
        "composite_score": breakdown.composite_score,
    }


def _extract_action(raw: str) -> TurnAction | None:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    action = parsed.get("action")
    if action in ("COUNTER_OFFER", "ACCEPT", "WALK_AWAY"):
        return cast(TurnAction, action)
    return None


class NegotiationEngine:
    """Multi-vendor parallel negotiation engine built on LangGraph + pure interrupts."""

    def __init__(
        self,
        *,
        repo: AuditRepository,
        model_adapter: ModelAdapter,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        personas_by_key: dict[str, VendorPersona] | None = None,
        max_rounds: int = 5,
        human_timeout_seconds: int = 180,
        clock: Callable[[], datetime] = utc_now,
        vendor_receipt: Callable[[RfqBundle, str], dict[str, Any]] | None = None,
        observability: ObservabilityStatus | None = None,
    ) -> None:
        if type(max_rounds) is not int or not 1 <= max_rounds <= 5:
            raise ValueError("max_rounds must be an integer from 1 to 5")
        if checkpointer is None:
            raise ValueError(
                "PostgreSQL checkpointer is required; open via open_async_checkpointer()"
            )
        self._repo = repo
        self._model = model_adapter
        self._checkpointer: BaseCheckpointSaver[Any] = checkpointer
        self._personas = dict(personas_by_key or {})
        self._max_rounds = max_rounds
        self._human_timeout_seconds = human_timeout_seconds
        self._clock = clock
        self._lease: ContextVar[ExecutionLease] = ContextVar("execution_lease")
        self._vendor_receipt = vendor_receipt
        self._observability = (
            observability
            if observability is not None
            else ObservabilityStatus(langfuse_enabled=False, sentry_enabled=False)
        )
        self._graph = self._compile_graph()

    def _thread_config(self, rfq_id: str, generation: int) -> RunnableConfig:
        return {"configurable": {"thread_id": f"{rfq_id}:execution:{generation}"}}

    def _compile_graph(self) -> Any:
        builder: StateGraph[ProcurementGraphState] = StateGraph(ProcurementGraphState)
        builder.add_node("dispatch_vendors", lambda state: {})
        builder.add_node("settle", lambda state: {})
        builder.add_node("run_ai_vendor", self._node_run_ai_vendor)
        builder.add_node("prepare_human_seat", self._node_prepare_human_seat)
        builder.add_node("await_human_vendor", self._node_await_human_vendor)
        builder.add_node("process_human_turn", self._node_process_human_turn)
        builder.add_node("score_and_rank", self._node_score_and_rank)
        builder.add_node("await_buyer_decision", self._node_await_buyer_decision)

        builder.add_edge(START, "dispatch_vendors")
        builder.add_conditional_edges(
            "dispatch_vendors",
            self._route_initial_branches,
            ["run_ai_vendor", "prepare_human_seat", "process_human_turn", "settle"],
        )
        for branch in ("run_ai_vendor", "prepare_human_seat", "process_human_turn"):
            builder.add_edge(branch, "settle")
        builder.add_edge("await_human_vendor", END)
        builder.add_conditional_edges(
            "settle",
            self._route_after_branches,
            ["await_human_vendor", "score_and_rank", END],
        )
        builder.add_conditional_edges(
            "score_and_rank",
            self._route_after_ranking,
            {"await_buyer_decision": "await_buyer_decision", END: END},
        )
        builder.add_edge("await_buyer_decision", END)
        return builder.compile(checkpointer=self._checkpointer)

    async def start_rfq(self, rfq_id: str) -> RfqBundle:
        bundle = self._repo.get_rfq_bundle(rfq_id)
        if bundle.rfq.status != "Draft":
            raise ConflictError(f"RFQ {rfq_id} cannot start from status {bundle.rfq.status}")
        return await self.execute_rfq(rfq_id)

    async def execute_rfq(self, rfq_id: str) -> RfqBundle:
        """Start or continue work using the persisted actor rounds as progress."""
        await asyncio.to_thread(self._repo.expire_due_human_threads, rfq_id, now=self._clock())
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, rfq_id)
        if not execution_remaining(bundle):
            return bundle
        lease = await asyncio.to_thread(self._repo.claim_execution, rfq_id, now=self._clock())
        if lease is not None:
            try:
                await self._run_owned(lease)
            finally:
                await asyncio.to_thread(self._repo.release_execution, lease)
        return await asyncio.to_thread(self._repo.get_rfq_bundle, rfq_id)

    async def _run_owned(self, lease: ExecutionLease, *, human_only: bool = False) -> None:
        token = self._lease.set(lease)
        limit = asyncio.timeout(EXECUTION_SLICE_SECONDS)
        try:
            async with limit:
                if lease.abandons >= MAX_ABANDONED_LEASES:
                    bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, lease.rfq_id)
                    for thread in bundle.threads:
                        if thread.status == "ProcessingHuman" or (
                            thread.status == "Active" and not human_only
                        ):
                            await asyncio.to_thread(
                                self._isolate_thread_error,
                                rfq_id=lease.rfq_id,
                                thread=thread,
                                version=thread.version,
                                exc=UpstreamLLMError("Execution lease recovery budget exhausted"),
                                lease=lease,
                            )
                await self._graph.ainvoke(
                    {"rfq_id": lease.rfq_id, "human_only": human_only},
                    config=self._thread_config(lease.rfq_id, lease.generation),
                    durability="sync",
                )
        except TimeoutError:
            # Completed actor turns and charged attempts survive the request budget.
            if not limit.expired():
                raise
        finally:
            self._lease.reset(token)

    async def submit_human_reply(
        self,
        rfq_id: str,
        thread_id: str,
        *,
        action: HumanAction,
        unit_price: float | None,
        delivery_days: int | None,
        payment_terms: PaymentTerm | None,
        message: str = "",
        turn_ref: str | None = None,
        invite_digest: str | None = None,
        invite_version: int | None = None,
        intent: ReplyIntent | None = None,
    ) -> RfqBundle:
        """Durably accept one authorized reply, then try to finish its buyer turn."""
        await self.check_human_timeouts(rfq_id)

        def _claim_and_record() -> ExecutionLease | RfqBundle:
            bundle = self._repo.get_rfq_bundle(rfq_id)
            if intent is not None and self._repo.read_reply(intent, now=self._clock()) is not None:
                return bundle
            if bundle.rfq.status != "Negotiating":
                raise ConflictError("This vendor turn is no longer open")
            lease = self._repo.claim_execution(rfq_id, now=self._clock())
            if lease is None:
                raise ConflictError("This vendor turn is no longer open")
            try:
                if (
                    intent is not None
                    and self._repo.read_reply(intent, now=self._clock()) is not None
                ):
                    self._repo.release_execution(lease)
                    return self._repo.get_rfq_bundle(rfq_id)
                bundle = self._repo.get_rfq_bundle(rfq_id)
                thread = next((t for t in bundle.threads if t.id == thread_id), None)
                if (
                    thread is None
                    or thread.turn_ref is None
                    or (turn_ref is not None and turn_ref != thread.turn_ref)
                ):
                    raise ConflictError("This vendor turn is no longer open")
                if thread.status == "WaitingHuman":
                    self._record_human_reply(
                        lease,
                        bundle.rfq,
                        thread,
                        action=action,
                        unit_price=unit_price,
                        delivery_days=delivery_days,
                        payment_terms=payment_terms,
                        message=message,
                        invite_digest=invite_digest,
                        invite_version=invite_version,
                        intent=intent,
                    )
                elif not (
                    thread.status == "ProcessingHuman"
                    and intent is not None
                    and thread.pending_reply_key == intent.key
                ):
                    raise ConflictError("This vendor turn is no longer open")
                return lease
            except Exception:
                self._repo.release_execution(lease)
                raise

        claimed = await asyncio.to_thread(_claim_and_record)
        if not isinstance(claimed, ExecutionLease):
            return claimed
        try:
            await self._run_owned(claimed, human_only=True)
            return await asyncio.to_thread(self._repo.get_rfq_bundle, rfq_id)
        finally:
            await asyncio.to_thread(self._repo.release_execution, claimed)

    async def check_human_timeouts(self, rfq_id: str) -> list[str]:
        """Commit any due deadlines and settle a timed-out run when all work is done."""
        expired = await asyncio.to_thread(
            self._repo.expire_due_human_threads, rfq_id, now=self._clock()
        )
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, rfq_id)
        states = {thread.status for thread in bundle.threads}
        if (
            bundle.rfq.status == "Negotiating"
            and "TimedOut" in states
            and not (states & _UNFINISHED_THREAD_STATES)
        ):
            try:
                await self.execute_rfq(rfq_id)
            except InFlightIdempotencyError:
                return expired
        return expired

    def decide_rfq_sync(
        self,
        rfq_id: str,
        *,
        expected_version: int,
        decision: BuyerDecisionAction,
        selected_thread_id: str | None = None,
        reason: str | None = None,
        owner_digest: str | None = None,
        transaction: Session | None = None,
    ) -> RfqBundle:
        now = ensure_utc(self._clock())
        with self._repo.buyer_write(
            rfq_id, owner_digest=owner_digest, now=now, transaction=transaction
        ) as txn:
            bundle = self._repo.get_rfq_bundle(rfq_id, transaction=txn)
            if bundle.rfq.status in {"Approved", "Rejected"}:
                raise ImmutableRfqError(f"RFQ {rfq_id} is immutable ({bundle.rfq.status})")
            if bundle.rfq.status != "PendingApproval":
                raise ConflictError(f"RFQ {rfq_id} is not PendingApproval ({bundle.rfq.status})")
            if expected_version != bundle.rfq.version:
                raise ConflictError(f"Version conflict deciding RFQ {rfq_id}")

            winner_id = self._resolve_winner_id(bundle, decision, selected_thread_id)
            self._repo.transition_rfq_status(
                rfq_id,
                expected_version=expected_version,
                new_status="Rejected" if decision == "REJECT_ALL" else "Approved",
                winning_thread_id=winner_id,
                decision_reason=reason,
                decision_action=decision,
                now=now,
                transaction=txn,
            )
            return self._repo.get_rfq_bundle(rfq_id, transaction=txn)

    async def decide_rfq(
        self,
        rfq_id: str,
        *,
        expected_version: int,
        decision: BuyerDecisionAction,
        selected_thread_id: str | None = None,
        reason: str | None = None,
        owner_digest: str | None = None,
        transaction: Session | None = None,
    ) -> RfqBundle:
        """Apply an explicit buyer decision from committed state without resuming inference."""
        if transaction is not None:
            return self.decide_rfq_sync(
                rfq_id,
                expected_version=expected_version,
                decision=decision,
                selected_thread_id=selected_thread_id,
                reason=reason,
                owner_digest=owner_digest,
                transaction=transaction,
            )
        return await asyncio.to_thread(
            self.decide_rfq_sync,
            rfq_id,
            expected_version=expected_version,
            decision=decision,
            selected_thread_id=selected_thread_id,
            reason=reason,
            owner_digest=owner_digest,
        )

    def cancel_rfq_sync(
        self,
        rfq_id: str,
        *,
        expected_version: int,
        reason: str | None = None,
        owner_digest: str | None = None,
        transaction: Session | None = None,
    ) -> RfqBundle:
        now = ensure_utc(self._clock())
        with self._repo.buyer_write(
            rfq_id, owner_digest=owner_digest, now=now, transaction=transaction
        ) as txn:
            bundle = self._repo.get_rfq_bundle(rfq_id, transaction=txn)
            if bundle.rfq.status in FINALIZED_RFQ_STATUSES:
                raise ImmutableRfqError(f"RFQ {rfq_id} is immutable ({bundle.rfq.status})")
            if bundle.rfq.status not in {"Draft", "Negotiating"}:
                raise ConflictError(
                    f"RFQ {rfq_id} cannot be cancelled in status {bundle.rfq.status}"
                )
            if expected_version != bundle.rfq.version:
                raise ConflictError(f"Version conflict cancelling RFQ {rfq_id}")
            self._repo.cancel_open_threads(rfq_id, now=now, transaction=txn)
            self._repo.transition_rfq_status(
                rfq_id,
                expected_version=expected_version,
                new_status="Cancelled",
                winning_thread_id=None,
                decision_reason=reason,
                decision_action=None,
                now=now,
                transaction=txn,
            )
            return self._repo.get_rfq_bundle(rfq_id, transaction=txn)

    async def cancel_rfq(
        self,
        rfq_id: str,
        *,
        expected_version: int,
        reason: str | None = None,
        owner_digest: str | None = None,
        transaction: Session | None = None,
    ) -> RfqBundle:
        """Transition a Draft or Negotiating RFQ to terminal Cancelled state."""
        if transaction is not None:
            return self.cancel_rfq_sync(
                rfq_id,
                expected_version=expected_version,
                reason=reason,
                owner_digest=owner_digest,
                transaction=transaction,
            )
        return await asyncio.to_thread(
            self.cancel_rfq_sync,
            rfq_id,
            expected_version=expected_version,
            reason=reason,
            owner_digest=owner_digest,
        )

    @staticmethod
    def _resolve_winner_id(
        bundle: RfqBundle, decision: BuyerDecisionAction, selected_thread_id: str | None
    ) -> str | None:
        if selected_thread_id is not None and decision != "SWITCH_AND_APPROVE":
            raise ValueError("selectedThreadId is only allowed when decision is SWITCH_AND_APPROVE")
        if decision == "REJECT_ALL":
            return None
        ranked = rank_vendor_offers(bundle)
        if not ranked:
            raise ValueError("No compliant vendor offers available to approve")
        if decision == "SWITCH_AND_APPROVE":
            if selected_thread_id is None or selected_thread_id not in {
                item.thread.id for item in ranked[1:]
            }:
                raise ValueError("selectedThreadId must reference an eligible alternative")
            return selected_thread_id
        return ranked[0].thread.id

    def rerun_no_deal_sync(
        self,
        parent_rfq_id: str,
        *,
        target_unit_price: float | None = None,
        max_unit_price: float | None = None,
        max_delivery_days: int | None = None,
        scoring_preset: ScoringPreset | None = None,
        custom_weights: ScoringWeights | None = None,
        owner_digest: str | None = None,
        transaction: Session | None = None,
    ) -> tuple[str, dict[str, str]]:
        now = ensure_utc(self._clock())
        with self._repo.buyer_write(
            parent_rfq_id, owner_digest=owner_digest, now=now, transaction=transaction
        ) as txn:
            parent = self._repo.get_rfq_bundle(parent_rfq_id, transaction=txn)
            rfq = parent.rfq
            if rfq.status not in {"NoDeal", "Failed"}:
                raise ConflictError(f"RFQ {parent_rfq_id} cannot rerun from status {rfq.status}")

            existing = rules_from_rfq(rfq)
            rules = BuyerRules(
                target_unit_price=target_unit_price
                if target_unit_price is not None
                else existing.target_unit_price,
                max_unit_price=max_unit_price
                if max_unit_price is not None
                else existing.max_unit_price,
                max_delivery_days=max_delivery_days
                if max_delivery_days is not None
                else existing.max_delivery_days,
                allowed_payment_terms=existing.allowed_payment_terms,
            )
            previous_preset = ScoringPreset(rfq.scoring_preset)
            preset = scoring_preset if scoring_preset is not None else previous_preset
            if custom_weights is not None and scoring_preset != ScoringPreset.CUSTOM:
                raise ValueError("customWeights requires scoringPreset CUSTOM")
            if preset == previous_preset and custom_weights is None:
                weights = weights_from_rfq(rfq)
            else:
                weights = resolve_weights(preset, custom_weights)

            return self._repo.create_rfq(
                item_name=rfq.item_name,
                quantity=rfq.quantity,
                buyer_rules=rules,
                preferred_payment_term=rfq.preferred_payment_term,
                scoring_preset=preset,
                weights=weights,
                vendors=[(t.vendor_key, t.vendor_name, t.mode) for t in parent.threads],
                parent_rfq_id=parent_rfq_id,
                scenario_key=rfq.scenario_key,
                now=now,
                owner_digest=owner_digest,
                transaction=txn,
            )

    async def rerun_no_deal(
        self,
        parent_rfq_id: str,
        *,
        target_unit_price: float | None = None,
        max_unit_price: float | None = None,
        max_delivery_days: int | None = None,
        scoring_preset: ScoringPreset | None = None,
        custom_weights: ScoringWeights | None = None,
        owner_digest: str | None = None,
        transaction: Session | None = None,
    ) -> tuple[str, dict[str, str]]:
        """Clone an eligible terminal RFQ into a fresh linked attempt."""
        if transaction is not None:
            return self.rerun_no_deal_sync(
                parent_rfq_id,
                target_unit_price=target_unit_price,
                max_unit_price=max_unit_price,
                max_delivery_days=max_delivery_days,
                scoring_preset=scoring_preset,
                custom_weights=custom_weights,
                owner_digest=owner_digest,
                transaction=transaction,
            )
        return await asyncio.to_thread(
            self.rerun_no_deal_sync,
            parent_rfq_id,
            target_unit_price=target_unit_price,
            max_unit_price=max_unit_price,
            max_delivery_days=max_delivery_days,
            scoring_preset=scoring_preset,
            custom_weights=custom_weights,
            owner_digest=owner_digest,
        )

    async def _route_initial_branches(self, state: ProcurementGraphState) -> list[Send] | str:
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, state["rfq_id"])
        sends = []
        for thread in bundle.threads:
            if thread.status == "ProcessingHuman":
                node = "process_human_turn"
            elif thread.status == "Active" and not state.get("human_only"):
                node = "run_ai_vendor" if thread.mode == "AI" else "prepare_human_seat"
            else:
                continue
            sends.append(Send(node, {"rfq_id": state["rfq_id"], "thread_id": thread.id}))
        return sends or "settle"

    async def _route_after_branches(self, state: ProcurementGraphState) -> str:
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, state["rfq_id"])
        states = {thread.status for thread in bundle.threads}
        if states & {"Active", "ProcessingHuman"}:
            return str(END)
        if "WaitingHuman" in states:
            return "await_human_vendor"
        return "score_and_rank"

    async def _route_after_ranking(self, state: ProcurementGraphState) -> str:
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, state["rfq_id"])
        return "await_buyer_decision" if bundle.rfq.status == "PendingApproval" else str(END)

    async def _node_await_human_vendor(self, state: ProcurementGraphState) -> dict[str, Any]:
        """Pure pause node: zero LLM calls or DB writes before interrupt()."""
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, state["rfq_id"])
        seat = next(thread for thread in bundle.threads if thread.mode == "LIVE_HUMAN")
        interrupt({"type": "HUMAN_VENDOR_TURN", "turnRef": seat.turn_ref})
        return {}

    async def _node_await_buyer_decision(self, state: ProcurementGraphState) -> dict[str, Any]:
        """Pure pause node: zero LLM calls or DB writes before interrupt()."""
        interrupt({"type": "BUYER_APPROVAL", "rfq_id": state["rfq_id"]})
        return {}

    async def _propose_turn(
        self,
        *,
        ctx: TurnContext,
        rules: BuyerRules,
        retry_on_blocked: bool,
    ) -> tuple[TurnAction | None, GuardrailResult, bool, int, dict[str, int] | None]:
        """Invoke ModelAdapter with 1 retry on malformed JSON (and policy breach for buyer)."""
        lease = self._lease.get()

        async def reserve() -> None:
            reserved = await asyncio.to_thread(
                self._repo.reserve_inference,
                lease,
                ctx.thread_id,
                f"{ctx.role}:{ctx.round_number}",
                now=self._clock(),
            )
            if not reserved:
                raise UpstreamLLMError("Model attempt budget exhausted for this actor turn")

        defers_reservation = getattr(self._model, "defers_inference_reservation", None)
        live_adapter = isinstance(self._model, CerebrasAdapter) or (
            callable(defers_reservation) and defers_reservation(ctx)
        )
        if not live_adapter:
            await reserve()
        started = time.monotonic()
        retry_hint: str | None = None
        last_action: TurnAction | None = None
        last_result: GuardrailResult | None = None
        retry_used = False
        total_usage: TokenUsage | None = None
        propose_with_usage = getattr(self._model, "propose_turn_with_usage", None)

        for attempt in range(2):
            turn_ctx = ctx if attempt == 0 else replace(ctx, retry_hint=retry_hint)
            if isinstance(self._model, CerebrasAdapter):
                turn_out = await self._model.propose_turn_with_usage(
                    turn_ctx, before_dispatch=reserve if attempt == 0 else None
                )
                raw = turn_out.raw
                if turn_out.usage is not None:
                    total_usage = (
                        turn_out.usage if total_usage is None else total_usage + turn_out.usage
                    )
            elif callable(propose_with_usage):
                if live_adapter:
                    turn_out = await propose_with_usage(
                        turn_ctx, before_dispatch=reserve if attempt == 0 else None
                    )
                else:
                    turn_out = await propose_with_usage(turn_ctx)
                raw = turn_out.raw
                if turn_out.usage is not None:
                    total_usage = (
                        turn_out.usage if total_usage is None else total_usage + turn_out.usage
                    )
            else:
                raw = await self._model.propose_turn(turn_ctx)
            last_action = _extract_action(raw)
            last_result = validate_turn_proposal(raw, rules)

            enforce_round1_hold = self._max_rounds > 1 and not getattr(
                self._model, "allows_baseline_round1_accept", False
            )
            yellow_r1_accept = (
                ctx.role == "BUYER_AI"
                and ctx.round_number == 1
                and enforce_round1_hold
                and last_action == "ACCEPT"
                and ctx.last_offer_unit_price is not None
                and ctx.last_offer_unit_price > rules.target_unit_price
            )
            should_retry = (
                last_result.needs_retry
                or (retry_on_blocked and last_result.status == GuardrailStatus.BLOCKED)
                or (retry_on_blocked and yellow_r1_accept)
            )
            if not should_retry or attempt == 1:
                break
            retry_used = True
            if yellow_r1_accept:
                retry_hint = (
                    f"Round 1 offer {ctx.last_offer_unit_price} exceeds target "
                    f"{rules.target_unit_price}; propose COUNTER_OFFER instead of ACCEPT."
                )
            else:
                retry_hint = "; ".join(last_result.violations) or "Return valid bounded JSON."

        assert last_result is not None
        offer = last_result.offer
        if (
            last_action == "ACCEPT"
            and offer is not None
            and (offer.unit_price, offer.delivery_days, offer.payment_terms)
            != (
                ctx.last_offer_unit_price,
                ctx.last_offer_delivery_days,
                ctx.last_offer_payment_terms,
            )
        ):
            last_action = "COUNTER_OFFER"
        latency_ms = max(0, int((time.monotonic() - started) * 1000))
        model_name = str(
            getattr(self._model, "_model", getattr(self._model, "inference_mode", "unknown"))
        )
        usage_dict = (
            {
                "prompt_tokens": total_usage.prompt_tokens,
                "completion_tokens": total_usage.completion_tokens,
                "total_tokens": total_usage.total_tokens,
            }
            if total_usage is not None
            else None
        )
        record_llm_generation(
            self._observability,
            rfq_id=ctx.rfq_id,
            thread_id=ctx.thread_id,
            round_number=ctx.round_number,
            role=ctx.role,
            model=model_name,
            latency_ms=latency_ms,
            guardrail_status=last_result.status.value,
            retry_used=retry_used,
            prompt_tokens=total_usage.prompt_tokens if total_usage is not None else None,
            completion_tokens=total_usage.completion_tokens if total_usage is not None else None,
            total_tokens=total_usage.total_tokens if total_usage is not None else None,
        )
        return last_action, last_result, retry_used, latency_ms, usage_dict

    def _finish_human_receipt(self, thread: VendorThreadRecord, *, transaction: Session) -> None:
        if thread.pending_reply_key is not None and self._vendor_receipt is not None:
            bundle = self._repo.get_rfq_bundle(thread.rfq_id, transaction=transaction)
            body = self._vendor_receipt(bundle, thread.id)
            self._repo.finish_reply(thread, body, transaction=transaction)

    def _isolate_thread_error(
        self,
        *,
        rfq_id: str,
        thread: VendorThreadRecord,
        version: int,
        exc: UpstreamLLMError,
        lease: ExecutionLease | None = None,
    ) -> None:
        now = ensure_utc(self._clock())
        safe_msg = str(redact_sensitive(str(exc)))[:500]
        active_lease = lease if lease is not None else self._lease.get()
        with self._repo.execution_write(active_lease, now=now) as txn:
            self._repo.append_event(
                rfq_id,
                "THREAD_ERROR",
                {"vendor_key": thread.vendor_key, "error": safe_msg},
                thread_id=thread.id,
                now=now,
                transaction=txn,
            )
            self._repo.update_thread(
                thread.id,
                expected_version=version,
                status="Error",
                now=now,
                clear_deadline=True,
                transaction=txn,
            )
            self._finish_human_receipt(thread, transaction=txn)

    async def _execute_ai_vendor_turn(
        self,
        *,
        rfq: RfqRecord,
        thread: VendorThreadRecord,
        round_num: int,
        version: int,
        buyer_offer: tuple[float | None, int | None, PaymentTerm | None],
        rules: BuyerRules,
        weights: ScoringWeights,
        competitive_hint: str | None = None,
    ) -> tuple[int, bool, TurnAction | None, GuardrailResult | None]:
        b_price, b_days, b_terms = buyer_offer
        ctx = TurnContext(
            role="VENDOR_AI",
            rfq_id=rfq.id,
            thread_id=thread.id,
            item_name=rfq.item_name,
            quantity=rfq.quantity,
            round_number=round_num,
            buyer_rules=rules,
            preferred_payment_term=cast(PaymentTerm, rfq.preferred_payment_term),
            persona=self._personas.get(thread.vendor_key),
            last_offer_unit_price=b_price,
            last_offer_delivery_days=b_days,
            last_offer_payment_terms=b_terms,
            vendor_key=thread.vendor_key,
            competitive_hint=competitive_hint,
        )
        v_action, v_check, retry_used, latency_ms, v_usage = await self._propose_turn(
            ctx=ctx,
            rules=rules,
            retry_on_blocked=False,
        )
        now = ensure_utc(self._clock())
        lease = self._lease.get()
        inference_mode = getattr(self._model, "inference_mode", None)

        def _commit_vendor_turn() -> tuple[int, bool, TurnAction | None, GuardrailResult | None]:
            with self._repo.execution_write(lease, now=now) as txn:
                if v_check.status == GuardrailStatus.MALFORMED or v_check.offer is None:
                    if v_check.status == GuardrailStatus.WALK_AWAY:
                        self._repo.record_round(
                            rfq_id=rfq.id,
                            thread_id=thread.id,
                            round_number=round_num,
                            actor="VENDOR_AI",
                            action="WALK_AWAY",
                            message="Vendor exited negotiation.",
                            guardrail_status="WALK_AWAY",
                            retry_used=retry_used,
                            latency_ms=latency_ms,
                            inference_mode=inference_mode,
                            token_usage=v_usage,
                            now=now,
                            transaction=txn,
                        )
                        updated = self._repo.update_thread(
                            thread.id,
                            expected_version=version,
                            status="WalkedAway",
                            current_round=round_num,
                            now=now,
                            transaction=txn,
                        )
                        return updated.version, True, v_action, v_check

                    self._repo.record_round(
                        rfq_id=rfq.id,
                        thread_id=thread.id,
                        round_number=round_num,
                        actor="VENDOR_AI",
                        action="BLOCKED",
                        message="Malformed vendor output after retry.",
                        guardrail_status=GuardrailStatus.MALFORMED.value,
                        guardrail_violations=v_check.violations,
                        retry_used=retry_used,
                        latency_ms=latency_ms,
                        inference_mode=inference_mode,
                        token_usage=v_usage,
                        now=now,
                        transaction=txn,
                    )
                    updated = self._repo.update_thread(
                        thread.id,
                        expected_version=version,
                        status="InvalidOrBlocked",
                        current_round=round_num,
                        now=now,
                        transaction=txn,
                    )
                    return updated.version, True, v_action, v_check

                v_offer = v_check.offer
                self._repo.record_round(
                    rfq_id=rfq.id,
                    thread_id=thread.id,
                    round_number=round_num,
                    actor="VENDOR_AI",
                    action=v_action or "COUNTER_OFFER",
                    unit_price=v_offer.unit_price,
                    delivery_days=v_offer.delivery_days,
                    payment_terms=v_offer.payment_terms,
                    message=v_offer.message,
                    guardrail_status=v_check.status.value,
                    guardrail_violations=v_check.violations,
                    retry_used=retry_used,
                    latency_ms=latency_ms,
                    inference_mode=inference_mode,
                    token_usage=v_usage,
                    now=now,
                    transaction=txn,
                )
                is_vendor_accept = (
                    v_action == "ACCEPT"
                    and round_num >= 2
                    and b_price is not None
                    and v_check.status == GuardrailStatus.PASSED
                )
                score_payload = (
                    _score_fields(v_offer, rules, weights) if is_vendor_accept else _empty_scores()
                )
                updated = self._repo.update_thread(
                    thread.id,
                    expected_version=version,
                    status="Converged" if is_vendor_accept else "Active",
                    current_round=round_num,
                    latest_unit_price=v_offer.unit_price,
                    latest_delivery_days=v_offer.delivery_days,
                    latest_payment_terms=v_offer.payment_terms,
                    latest_message=v_offer.message,
                    **score_payload,
                    now=now,
                    transaction=txn,
                )
                return updated.version, is_vendor_accept, v_action, v_check

        return await asyncio.to_thread(_commit_vendor_turn)

    async def _node_run_ai_vendor(self, state: ProcurementGraphState) -> dict[str, Any]:
        """Resume this vendor at the first uncommitted actor-turn."""
        rfq_id, thread_id = state["rfq_id"], state["thread_id"]
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, rfq_id)
        rfq = bundle.rfq
        thread = next(t for t in bundle.threads if t.id == thread_id)
        rules, weights = rules_from_rfq(rfq), weights_from_rfq(rfq)
        version = thread.version
        history = {
            (row.round_number, row.actor): row
            for row in bundle.rounds
            if row.thread_id == thread_id
        }
        buyer_offer: tuple[float | None, int | None, PaymentTerm | None] = (None, None, None)
        lease = self._lease.get()
        inference_mode = getattr(self._model, "inference_mode", None)
        try:
            for round_num in range(1, self._max_rounds + 1):
                saved_buyer = history.get((round_num, "BUYER_AI"))
                if saved_buyer is not None:
                    buyer_offer = (
                        saved_buyer.unit_price,
                        saved_buyer.delivery_days,
                        cast(PaymentTerm | None, saved_buyer.payment_terms),
                    )
                    if round_num < self._max_rounds:
                        continue

                hint = None
                if round_num >= 2:
                    live_bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, rfq_id)
                    hint = _competitive_hint(live_bundle, thread_id, round_num, rules, weights)

                saved_vendor = history.get((round_num, "VENDOR_AI"))
                if saved_vendor is None:
                    version, done, _, v_check = await self._execute_ai_vendor_turn(
                        rfq=rfq,
                        thread=thread,
                        round_num=round_num,
                        version=version,
                        buyer_offer=buyer_offer,
                        rules=rules,
                        weights=weights,
                        competitive_hint=hint,
                    )
                    if done:
                        return {}
                else:
                    v_check = _recorded_offer(saved_vendor)

                if v_check is None or v_check.offer is None:
                    raise UpstreamLLMError("Stored vendor round has no usable offer")
                vendor_offer = v_check.offer
                if saved_buyer is not None:
                    # An older build could commit the cap's final counter before setting its status.
                    await asyncio.to_thread(
                        self._close_capped_thread_tx,
                        lease,
                        thread,
                        version,
                        v_check,
                        rules,
                        weights,
                        now=self._clock(),
                    )
                    return {}

                if round_num >= 2:
                    live_bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, rfq_id)
                    hint = _competitive_hint(live_bundle, thread_id, round_num, rules, weights)

                buyer_ctx = TurnContext(
                    role="BUYER_AI",
                    rfq_id=rfq_id,
                    thread_id=thread_id,
                    item_name=rfq.item_name,
                    quantity=rfq.quantity,
                    round_number=round_num,
                    buyer_rules=rules,
                    preferred_payment_term=cast(PaymentTerm, rfq.preferred_payment_term),
                    persona=self._personas.get(thread.vendor_key),
                    last_offer_unit_price=vendor_offer.unit_price,
                    last_offer_delivery_days=vendor_offer.delivery_days,
                    last_offer_payment_terms=vendor_offer.payment_terms,
                    last_vendor_message=vendor_offer.message,
                    vendor_key=thread.vendor_key,
                    competitive_hint=hint,
                )
                action, check, retried, latency, b_usage = await self._propose_turn(
                    ctx=buyer_ctx, rules=rules, retry_on_blocked=True
                )
                finished, next_offer = await asyncio.to_thread(
                    self._commit_ai_buyer_turn,
                    lease,
                    rfq_id=rfq_id,
                    thread=thread,
                    version=version,
                    round_num=round_num,
                    rules=rules,
                    weights=weights,
                    preferred_payment_term=cast(PaymentTerm, rfq.preferred_payment_term),
                    vendor_offer=vendor_offer,
                    v_check=v_check,
                    action=action,
                    check=check,
                    retried=retried,
                    latency=latency,
                    inference_mode=inference_mode,
                    b_usage=b_usage,
                    now=self._clock(),
                )
                if finished:
                    return {}
                assert next_offer is not None
                buyer_offer = next_offer
        except UpstreamLLMError as exc:
            await asyncio.to_thread(
                self._isolate_thread_error,
                rfq_id=rfq_id,
                thread=thread,
                version=version,
                exc=exc,
                lease=lease,
            )
        return {}

    def _close_capped_thread_tx(
        self,
        lease: ExecutionLease,
        thread: VendorThreadRecord,
        version: int,
        check: GuardrailResult,
        rules: BuyerRules,
        weights: ScoringWeights,
        *,
        now: datetime,
    ) -> None:
        with self._repo.execution_write(lease, now=now) as txn:
            self._close_capped_thread(
                thread, version, check, rules, weights, now=now, transaction=txn
            )

    def _commit_ai_buyer_turn(
        self,
        lease: ExecutionLease,
        *,
        rfq_id: str,
        thread: VendorThreadRecord,
        version: int,
        round_num: int,
        rules: BuyerRules,
        weights: ScoringWeights,
        preferred_payment_term: PaymentTerm,
        vendor_offer: StructuredOffer,
        v_check: GuardrailResult,
        action: TurnAction | None,
        check: GuardrailResult,
        retried: bool,
        latency: int,
        inference_mode: str | None,
        b_usage: dict[str, int] | None,
        now: datetime,
    ) -> tuple[bool, tuple[float | None, int | None, PaymentTerm | None] | None]:
        with self._repo.execution_write(lease, now=now) as txn:
            offer = check.offer
            walked_away = check.status == GuardrailStatus.WALK_AWAY
            closed_action = "WALK_AWAY" if walked_away else "BLOCKED"
            closed_status = "WalkedAway" if walked_away else "InvalidOrBlocked"
            closed_message = (
                "Buyer ended the negotiation."
                if walked_away
                else "Buyer turn blocked by deterministic guardrails."
            )
            blocked = check.status != GuardrailStatus.PASSED or offer is None
            round1_yellow_hold = (
                round_num == 1
                and self._max_rounds > 1
                and not getattr(self._model, "allows_baseline_round1_accept", False)
                and vendor_offer.unit_price > rules.target_unit_price
            )
            accepted = (
                not blocked and action == "ACCEPT" and v_check.passed and not round1_yellow_hold
            )
            if not blocked and action == "ACCEPT" and round1_yellow_hold:
                offer = _yellow_round1_counter_offer(rules, vendor_offer, preferred_payment_term)
            published = vendor_offer if accepted else (None if blocked else offer)
            self._repo.record_round(
                rfq_id=rfq_id,
                thread_id=thread.id,
                round_number=round_num,
                actor="BUYER_AI",
                action=closed_action if blocked else ("ACCEPT" if accepted else "COUNTER_OFFER"),
                unit_price=published.unit_price if published else None,
                delivery_days=published.delivery_days if published else None,
                payment_terms=published.payment_terms if published else None,
                message=offer.message if offer and not blocked else closed_message,
                guardrail_status=check.status.value,
                guardrail_violations=check.violations,
                retry_used=retried,
                latency_ms=latency,
                inference_mode=inference_mode,
                token_usage=b_usage,
                now=now,
                transaction=txn,
            )
            if blocked or accepted:
                self._repo.update_thread(
                    thread.id,
                    expected_version=version,
                    status="Converged" if accepted else closed_status,
                    current_round=round_num,
                    **_score_fields(vendor_offer if accepted else None, rules, weights),
                    now=now,
                    transaction=txn,
                )
                return True, None
            if round_num == self._max_rounds:
                self._close_capped_thread(
                    thread, version, v_check, rules, weights, now=now, transaction=txn
                )
                return True, None
            assert published is not None
            return False, (
                published.unit_price,
                published.delivery_days,
                published.payment_terms,
            )

    def _close_capped_thread(
        self,
        thread: VendorThreadRecord,
        version: int,
        check: GuardrailResult,
        rules: BuyerRules,
        weights: ScoringWeights,
        *,
        now: datetime,
        transaction: Session,
    ) -> None:
        self._repo.update_thread(
            thread.id,
            expected_version=version,
            status="MaxRoundsReached" if check.passed else "InvalidOrBlocked",
            current_round=self._max_rounds,
            **_score_fields(check.offer if check.passed else None, rules, weights),
            now=now,
            transaction=transaction,
        )

    async def _open_buyer_human_round(
        self,
        *,
        rfq: RfqRecord,
        thread: VendorThreadRecord,
        round_num: int,
        last_check: GuardrailResult | None = None,
    ) -> dict[str, Any]:
        rules, weights = rules_from_rfq(rfq), weights_from_rfq(rfq)
        last_offer = last_check.offer if last_check is not None else None
        hint = None
        if round_num >= 2:
            live_bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, rfq.id)
            hint = _competitive_hint(live_bundle, thread.id, round_num, rules, weights)
        buyer_ctx = TurnContext(
            role="BUYER_AI",
            rfq_id=rfq.id,
            thread_id=thread.id,
            item_name=rfq.item_name,
            quantity=rfq.quantity,
            round_number=round_num,
            buyer_rules=rules,
            preferred_payment_term=cast(PaymentTerm, rfq.preferred_payment_term),
            persona=self._personas.get(thread.vendor_key),
            last_offer_unit_price=last_offer.unit_price if last_offer else None,
            last_offer_delivery_days=last_offer.delivery_days if last_offer else None,
            last_offer_payment_terms=last_offer.payment_terms if last_offer else None,
            last_vendor_message=last_offer.message if last_offer else None,
            competitive_hint=hint,
        )
        lease = self._lease.get()
        inference_mode = getattr(self._model, "inference_mode", None)
        try:
            b_action, b_check, b_retry, b_ms, b_usage = await self._propose_turn(
                ctx=buyer_ctx, rules=rules, retry_on_blocked=True
            )
        except UpstreamLLMError as exc:
            await asyncio.to_thread(
                self._isolate_thread_error,
                rfq_id=rfq.id,
                thread=thread,
                version=thread.version,
                exc=exc,
                lease=lease,
            )
            return {}

        now = ensure_utc(self._clock())

        def _commit_human_buyer_turn() -> None:
            with self._repo.execution_write(lease, now=now) as txn:
                if b_check.status != GuardrailStatus.PASSED or b_check.offer is None:
                    walked_away = b_check.status == GuardrailStatus.WALK_AWAY
                    self._repo.record_round(
                        rfq_id=rfq.id,
                        thread_id=thread.id,
                        round_number=round_num,
                        actor="BUYER_AI",
                        action="WALK_AWAY" if walked_away else "BLOCKED",
                        message=(
                            "Buyer ended the negotiation."
                            if walked_away
                            else "Buyer counter blocked by deterministic guardrails."
                        ),
                        guardrail_status=b_check.status.value,
                        guardrail_violations=b_check.violations,
                        retry_used=b_retry,
                        latency_ms=b_ms,
                        inference_mode=inference_mode,
                        token_usage=b_usage,
                        now=now,
                        transaction=txn,
                    )
                    self._repo.update_thread(
                        thread.id,
                        expected_version=thread.version,
                        status="WalkedAway" if walked_away else "InvalidOrBlocked",
                        current_round=round_num,
                        clear_deadline=True,
                        **_empty_scores(),
                        now=now,
                        transaction=txn,
                    )
                    self._finish_human_receipt(thread, transaction=txn)
                    return

                b_offer = b_check.offer
                human_offer_compliant = (
                    last_check is not None
                    and last_check.status == GuardrailStatus.PASSED
                    and last_offer is not None
                )
                human_round1_yellow_hold = (
                    round_num == 2
                    and self._max_rounds > 1
                    and last_offer is not None
                    and last_offer.unit_price > rules.target_unit_price
                )
                if (
                    b_action == "ACCEPT"
                    and human_offer_compliant
                    and last_offer is not None
                    and not human_round1_yellow_hold
                ):
                    self._repo.record_round(
                        rfq_id=rfq.id,
                        thread_id=thread.id,
                        round_number=round_num,
                        actor="BUYER_AI",
                        action="ACCEPT",
                        unit_price=last_offer.unit_price,
                        delivery_days=last_offer.delivery_days,
                        payment_terms=last_offer.payment_terms,
                        message=b_offer.message,
                        guardrail_status=GuardrailStatus.PASSED.value,
                        retry_used=b_retry,
                        latency_ms=b_ms,
                        now=now,
                        inference_mode=inference_mode,
                        token_usage=b_usage,
                        transaction=txn,
                    )
                    self._repo.update_thread(
                        thread.id,
                        expected_version=thread.version,
                        status="Converged",
                        current_round=round_num,
                        clear_deadline=True,
                        **_score_fields(last_offer, rules, weights),
                        now=now,
                        transaction=txn,
                    )
                    self._finish_human_receipt(thread, transaction=txn)
                    return

                if b_action == "ACCEPT" and human_round1_yellow_hold and last_offer is not None:
                    b_offer = _yellow_round1_counter_offer(
                        rules,
                        last_offer,
                        cast(PaymentTerm, rfq.preferred_payment_term),
                    )
                self._repo.record_round(
                    rfq_id=rfq.id,
                    thread_id=thread.id,
                    round_number=round_num,
                    actor="BUYER_AI",
                    action="COUNTER_OFFER",
                    unit_price=b_offer.unit_price,
                    delivery_days=b_offer.delivery_days,
                    payment_terms=b_offer.payment_terms,
                    message=b_offer.message,
                    guardrail_status=GuardrailStatus.PASSED.value,
                    retry_used=b_retry,
                    latency_ms=b_ms,
                    inference_mode=inference_mode,
                    token_usage=b_usage,
                    now=now,
                    transaction=txn,
                )
                self._repo.set_human_deadline(
                    thread.id,
                    expected_version=thread.version,
                    deadline=now + timedelta(seconds=self._human_timeout_seconds),
                    current_round=round_num,
                    now=now,
                    transaction=txn,
                )
                self._finish_human_receipt(thread, transaction=txn)

        await asyncio.to_thread(_commit_human_buyer_turn)
        return {}

    async def _node_prepare_human_seat(self, state: ProcurementGraphState) -> dict[str, Any]:
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, str(state["rfq_id"]))
        thread = next(t for t in bundle.threads if t.id == str(state.get("thread_id", "")))
        return await self._open_buyer_human_round(rfq=bundle.rfq, thread=thread, round_num=1)

    def _record_human_reply(
        self,
        lease: ExecutionLease,
        rfq: RfqRecord,
        thread: VendorThreadRecord,
        *,
        action: HumanAction,
        unit_price: float | None,
        delivery_days: int | None,
        payment_terms: PaymentTerm | None,
        message: str,
        invite_digest: str | None,
        invite_version: int | None,
        intent: ReplyIntent | None,
    ) -> None:
        now = self._clock()
        rules, weights = rules_from_rfq(rfq), weights_from_rfq(rfq)
        safe_msg = sanitize_untrusted_text(message)
        check = validate_turn_proposal(
            {
                "action": "WALK_AWAY" if action == "WALK_AWAY" else "COUNTER_OFFER",
                "unit_price": unit_price,
                "delivery_days": delivery_days,
                "payment_terms": payment_terms,
                "message": safe_msg,
            },
            rules,
        )
        offer = check.offer
        status = "ProcessingHuman"
        if action == "WALK_AWAY":
            status = "WalkedAway"
        elif thread.current_round >= self._max_rounds:
            status = "MaxRoundsReached" if check.passed else "InvalidOrBlocked"
        with self._repo.execution_write(lease, now=now) as txn:
            if intent is not None:
                self._repo.claim_idempotency(
                    intent.key,
                    intent.endpoint,
                    intent.body,
                    now=now,
                    transaction=txn,
                )
            self._repo.claim_human_turn(
                thread,
                now=now,
                invite_digest=invite_digest,
                invite_version=invite_version,
                pending_reply_key=intent.key if intent else None,
                transaction=txn,
            )
            self._repo.record_round(
                rfq_id=rfq.id,
                thread_id=thread.id,
                round_number=thread.current_round,
                actor="HUMAN_VENDOR",
                action=action,
                message=safe_msg,
                unit_price=offer.unit_price if offer else unit_price,
                delivery_days=offer.delivery_days if offer else delivery_days,
                payment_terms=offer.payment_terms if offer else payment_terms,
                guardrail_status="WALK_AWAY" if action == "WALK_AWAY" else check.status.value,
                guardrail_violations=check.violations if action == "OFFER" else None,
                now=now,
                transaction=txn,
            )
            updated = self._repo.update_thread(
                thread.id,
                expected_version=thread.version + 1,
                status=status,
                latest_unit_price=offer.unit_price if offer else unit_price,
                latest_delivery_days=offer.delivery_days if offer else delivery_days,
                latest_payment_terms=offer.payment_terms if offer else payment_terms,
                latest_message=safe_msg,
                **_score_fields(offer if check.passed else None, rules, weights),
                now=now,
                transaction=txn,
            )
            if status != "ProcessingHuman":
                self._finish_human_receipt(updated, transaction=txn)

    async def _node_process_human_turn(self, state: ProcurementGraphState) -> dict[str, Any]:
        bundle = await asyncio.to_thread(self._repo.get_rfq_bundle, state["rfq_id"])
        thread = next(t for t in bundle.threads if t.id == state["thread_id"])
        accepted = next(
            (
                row
                for row in bundle.rounds
                if row.thread_id == thread.id
                and row.round_number == thread.current_round
                and row.actor == "HUMAN_VENDOR"
            ),
            None,
        )
        if accepted is None:
            await asyncio.to_thread(
                self._isolate_thread_error,
                rfq_id=thread.rfq_id,
                thread=thread,
                version=thread.version,
                exc=UpstreamLLMError("Claimed human turn has no durable submission"),
                lease=self._lease.get(),
            )
            return {}
        return await self._open_buyer_human_round(
            rfq=bundle.rfq,
            thread=thread,
            round_num=thread.current_round + 1,
            last_check=_recorded_offer(accepted),
        )

    async def _node_score_and_rank(self, state: ProcurementGraphState) -> dict[str, Any]:
        rfq_id = state["rfq_id"]
        now = self._clock()
        lease = self._lease.get()

        def _commit_rank() -> None:
            with self._repo.execution_write(lease, now=now) as txn:
                bundle = self._repo.get_rfq_bundle(rfq_id, transaction=txn)
                if any(thread.status in _UNFINISHED_THREAD_STATES for thread in bundle.threads):
                    return
                ranked = rank_vendor_offers(bundle)
                payload: dict[str, Any]
                if ranked:
                    payload = {
                        "ranked_offers": [
                            {
                                "rank": item.score.rank,
                                "thread_id": item.thread.id,
                                "vendor_name": item.score.vendor_name,
                                "composite_score": item.score.breakdown.composite_score,
                                "unit_price": item.score.offer.unit_price,
                            }
                            for item in ranked
                        ]
                    }
                    status, event = "PendingApproval", "RANKING_READY"
                else:
                    all_errors = bool(bundle.threads) and all(
                        t.status == "Error" for t in bundle.threads
                    )
                    status, event = (
                        ("Failed", "RFQ_FAILED") if all_errors else ("NoDeal", "RFQ_NO_DEAL")
                    )
                    payload = {"status": status}
                self._repo.append_event(rfq_id, event, payload, now=now, transaction=txn)
                self._repo.transition_rfq_status(
                    rfq_id,
                    expected_version=bundle.rfq.version,
                    new_status=status,
                    now=now,
                    transaction=txn,
                )

        await asyncio.to_thread(_commit_rank)
        return {}
