"""Buyer-anchored multi-term utility scoring and single-winner ranking."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from app.domain.guardrails import BuyerRules, PaymentTerm, StructuredOffer

_PAYMENT_SCORES: dict[PaymentTerm, float] = {
    "NET_60": 100.0,
    "NET_45": 80.0,
    "NET_30": 60.0,
    "NET_15": 35.0,
    "UPFRONT": 10.0,
}


class ScoringPreset(StrEnum):
    """Named buyer weight presets."""

    BALANCED = "BALANCED"
    LOWEST_COST = "LOWEST_COST"
    FASTEST_DELIVERY = "FASTEST_DELIVERY"
    CUSTOM = "CUSTOM"


class ScoringWeights(BaseModel):
    """Normalized percentage weights summing to 100."""

    price: int = Field(ge=0, le=100)
    delivery: int = Field(ge=0, le=100)
    payment: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _validate_sum(self) -> ScoringWeights:
        if self.price + self.delivery + self.payment != 100:
            raise ValueError("Scoring weights must sum to 100")
        return self


_PRESET_WEIGHTS: dict[ScoringPreset, ScoringWeights] = {
    ScoringPreset.BALANCED: ScoringWeights(price=50, delivery=30, payment=20),
    ScoringPreset.LOWEST_COST: ScoringWeights(price=75, delivery=15, payment=10),
    ScoringPreset.FASTEST_DELIVERY: ScoringWeights(price=30, delivery=55, payment=15),
}


class ScoreBreakdown(BaseModel):
    """Sub-scores and weighted composite score on a 0..100 scale."""

    price_score: float
    delivery_score: float
    payment_score: float
    composite_score: float


class VendorOfferCandidate(BaseModel):
    """Compliant final vendor offer queued for scoring and ranking."""

    vendor_key: str
    vendor_name: str
    offer: StructuredOffer


class ScoredOffer(BaseModel):
    """Ranked compliant vendor offer with full score breakdown."""

    rank: int
    vendor_key: str
    vendor_name: str
    offer: StructuredOffer
    breakdown: ScoreBreakdown


def resolve_weights(
    preset: ScoringPreset,
    custom_weights: ScoringWeights | None = None,
) -> ScoringWeights:
    """Return concrete weights for a scoring preset or custom weight split."""
    if preset == ScoringPreset.CUSTOM:
        if custom_weights is None:
            raise ValueError("custom_weights is required when preset is CUSTOM")
        return custom_weights
    return _PRESET_WEIGHTS[preset]


def _clamp_round(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def score_offer(
    offer: StructuredOffer,
    rules: BuyerRules,
    weights: ScoringWeights,
) -> ScoreBreakdown:
    """Score a compliant offer against buyer limits without peer division-by-zero."""
    if offer.unit_price <= rules.target_unit_price:
        price_score = 100.0
    else:
        price_span = max(rules.max_unit_price - rules.target_unit_price, 0.01)
        price_score = _clamp_round(100.0 * (rules.max_unit_price - offer.unit_price) / price_span)

    if offer.delivery_days <= 1:
        delivery_score = 100.0
    else:
        delivery_span = max(rules.max_delivery_days - 1, 1)
        delivery_score = _clamp_round(
            100.0 * (rules.max_delivery_days - offer.delivery_days) / delivery_span
        )

    payment_score = _PAYMENT_SCORES[offer.payment_terms]
    composite_score = round(
        (
            weights.price * price_score
            + weights.delivery * delivery_score
            + weights.payment * payment_score
        )
        / 100.0,
        2,
    )
    return ScoreBreakdown(
        price_score=price_score,
        delivery_score=delivery_score,
        payment_score=payment_score,
        composite_score=composite_score,
    )


def rank_compliant_offers(
    candidates: list[VendorOfferCandidate],
    rules: BuyerRules,
    weights: ScoringWeights,
) -> list[ScoredOffer]:
    """Score and deterministically rank compliant offers with rank 1 as winner."""
    scored: list[tuple[VendorOfferCandidate, ScoreBreakdown]] = [
        (candidate, score_offer(candidate.offer, rules, weights)) for candidate in candidates
    ]
    scored.sort(
        key=lambda item: (
            -item[1].composite_score,
            item[0].offer.unit_price,
            item[0].offer.delivery_days,
            -item[1].payment_score,
            item[0].vendor_key,
        )
    )
    return [
        ScoredOffer(
            rank=index,
            vendor_key=candidate.vendor_key,
            vendor_name=candidate.vendor_name,
            offer=candidate.offer,
            breakdown=breakdown,
        )
        for index, (candidate, breakdown) in enumerate(scored, start=1)
    ]
