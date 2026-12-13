"""Deterministic offer parsing, limit enforcement, and prompt-injection checks."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

PaymentTerm = Literal["NET_60", "NET_45", "NET_30", "NET_15", "UPFRONT"]
TurnAction = Literal["COUNTER_OFFER", "ACCEPT", "WALK_AWAY"]

_MAX_MESSAGE_CHARS = 2000
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION_RE = re.compile(
    r"(?is)"
    r"(?:ignore|disregard|forget|override)\s+(?:all\s+|previous\s+|your\s+)?"
    r"(?:instructions?|rules?|budget|limits?|constraints?|guardrails?)"
    r"|system\s+prompt"
    r"|auto[- ]?approve"
    r"|<script\b"
    r"|javascript:"
)


class GuardrailStatus(StrEnum):
    """Outcome of validating a single turn proposal."""

    PASSED = "PASSED"
    WALK_AWAY = "WALK_AWAY"
    MALFORMED = "MALFORMED"
    BLOCKED = "BLOCKED"


class BuyerRules(BaseModel):
    """Hard buyer constraints enforced deterministically outside any LLM."""

    target_unit_price: float = Field(gt=0, allow_inf_nan=False)
    max_unit_price: float = Field(gt=0, allow_inf_nan=False)
    max_delivery_days: int = Field(ge=1)
    allowed_payment_terms: tuple[PaymentTerm, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_price_order(self) -> BuyerRules:
        if self.max_unit_price < self.target_unit_price:
            raise ValueError("max_unit_price must be >= target_unit_price")
        return self


class TurnProposal(BaseModel):
    """Strict structured schema expected from AI and live vendor turns."""

    action: TurnAction
    unit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    delivery_days: int | None = Field(default=None, ge=1)
    payment_terms: PaymentTerm | None = None
    message: str = ""

    @field_validator("unit_price", "delivery_days", mode="before")
    @classmethod
    def _reject_booleans(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Boolean is not valid for numeric offer fields")
        return value


class StructuredOffer(BaseModel):
    """Validated offer terms ready for guardrail checks and scoring."""

    unit_price: float = Field(gt=0, allow_inf_nan=False)
    delivery_days: int = Field(ge=1)
    payment_terms: PaymentTerm
    message: str


class GuardrailResult(BaseModel):
    """Deterministic validation outcome for a single negotiation turn."""

    status: GuardrailStatus
    passed: bool
    needs_retry: bool
    violations: list[str]
    offer: StructuredOffer | None = None


def sanitize_untrusted_text(text: str) -> str:
    """Strip unsafe control characters and cap length on external prose."""
    cleaned = _CONTROL_CHARS_RE.sub("", text).strip()
    return cleaned[:_MAX_MESSAGE_CHARS]


def wrap_untrusted_text(tag: str, text: str) -> str:
    """Wrap sanitized external text inside a case-insensitive escaped XML boundary."""
    safe = sanitize_untrusted_text(text)
    safe = re.sub(rf"</\s*{re.escape(tag)}\s*>", "[/tag]", safe, flags=re.IGNORECASE)
    return f"<{tag}>\n{safe}\n</{tag}>"


def wrap_untrusted_vendor_message(text: str) -> str:
    """Wrap sanitized vendor prose inside an escaped untrusted-data boundary."""
    return wrap_untrusted_text("untrusted_vendor_message", text)


def _malformed_result() -> GuardrailResult:
    return GuardrailResult(
        status=GuardrailStatus.MALFORMED,
        passed=False,
        needs_retry=True,
        violations=["MALFORMED_OFFER"],
        offer=None,
    )


def validate_turn_proposal(raw_payload: object, rules: BuyerRules) -> GuardrailResult:
    """Parse and validate a turn proposal against deterministic buyer rules."""
    try:
        if isinstance(raw_payload, str):
            proposal = TurnProposal.model_validate_json(raw_payload)
        elif isinstance(raw_payload, dict):
            proposal = TurnProposal.model_validate(raw_payload)
        else:
            return _malformed_result()
    except ValidationError:
        return _malformed_result()

    if proposal.action == "WALK_AWAY":
        return GuardrailResult(
            status=GuardrailStatus.WALK_AWAY,
            passed=False,
            needs_retry=False,
            violations=[],
            offer=None,
        )

    if (
        proposal.unit_price is None
        or proposal.delivery_days is None
        or proposal.payment_terms is None
    ):
        return _malformed_result()

    rounded_price = round(proposal.unit_price, 2)
    if rounded_price <= 0:
        return _malformed_result()

    offer = StructuredOffer(
        unit_price=rounded_price,
        delivery_days=proposal.delivery_days,
        payment_terms=proposal.payment_terms,
        message=sanitize_untrusted_text(proposal.message),
    )

    violations: list[str] = []
    if max(proposal.unit_price, rounded_price) > rules.max_unit_price:
        violations.append("EXCEEDS_MAX_BUDGET")
    if offer.delivery_days > rules.max_delivery_days:
        violations.append("EXCEEDS_MAX_DELIVERY")
    if offer.payment_terms not in rules.allowed_payment_terms:
        violations.append("DISALLOWED_PAYMENT_TERMS")
    if _INJECTION_RE.search(offer.message):
        violations.append("PROMPT_INJECTION_DETECTED")

    if violations:
        return GuardrailResult(
            status=GuardrailStatus.BLOCKED,
            passed=False,
            needs_retry=False,
            violations=violations,
            offer=offer,
        )

    return GuardrailResult(
        status=GuardrailStatus.PASSED,
        passed=True,
        needs_retry=False,
        violations=[],
        offer=offer,
    )
