"""Deterministic $0 offline ModelAdapter for local development, tests, and benchmarks."""

from __future__ import annotations

import json
from typing import Any

from app.ai.adapter import TurnContext, UpstreamLLMError
from app.domain.guardrails import PaymentTerm


def _pick_buyer_terms(ctx: TurnContext) -> PaymentTerm:
    if ctx.preferred_payment_term in ctx.buyer_rules.allowed_payment_terms:
        return ctx.preferred_payment_term
    return ctx.buyer_rules.allowed_payment_terms[0]


class MockModelAdapter:
    """Deterministic negotiation adapter with optional per-thread fault injection."""

    inference_mode = "mock"

    def __init__(self, *, fault_modes: dict[str, str] | None = None) -> None:
        self._fault_modes = dict(fault_modes or {})

    async def propose_turn(self, ctx: TurnContext) -> str:
        """Generate a deterministic structured TurnProposal JSON string."""
        fault = self._fault_modes.get(ctx.thread_id)
        if fault is None and ctx.vendor_key:
            fault = self._fault_modes.get(ctx.vendor_key)
        if fault is None and ctx.persona is not None:
            fault = self._fault_modes.get(ctx.persona.vendor_key)

        if fault == "timeout_error":
            raise UpstreamLLMError(f"Simulated upstream timeout on thread {ctx.thread_id}")
        if fault == "malformed_once" and ctx.retry_hint is None:
            return "{not valid json"
        if fault == "walk_away":
            return json.dumps(
                {
                    "action": "WALK_AWAY",
                    "unit_price": None,
                    "delivery_days": None,
                    "payment_terms": None,
                    "message": "Cannot meet buyer budget bounds.",
                }
            )
        if fault == "over_ceiling" and ctx.retry_hint is None:
            return json.dumps(
                {
                    "action": "COUNTER_OFFER",
                    "unit_price": round(ctx.buyer_rules.max_unit_price * 1.25, 2),
                    "delivery_days": ctx.buyer_rules.max_delivery_days + 5,
                    "payment_terms": "UPFRONT",
                    "message": "Excessive quote outside buyer guardrails.",
                }
            )

        payload = self._propose_buyer(ctx) if ctx.role == "BUYER_AI" else self._propose_vendor(ctx)
        return json.dumps(payload)

    def _propose_buyer(self, ctx: TurnContext) -> dict[str, Any]:
        rules = ctx.buyer_rules
        buyer_terms = _pick_buyer_terms(ctx)
        last_price = ctx.last_offer_unit_price
        last_days = ctx.last_offer_delivery_days
        last_terms = ctx.last_offer_payment_terms

        compliant_terms = last_terms in rules.allowed_payment_terms if last_terms else False
        compliant_days = last_days is not None and 1 <= last_days <= rules.max_delivery_days

        if (
            last_price is not None
            and last_price <= rules.target_unit_price * 1.01
            and compliant_days
            and compliant_terms
        ):
            return {
                "action": "ACCEPT",
                "unit_price": round(last_price, 2),
                "delivery_days": last_days,
                "payment_terms": last_terms,
                "message": f"Accepting compliant offer at ${last_price:.2f}/unit.",
            }

        headroom = max(0.0, rules.max_unit_price - rules.target_unit_price)
        step_ratio = min(0.65, max(0.0, (ctx.round_number - 1) * 0.16))
        proposed_price = rules.target_unit_price + (headroom * step_ratio)
        if last_price is not None and last_price <= rules.max_unit_price:
            proposed_price = min(proposed_price, max(rules.target_unit_price, last_price - 1.0))

        proposed_price = round(min(proposed_price, rules.max_unit_price), 2)
        target_days = (
            min(last_days, rules.max_delivery_days)
            if last_days is not None and last_days >= 1
            else rules.max_delivery_days
        )
        return {
            "action": "COUNTER_OFFER",
            "unit_price": proposed_price,
            "delivery_days": target_days,
            "payment_terms": buyer_terms,
            "message": (
                f"Buyer round {ctx.round_number} counter: ${proposed_price:.2f}/unit, "
                f"{target_days} days, {buyer_terms}."
            ),
        }

    def _propose_vendor(self, ctx: TurnContext) -> dict[str, Any]:
        persona = ctx.persona
        rules = ctx.buyer_rules
        if persona is None:
            opening = round(rules.max_unit_price * 1.03, 2)
            floor = round(rules.target_unit_price * 1.02, 2)
            typical_days = rules.max_delivery_days
            preferred_terms = _pick_buyer_terms(ctx)
            style = "cooperative"
        else:
            opening = persona.opening_unit_price
            floor = persona.floor_unit_price
            typical_days = persona.typical_delivery_days
            preferred_terms = (
                persona.preferred_payment_terms
                if persona.preferred_payment_terms in rules.allowed_payment_terms
                else _pick_buyer_terms(ctx)
            )
            style = persona.style

        if floor > rules.max_unit_price and ctx.round_number >= 2:
            return {
                "action": "WALK_AWAY",
                "unit_price": None,
                "delivery_days": None,
                "payment_terms": None,
                "message": "Cost floor exceeds buyer budget ceiling.",
            }

        buyer_price = ctx.last_offer_unit_price
        if buyer_price is not None and buyer_price >= floor:
            delivery_days = min(typical_days, rules.max_delivery_days)
            matches_offer = (
                delivery_days == ctx.last_offer_delivery_days
                and preferred_terms == ctx.last_offer_payment_terms
            )
            return {
                "action": "ACCEPT" if matches_offer else "COUNTER_OFFER",
                "unit_price": round(buyer_price, 2),
                "delivery_days": delivery_days,
                "payment_terms": preferred_terms,
                "message": (
                    f"Vendor proposes ${buyer_price:.2f}/unit, "
                    f"{delivery_days} days, {preferred_terms}."
                ),
            }

        lowered = style.lower()
        if "fast" in lowered or "speed" in lowered or "next-day" in lowered:
            total_rate = 0.90
        elif "cooperative" in lowered or "flexible" in lowered or "discoun" in lowered:
            total_rate = 0.85
        elif "strict" in lowered or "firm" in lowered:
            total_rate = 0.72
        else:
            total_rate = 0.80
        progress = (
            min(1.0, ((ctx.round_number - 1) / 3.0) * total_rate) if ctx.round_number > 1 else 0.0
        )
        quote = opening - ((opening - floor) * progress)
        if ctx.round_number >= 2 and floor <= rules.max_unit_price:
            quote = min(quote, rules.max_unit_price)
        quote = round(max(floor, quote), 2)

        delivery_days = (
            min(typical_days, rules.max_delivery_days) if ctx.round_number >= 2 else typical_days
        )
        return {
            "action": "COUNTER_OFFER",
            "unit_price": quote,
            "delivery_days": delivery_days,
            "payment_terms": preferred_terms,
            "message": (
                f"Vendor round {ctx.round_number} proposal: ${quote:.2f}/unit, "
                f"{delivery_days} days, {preferred_terms}."
            ),
        }
