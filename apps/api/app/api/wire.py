"""Shared public field names, lifecycle states, and error envelopes."""

from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

RfqStatus = Literal[
    "Draft",
    "Negotiating",
    "PendingApproval",
    "Approved",
    "Rejected",
    "NoDeal",
    "Failed",
    "Cancelled",
]
ThreadStatus = Literal[
    "Active",
    "WaitingHuman",
    "ProcessingHuman",
    "Converged",
    "MaxRoundsReached",
    "WalkedAway",
    "TimedOut",
    "Cancelled",
    "InvalidOrBlocked",
    "Error",
]
RoundActor = Literal["BUYER_AI", "VENDOR_AI", "HUMAN_VENDOR", "SYSTEM"]
RoundAction = Literal["ACCEPT", "COUNTER_OFFER", "OFFER", "WALK_AWAY", "BLOCKED", "TIMEOUT"]


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
    )


class ValidationIssue(CamelModel):
    loc: list[str | int]
    msg: str
    type: str


class RetryDetails(CamelModel):
    retry_after_seconds: int


class ErrorDetail(CamelModel):
    code: str
    message: str
    details: list[ValidationIssue] | RetryDetails | None = None
    request_id: str


class ErrorEnvelope(CamelModel):
    error: ErrorDetail
