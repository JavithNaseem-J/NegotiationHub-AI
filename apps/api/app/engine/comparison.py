"""Buyer comparison from durable vendor rounds and the approved utility scorer."""

from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from app.db.models import NegotiationRoundRecord, RfqRecord, VendorThreadRecord
from app.db.repository import RfqBundle
from app.domain.guardrails import (
    BuyerRules,
    GuardrailStatus,
    PaymentTerm,
    StructuredOffer,
    validate_turn_proposal,
)
from app.domain.scoring import (
    ScoredOffer,
    ScoringWeights,
    VendorOfferCandidate,
    rank_compliant_offers,
)

_COMMERCIAL_RULES = frozenset(
    {"EXCEEDS_MAX_BUDGET", "EXCEEDS_MAX_DELIVERY", "DISALLOWED_PAYMENT_TERMS"}
)


def rules_from_rfq(rfq: RfqRecord) -> BuyerRules:
    return BuyerRules(
        target_unit_price=rfq.target_unit_price,
        max_unit_price=rfq.max_unit_price,
        max_delivery_days=rfq.max_delivery_days,
        allowed_payment_terms=tuple(cast(list[PaymentTerm], rfq.allowed_payment_terms)),
    )


def weights_from_rfq(rfq: RfqRecord) -> ScoringWeights:
    return ScoringWeights(
        price=rfq.weight_price, delivery=rfq.weight_delivery, payment=rfq.weight_payment
    )


def vendor_rounds(bundle: RfqBundle) -> dict[tuple[str, int], NegotiationRoundRecord]:
    actor_by_thread = {
        thread.id: "HUMAN_VENDOR" if thread.mode == "LIVE_HUMAN" else "VENDOR_AI"
        for thread in bundle.threads
    }
    return {
        (row.thread_id, row.round_number): row
        for row in bundle.rounds
        if row.actor == actor_by_thread.get(row.thread_id)
    }


def commercial_terms(
    row: NegotiationRoundRecord, rules: BuyerRules, *, require_passed: bool = False
) -> StructuredOffer | None:
    """Recover usable terms without allowing a failed policy check to grant eligibility."""
    if (
        row.guardrail_status not in {"PASSED", "BLOCKED"}
        or not _COMMERCIAL_RULES.issuperset(row.guardrail_violations)
        or row.action not in {"OFFER", "COUNTER_OFFER", "ACCEPT"}
    ):
        return None
    result = validate_turn_proposal(
        {
            "action": "COUNTER_OFFER",
            "unit_price": row.unit_price,
            "delivery_days": row.delivery_days,
            "payment_terms": row.payment_terms,
            "message": row.message,
        },
        rules,
    )
    if (
        result.offer is None
        or not _COMMERCIAL_RULES.issuperset(result.violations)
        or (require_passed and not result.passed)
    ):
        return None
    # Preserve stored terms for historical rows. The guardrail parser rounds proposals.
    return result.offer.model_copy(update={"unit_price": row.unit_price})


@dataclass(frozen=True)
class RankedVendor:
    thread: VendorThreadRecord
    final_round: NegotiationRoundRecord
    score: ScoredOffer


def rank_vendor_offers(bundle: RfqBundle) -> list[RankedVendor]:
    """Use the same eligible candidates for ranking, approval, and buyer hydration."""
    rules = rules_from_rfq(bundle.rfq)
    rows = vendor_rounds(bundle)
    candidates: list[VendorOfferCandidate] = []
    sources: dict[str, tuple[VendorThreadRecord, NegotiationRoundRecord]] = {}
    for thread in bundle.threads:
        if thread.status not in {"Converged", "MaxRoundsReached"}:
            continue
        row = rows.get((thread.id, thread.current_round))
        if row is None and thread.mode == "LIVE_HUMAN" and thread.status == "Converged":
            # Older human-seat runs advanced the lane to the buyer's acceptance round.
            row = rows.get((thread.id, thread.current_round - 1))
        if (
            row is None
            or row.guardrail_status != GuardrailStatus.PASSED
            or row.guardrail_violations
        ):
            continue
        terms = commercial_terms(row, rules, require_passed=True)
        if terms is None or (terms.unit_price, terms.delivery_days, terms.payment_terms) != (
            thread.latest_unit_price,
            thread.latest_delivery_days,
            thread.latest_payment_terms,
        ):
            continue
        candidates.append(
            VendorOfferCandidate(
                vendor_key=thread.vendor_key, vendor_name=thread.vendor_name, offer=terms
            )
        )
        sources[thread.vendor_key] = thread, row
    return [
        RankedVendor(*sources[item.vendor_key], item)
        for item in rank_compliant_offers(candidates, rules, weights_from_rfq(bundle.rfq))
    ]


@dataclass(frozen=True)
class RejectedVendor:
    thread: VendorThreadRecord
    round: NegotiationRoundRecord
    offer: StructuredOffer
    codes: frozenset[str]
    price_excess: Decimal
    delivery_excess: int

    def sort_key(self, rules: BuyerRules) -> tuple[int, Decimal, str, int, str]:
        excess = (
            self.price_excess / Decimal(str(rules.max_unit_price))
            + Decimal(self.delivery_excess) / rules.max_delivery_days
            + int("DISALLOWED_PAYMENT_TERMS" in self.codes)
        )
        return (
            len(self.codes),
            excess,
            self.thread.vendor_key,
            self.round.round_number,
            self.round.id,
        )


def closest_rejected_offers(bundle: RfqBundle) -> list[RejectedVendor]:
    if bundle.rfq.status != "NoDeal":
        return []
    rules = rules_from_rfq(bundle.rfq)
    eligible_threads = {
        thread.id: thread
        for thread in bundle.threads
        if thread.status not in {"Error", "TimedOut", "WalkedAway"}
    }
    rejected: list[RejectedVendor] = []
    for row in vendor_rounds(bundle).values():
        thread = eligible_threads.get(row.thread_id)
        codes = frozenset(row.guardrail_violations)
        if thread is None or row.guardrail_status != GuardrailStatus.BLOCKED or not codes:
            continue
        offer = commercial_terms(row, rules)
        if offer is None:
            continue
        price_excess = (
            max(Decimal(0), Decimal(str(offer.unit_price)) - Decimal(str(rules.max_unit_price)))
            if "EXCEEDS_MAX_BUDGET" in codes
            else Decimal(0)
        )
        delivery_excess = (
            max(0, offer.delivery_days - rules.max_delivery_days)
            if "EXCEEDS_MAX_DELIVERY" in codes
            else 0
        )
        rejected.append(RejectedVendor(thread, row, offer, codes, price_excess, delivery_excess))
    best_by_thread: dict[str, RejectedVendor] = {}
    for item in sorted(rejected, key=lambda item: item.sort_key(rules)):
        best_by_thread.setdefault(item.thread.id, item)
    return list(best_by_thread.values())
