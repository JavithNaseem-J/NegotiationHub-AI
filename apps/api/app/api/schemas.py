"""Pydantic camelCase request/response schemas strictly aligned to API-contract.md."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, cast, get_args
from uuid import UUID

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.api.events import AuditEvent, serialize_audit_event
from app.api.wire import CamelModel, RfqStatus, RoundAction, RoundActor, ThreadStatus
from app.db.models import NegotiationRoundRecord
from app.db.repository import InvalidSeatTokenError, RfqBundle
from app.domain.demos import DemoScenario
from app.domain.guardrails import BuyerRules, GuardrailStatus, PaymentTerm, sanitize_untrusted_text
from app.domain.scoring import (
    ScoringPreset,
    ScoringWeights,
    score_offer,
)
from app.engine.comparison import (
    RankedVendor,
    RejectedVendor,
    closest_rejected_offers,
    commercial_terms,
    rank_vendor_offers,
    rules_from_rfq,
    vendor_rounds,
    weights_from_rfq,
)
from app.engine.state import BuyerDecisionAction


class HealthResponse(CamelModel):
    """Liveness and dependency readiness summary."""

    status: Literal["ok", "degraded"]
    database: Literal["ok", "degraded"]
    llm_mode: Literal["mock", "cerebras"] | None
    version: str = "0.1.0"


class DemoVendorResponse(CamelModel):
    """Vendor persona preview exposed in demo launcher."""

    vendor_key: str
    vendor_name: str
    style: str
    opening_unit_price: float
    typical_delivery_days: int
    preferred_payment_terms: PaymentTerm


class DemoScenarioResponse(CamelModel):
    """Preloaded demo scenario descriptor."""

    key: str
    title: str
    item_name: str
    quantity: int
    target_unit_price: float
    max_unit_price: float
    max_delivery_days: int
    preferred_payment_term: PaymentTerm
    allowed_payment_terms: list[PaymentTerm]
    default_preset: ScoringPreset
    vendors: list[DemoVendorResponse]


class DemoLaunchRequest(CamelModel):
    """1-click preloaded demo launch payload."""

    scenario_key: str
    include_live_human: bool = False


class VendorInput(CamelModel):
    """Vendor participant submitted in custom RFQ creation."""

    vendor_key: str = Field(min_length=1, max_length=64)
    vendor_name: str | None = Field(default=None, max_length=120)
    mode: Literal["AI", "LIVE_HUMAN"] = "AI"

    def resolved_name(self) -> str:
        """Return explicit vendor name or humanized vendor_key fallback."""
        if self.vendor_name and self.vendor_name.strip():
            return sanitize_untrusted_text(self.vendor_name)[:120]
        return self.vendor_key.replace("_", " ").replace("-", " ").title()


class CustomWeightsInput(CamelModel):
    """Explicit 100%-normalized criteria weights for CUSTOM scoring preset."""

    price: int = Field(ge=0, le=100)
    delivery: int = Field(ge=0, le=100)
    payment: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _validate_sum(self) -> CustomWeightsInput:
        if self.price + self.delivery + self.payment != 100:
            raise ValueError("Custom scoring weights must sum to exactly 100")
        return self


class CreateRfqRequest(CamelModel):
    """5-field custom RFQ form + preset/custom weights + 2..4 vendor roster."""

    item_name: str = Field(min_length=2, max_length=200)
    quantity: int = Field(ge=1, le=1_000_000)
    target_unit_price: float = Field(gt=0, allow_inf_nan=False)
    max_unit_price: float = Field(gt=0, allow_inf_nan=False)
    max_delivery_days: int = Field(ge=1, le=365)
    preferred_payment_term: PaymentTerm
    allowed_payment_terms: list[PaymentTerm] = Field(min_length=1)
    scoring_preset: ScoringPreset = ScoringPreset.BALANCED
    custom_weights: CustomWeightsInput | None = None
    vendors: list[VendorInput] = Field(min_length=2, max_length=4)

    @field_validator("item_name")
    @classmethod
    def _sanitize_item_name(cls, value: str) -> str:
        cleaned = sanitize_untrusted_text(value)[:200]
        if len(cleaned) < 2:
            raise ValueError("itemName must contain at least 2 printable characters")
        return cleaned

    @model_validator(mode="after")
    def _validate_rfq_bounds(self) -> CreateRfqRequest:
        if self.max_unit_price < self.target_unit_price:
            raise ValueError("maxUnitPrice must be greater than or equal to targetUnitPrice")
        if self.preferred_payment_term not in self.allowed_payment_terms:
            raise ValueError("preferredPaymentTerm must be included in allowedPaymentTerms")
        keys = [v.vendor_key for v in self.vendors]
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate vendorKey values are not allowed")
        if sum(1 for v in self.vendors if v.mode == "LIVE_HUMAN") > 1:
            raise ValueError("At most one LIVE_HUMAN vendor seat is allowed per RFQ")
        if self.scoring_preset == ScoringPreset.CUSTOM and self.custom_weights is None:
            raise ValueError("customWeights must be supplied when scoringPreset is CUSTOM")
        return self


class DecisionRequest(CamelModel):
    """Human buyer final Approve Recommended, Switch & Approve, or Reject All decision."""

    model_config = ConfigDict(extra="forbid")

    decision: BuyerDecisionAction
    selected_thread_id: str | None = None
    reason: str | None = Field(default=None, max_length=500)
    expected_version: int = Field(ge=1, strict=True)

    @model_validator(mode="after")
    def _validate_selection(self) -> DecisionRequest:
        if self.decision == "SWITCH_AND_APPROVE" and not self.selected_thread_id:
            raise ValueError("selectedThreadId is required when decision is SWITCH_AND_APPROVE")
        if self.decision != "SWITCH_AND_APPROVE" and self.selected_thread_id is not None:
            raise ValueError("selectedThreadId is only allowed when decision is SWITCH_AND_APPROVE")
        return self


class CancelRfqRequest(CamelModel):
    """Explicit buyer cancellation request for a Draft or Negotiating RFQ."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1, strict=True)
    reason: str | None = Field(default=None, max_length=500)


class RerunRequest(CamelModel):
    """Revised bounds for cloning a No Deal or Failed RFQ into Attempt N+1."""

    model_config = ConfigDict(extra="forbid")

    target_unit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_unit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_delivery_days: int | None = Field(default=None, ge=1, le=365)
    scoring_preset: ScoringPreset | None = None
    custom_weights: CustomWeightsInput | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> RerunRequest:
        if (
            self.target_unit_price is not None
            and self.max_unit_price is not None
            and self.max_unit_price < self.target_unit_price
        ):
            raise ValueError("maxUnitPrice must be >= targetUnitPrice")
        if self.custom_weights is not None and self.scoring_preset != ScoringPreset.CUSTOM:
            raise ValueError("customWeights requires scoringPreset CUSTOM")
        return self


class HumanReplyRequest(CamelModel):
    """Live Human Vendor OFFER or WALK_AWAY submitted from screen 4."""

    action: Literal["OFFER", "WALK_AWAY"]
    unit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    delivery_days: int | None = Field(default=None, ge=1, le=365)
    payment_terms: PaymentTerm | None = None
    message: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _validate_offer_fields(self) -> HumanReplyRequest:
        self.message = sanitize_untrusted_text(self.message)[:500]
        if self.action == "OFFER" and (
            self.unit_price is None or self.delivery_days is None or self.payment_terms is None
        ):
            raise ValueError("unitPrice, deliveryDays, and paymentTerms are required for OFFER")
        return self


class ScopedHumanReplyRequest(HumanReplyRequest):
    """Bind a reply to the specific turn the vendor saw."""

    model_config = ConfigDict(extra="forbid")
    turn_ref: UUID


class SeatInvitationRequest(CamelModel):
    """An exact repeat registers the same digest without extending its lifetime."""

    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0, lt=2_147_483_647, strict=True)
    token_digest: str | None = Field(pattern=r"^[0-9a-f]{64}$")


class SeatInvitationResponse(CamelModel):
    seat_id: str
    version: int
    expires_at: datetime | None


class VendorThreadResponse(CamelModel):
    """Sanitized vendor thread status and latest terms."""

    id: str
    vendor_key: str
    vendor_name: str
    mode: Literal["AI", "LIVE_HUMAN"]
    status: ThreadStatus
    current_round: int
    latest_unit_price: float | None
    latest_delivery_days: int | None
    latest_payment_terms: PaymentTerm | None
    latest_message: str | None
    price_score: float | None
    delivery_score: float | None
    payment_score: float | None
    composite_score: float | None
    turn_deadline_at: datetime | None
    version: int


class NegotiationRoundResponse(CamelModel):
    """Single chronological round entry for live feed and audit replay."""

    id: str
    thread_id: str
    round_number: int
    actor: RoundActor
    action: RoundAction
    unit_price: float | None
    delivery_days: int | None
    payment_terms: PaymentTerm | None
    message: str
    guardrail_status: GuardrailStatus
    guardrail_violations: list[str]
    retry_used: bool
    latency_ms: int | None
    created_at: datetime


class RecordedOfferTerms(CamelModel):
    round_id: str
    round_number: int
    unit_price: float
    delivery_days: int
    payment_terms: PaymentTerm


class ScoredRoundOffer(RecordedOfferTerms):
    utility_score: float
    guardrail_status: GuardrailStatus


class OfferComparison(CamelModel):
    round_one: ScoredRoundOffer | None
    final_offer: ScoredRoundOffer
    unit_price_savings: float | None
    utility_improvement_points: float | None


class PriceViolation(CamelModel):
    code: Literal["EXCEEDS_MAX_BUDGET"]
    actual: float
    maximum: float
    excess: float


class DeliveryViolation(CamelModel):
    code: Literal["EXCEEDS_MAX_DELIVERY"]
    actual: int
    maximum: int
    excess: int


class PaymentViolation(CamelModel):
    code: Literal["DISALLOWED_PAYMENT_TERMS"]
    actual: PaymentTerm
    allowed: list[PaymentTerm]


class RejectedOfferResponse(RecordedOfferTerms):
    thread_id: str
    vendor_key: str
    vendor_name: str
    violations: list[
        Annotated[
            PriceViolation | DeliveryViolation | PaymentViolation, Field(discriminator="code")
        ]
    ]


class RankedOfferResponse(CamelModel):
    """Deterministically scored and ranked compliant vendor offer."""

    rank: int
    thread_id: str
    vendor_key: str
    vendor_name: str
    unit_price: float
    delivery_days: int
    payment_terms: PaymentTerm
    price_score: float
    delivery_score: float
    payment_score: float
    composite_score: float
    comparison: OfferComparison


class LaunchReceipt(CamelModel):
    """Secret-free creation receipt. Hydrate the owned RFQ separately."""

    id: str
    status: Literal["Draft"]
    parent_rfq_id: str | None
    item_name: str
    max_unit_price: float
    live_seat_thread_id: str | None
    live_seat_invite_version: int | None


def serialize_launch_receipt(bundle: RfqBundle) -> LaunchReceipt:
    rfq = bundle.rfq
    seat = next((thread for thread in bundle.threads if thread.mode == "LIVE_HUMAN"), None)
    return LaunchReceipt(
        id=rfq.id,
        status="Draft",
        parent_rfq_id=rfq.parent_rfq_id,
        item_name=rfq.item_name,
        max_unit_price=rfq.max_unit_price,
        live_seat_thread_id=seat.id if seat else None,
        live_seat_invite_version=seat.invite_version if seat else None,
    )


class TokenUsageSummary(CamelModel):
    """Cumulative LLM prompt/completion token totals summed across recorded rounds."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class RfqDetailResponse(CamelModel):
    """Authoritative buyer snapshot at one committed event cursor."""

    id: str
    inference_mode: Literal["mock", "cerebras", "mixed"] | None = None
    token_usage: TokenUsageSummary | None = None
    parent_rfq_id: str | None
    scenario_key: str | None
    item_name: str
    quantity: int
    target_unit_price: float
    max_unit_price: float
    max_delivery_days: int
    preferred_payment_term: PaymentTerm
    allowed_payment_terms: list[PaymentTerm]
    scoring_preset: ScoringPreset
    weight_price: int
    weight_delivery: int
    weight_payment: int
    status: RfqStatus
    winning_thread_id: str | None
    decision_reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime
    finalized_at: datetime | None
    threads: list[VendorThreadResponse]
    rounds: list[NegotiationRoundResponse]
    ranked_offers: list[RankedOfferResponse]
    closest_rejected_offers: list[RejectedOfferResponse]
    last_event_cursor: int
    events: list[AuditEvent]
    live_seat_thread_id: str | None = None
    live_seat_invite_version: int | None = None


def serialize_demo_scenario(scenario: DemoScenario) -> DemoScenarioResponse:
    """Convert domain DemoScenario to camelCase API response."""
    return DemoScenarioResponse(
        key=scenario.key,
        title=scenario.title,
        item_name=scenario.item_name,
        quantity=scenario.quantity,
        target_unit_price=scenario.buyer_rules.target_unit_price,
        max_unit_price=scenario.buyer_rules.max_unit_price,
        max_delivery_days=scenario.buyer_rules.max_delivery_days,
        preferred_payment_term=scenario.preferred_payment_term,
        allowed_payment_terms=list(scenario.buyer_rules.allowed_payment_terms),
        default_preset=scenario.default_preset,
        vendors=[
            DemoVendorResponse(
                vendor_key=v.vendor_key,
                vendor_name=v.vendor_name,
                style=v.style,
                opening_unit_price=v.opening_unit_price,
                typical_delivery_days=v.typical_delivery_days,
                preferred_payment_terms=v.preferred_payment_terms,
            )
            for v in scenario.vendors
        ],
    )


def _serialize_ranked(
    ranked: RankedVendor,
    original: NegotiationRoundRecord | None,
    rules: BuyerRules,
    weights: ScoringWeights,
) -> RankedOfferResponse:
    item = ranked.score
    final = ScoredRoundOffer(
        round_id=ranked.final_round.id,
        round_number=ranked.final_round.round_number,
        unit_price=item.offer.unit_price,
        delivery_days=item.offer.delivery_days,
        payment_terms=item.offer.payment_terms,
        utility_score=item.breakdown.composite_score,
        guardrail_status=GuardrailStatus.PASSED,
    )
    opening = None
    if original is not None and (terms := commercial_terms(original, rules)) is not None:
        opening = ScoredRoundOffer(
            round_id=original.id,
            round_number=original.round_number,
            unit_price=terms.unit_price,
            delivery_days=terms.delivery_days,
            payment_terms=terms.payment_terms,
            utility_score=score_offer(terms, rules, weights).composite_score,
            guardrail_status=GuardrailStatus(original.guardrail_status),
        )
    return RankedOfferResponse(
        rank=item.rank,
        thread_id=ranked.thread.id,
        vendor_key=item.vendor_key,
        vendor_name=item.vendor_name,
        unit_price=final.unit_price,
        delivery_days=final.delivery_days,
        payment_terms=final.payment_terms,
        price_score=item.breakdown.price_score,
        delivery_score=item.breakdown.delivery_score,
        payment_score=item.breakdown.payment_score,
        composite_score=final.utility_score,
        comparison=OfferComparison(
            round_one=opening,
            final_offer=final,
            unit_price_savings=round(opening.unit_price - final.unit_price, 2) if opening else None,
            utility_improvement_points=round(final.utility_score - opening.utility_score, 2)
            if opening
            else None,
        ),
    )


def _serialize_rejected(item: RejectedVendor, rules: BuyerRules) -> RejectedOfferResponse:
    violations: list[PriceViolation | DeliveryViolation | PaymentViolation] = []
    if "EXCEEDS_MAX_BUDGET" in item.codes:
        violations.append(
            PriceViolation(
                code="EXCEEDS_MAX_BUDGET",
                actual=item.offer.unit_price,
                maximum=rules.max_unit_price,
                excess=float(item.price_excess),
            )
        )
    if "EXCEEDS_MAX_DELIVERY" in item.codes:
        violations.append(
            DeliveryViolation(
                code="EXCEEDS_MAX_DELIVERY",
                actual=item.offer.delivery_days,
                maximum=rules.max_delivery_days,
                excess=item.delivery_excess,
            )
        )
    if "DISALLOWED_PAYMENT_TERMS" in item.codes:
        violations.append(
            PaymentViolation(
                code="DISALLOWED_PAYMENT_TERMS",
                actual=item.offer.payment_terms,
                allowed=list(rules.allowed_payment_terms),
            )
        )
    return RejectedOfferResponse(
        thread_id=item.thread.id,
        vendor_key=item.thread.vendor_key,
        vendor_name=item.thread.vendor_name,
        round_id=item.round.id,
        round_number=item.round.round_number,
        unit_price=item.offer.unit_price,
        delivery_days=item.offer.delivery_days,
        payment_terms=item.offer.payment_terms,
        violations=violations,
    )


def _visible_thread_status(rfq_status: str, thread_status: str) -> ThreadStatus:
    if rfq_status == "Cancelled" and thread_status in {"Active", "WaitingHuman", "ProcessingHuman"}:
        return "Cancelled"
    return cast(ThreadStatus, thread_status)


def serialize_rfq_bundle(bundle: RfqBundle) -> RfqDetailResponse:
    """Serialize the buyer view without exposing any credential or digest."""
    rfq = bundle.rfq
    buyer_rules = rules_from_rfq(rfq)
    weights = weights_from_rfq(rfq)
    rounds = vendor_rounds(bundle)
    modes = {
        event.payload.get("inference_mode")
        for event in bundle.events
        if event.event_type == "ROUND_RECORDED"
        and event.payload.get("actor") in {"BUYER_AI", "VENDOR_AI"}
    }
    mode = next(iter(modes)) if len(modes) == 1 else "mixed"
    inference_mode = (
        cast(Literal["mock", "cerebras", "mixed"], mode)
        if modes and modes <= {"mock", "cerebras"}
        else None
    )
    prompt_total = 0
    completion_total = 0
    tokens_total = 0
    has_token_usage = False
    for event in bundle.events:
        if event.event_type != "ROUND_RECORDED":
            continue
        raw_usage = event.payload.get("token_usage")
        if isinstance(raw_usage, dict):
            has_token_usage = True
            prompt_total += int(raw_usage.get("prompt_tokens", 0) or 0)
            completion_total += int(raw_usage.get("completion_tokens", 0) or 0)
            tokens_total += int(raw_usage.get("total_tokens", 0) or 0)
    token_usage = (
        TokenUsageSummary(
            prompt_tokens=prompt_total,
            completion_tokens=completion_total,
            total_tokens=tokens_total,
        )
        if has_token_usage
        else None
    )

    live_seat = next((thread for thread in bundle.threads if thread.mode == "LIVE_HUMAN"), None)

    return RfqDetailResponse(
        id=rfq.id,
        inference_mode=inference_mode,
        token_usage=token_usage,
        parent_rfq_id=rfq.parent_rfq_id,
        scenario_key=rfq.scenario_key,
        item_name=rfq.item_name,
        quantity=rfq.quantity,
        target_unit_price=rfq.target_unit_price,
        max_unit_price=rfq.max_unit_price,
        max_delivery_days=rfq.max_delivery_days,
        preferred_payment_term=cast(PaymentTerm, rfq.preferred_payment_term),
        allowed_payment_terms=list(buyer_rules.allowed_payment_terms),
        scoring_preset=ScoringPreset(rfq.scoring_preset),
        weight_price=rfq.weight_price,
        weight_delivery=rfq.weight_delivery,
        weight_payment=rfq.weight_payment,
        status=cast(RfqStatus, rfq.status),
        winning_thread_id=rfq.winning_thread_id,
        decision_reason=rfq.decision_reason,
        version=rfq.version,
        created_at=rfq.created_at,
        updated_at=rfq.updated_at,
        finalized_at=rfq.finalized_at,
        threads=[
            VendorThreadResponse(
                id=t.id,
                vendor_key=t.vendor_key,
                vendor_name=t.vendor_name,
                mode=cast(Literal["AI", "LIVE_HUMAN"], t.mode),
                status=_visible_thread_status(rfq.status, t.status),
                current_round=t.current_round,
                latest_unit_price=t.latest_unit_price,
                latest_delivery_days=t.latest_delivery_days,
                latest_payment_terms=cast(PaymentTerm | None, t.latest_payment_terms),
                latest_message=t.latest_message,
                price_score=t.price_score,
                delivery_score=t.delivery_score,
                payment_score=t.payment_score,
                composite_score=t.composite_score,
                turn_deadline_at=t.turn_deadline_at if rfq.status != "Cancelled" else None,
                version=t.version,
            )
            for t in bundle.threads
        ],
        rounds=[
            NegotiationRoundResponse(
                id=r.id,
                thread_id=r.thread_id,
                round_number=r.round_number,
                actor=cast(RoundActor, r.actor),
                action=cast(RoundAction, r.action),
                unit_price=r.unit_price,
                delivery_days=r.delivery_days,
                payment_terms=cast(PaymentTerm, r.payment_terms)
                if r.payment_terms in get_args(PaymentTerm)
                else None,
                message=r.message,
                guardrail_status=GuardrailStatus(r.guardrail_status),
                guardrail_violations=list(r.guardrail_violations),
                retry_used=r.retry_used,
                latency_ms=r.latency_ms,
                created_at=r.created_at,
            )
            for r in bundle.rounds
        ],
        ranked_offers=[
            _serialize_ranked(item, rounds.get((item.thread.id, 1)), buyer_rules, weights)
            for item in rank_vendor_offers(bundle)
        ],
        closest_rejected_offers=[
            _serialize_rejected(item, buyer_rules) for item in closest_rejected_offers(bundle)
        ],
        last_event_cursor=rfq.last_event_cursor,
        events=[serialize_audit_event(event) for event in bundle.events],
        live_seat_thread_id=live_seat.id if live_seat else None,
        live_seat_invite_version=live_seat.invite_version if live_seat else None,
    )


class PublishedTerms(CamelModel):
    unit_price: float
    delivery_days: int
    payment_terms: PaymentTerm


class SeatTranscriptEntry(CamelModel):
    round: int
    actor: Literal["BUYER", "VENDOR", "SYSTEM"]
    action: Literal["COUNTER_OFFER", "ACCEPT", "OFFER", "WALK_AWAY", "TIMEOUT", "UNAVAILABLE"]
    offer: PublishedTerms | None = None
    message: str
    outcome: Literal["PUBLISHED", "SUBMITTED", "NOT_ACCEPTED", "CLOSED"]


class VendorSeatResponse(CamelModel):
    seat_id: str
    vendor_name: str
    item_name: str
    quantity: int
    status: ThreadStatus
    round: int
    turn_ref: str | None
    turn_deadline_at: datetime | None
    buyer_offer: PublishedTerms | None
    transcript: list[SeatTranscriptEntry]


def _terms(row: NegotiationRoundRecord) -> PublishedTerms | None:
    if row.unit_price is None or row.delivery_days is None or row.payment_terms is None:
        return None
    return PublishedTerms(
        unit_price=row.unit_price,
        delivery_days=row.delivery_days,
        payment_terms=cast(PaymentTerm, row.payment_terms),
    )


def _publish(row: NegotiationRoundRecord) -> SeatTranscriptEntry:
    if row.actor == "BUYER_AI":
        if row.action == "WALK_AWAY" and row.guardrail_status == "WALK_AWAY":
            return SeatTranscriptEntry(
                round=row.round_number,
                actor="BUYER",
                action="WALK_AWAY",
                message="Buyer ended the negotiation.",
                outcome="CLOSED",
            )
        offer = _terms(row) if row.guardrail_status == "PASSED" else None
        if offer is not None and row.action == "COUNTER_OFFER":
            return SeatTranscriptEntry(
                round=row.round_number,
                actor="BUYER",
                action="COUNTER_OFFER",
                offer=offer,
                message="Buyer sent a counteroffer.",
                outcome="PUBLISHED",
            )
        if offer is not None and row.action == "ACCEPT":
            return SeatTranscriptEntry(
                round=row.round_number,
                actor="BUYER",
                action="ACCEPT",
                offer=offer,
                message="Buyer accepted the offer.",
                outcome="PUBLISHED",
            )
        return SeatTranscriptEntry(
            round=row.round_number,
            actor="BUYER",
            action="UNAVAILABLE",
            message="No buyer offer was published.",
            outcome="CLOSED",
        )
    if row.actor == "HUMAN_VENDOR":
        if row.action == "WALK_AWAY":
            return SeatTranscriptEntry(
                round=row.round_number,
                actor="VENDOR",
                action="WALK_AWAY",
                message="Vendor ended the negotiation.",
                outcome="CLOSED",
            )
        return SeatTranscriptEntry(
            round=row.round_number,
            actor="VENDOR",
            action="OFFER",
            offer=_terms(row),
            message="Vendor submitted an offer.",
            outcome="SUBMITTED" if row.guardrail_status == "PASSED" else "NOT_ACCEPTED",
        )
    return SeatTranscriptEntry(
        round=row.round_number,
        actor="SYSTEM",
        action="TIMEOUT",
        message="The vendor turn expired.",
        outcome="CLOSED",
    )


def serialize_vendor_seat(bundle: RfqBundle, seat_id: str) -> VendorSeatResponse:
    seat = next((row for row in bundle.threads if row.id == seat_id), None)
    if seat is None:
        raise InvalidSeatTokenError("Invalid or inactive human vendor seat")
    status = _visible_thread_status(bundle.rfq.status, seat.status)
    transcript = [
        _publish(row)
        for row in bundle.rounds
        if row.thread_id == seat.id
        and (row.actor in {"BUYER_AI", "HUMAN_VENDOR"} or row.action == "TIMEOUT")
    ]
    buyer_offer = next(
        (
            entry.offer
            for entry in reversed(transcript)
            if entry.round == seat.current_round and entry.action == "COUNTER_OFFER"
        ),
        None,
    )
    return VendorSeatResponse(
        seat_id=seat.id,
        vendor_name=seat.vendor_name,
        item_name=bundle.rfq.item_name,
        quantity=bundle.rfq.quantity,
        status=status,
        round=seat.current_round,
        turn_ref=seat.turn_ref if status == "WaitingHuman" else None,
        turn_deadline_at=seat.turn_deadline_at if status == "WaitingHuman" else None,
        buyer_offer=buyer_offer,
        transcript=transcript,
    )
