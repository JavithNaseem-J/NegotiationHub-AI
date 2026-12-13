"""Typed, explicit projections of persisted buyer audit events."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, RootModel, ValidationError

from app.api.wire import CamelModel, RfqStatus, RoundAction, RoundActor, ThreadStatus
from app.db.models import AuditEventRecord
from app.domain.guardrails import GuardrailStatus, PaymentTerm
from app.engine.state import BuyerDecisionAction


class EventEnvelope(CamelModel):
    event_id: int
    cursor: int
    rfq_id: str
    thread_id: str | None
    created_at: datetime


class RfqCreatedPayload(CamelModel):
    item_name: str
    quantity: int
    vendor_count: int
    parent_rfq_id: str | None


class RfqCreated(EventEnvelope):
    event_type: Literal["RFQ_CREATED"]
    payload: RfqCreatedPayload


class LifecyclePayload(CamelModel):
    previous_status: RfqStatus | None = None
    new_status: RfqStatus
    winning_thread_id: str | None = None
    decision_reason: str | None = None
    decision_action: BuyerDecisionAction | None = None


class RfqLifecycle(EventEnvelope):
    event_type: Literal[
        "RFQ_STATUS_DRAFT",
        "RFQ_STATUS_NEGOTIATING",
        "RFQ_STATUS_PENDINGAPPROVAL",
        "RFQ_STATUS_APPROVED",
        "RFQ_STATUS_REJECTED",
        "RFQ_STATUS_NODEAL",
        "RFQ_STATUS_FAILED",
        "RFQ_STATUS_CANCELLED",
    ]
    payload: LifecyclePayload


class RoundPayload(CamelModel):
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


class RoundRecorded(EventEnvelope):
    event_type: Literal["ROUND_RECORDED"]
    payload: RoundPayload


class ThreadStatePayload(CamelModel):
    previous_status: ThreadStatus
    new_status: ThreadStatus
    round_number: int


class ThreadStateChanged(EventEnvelope):
    event_type: Literal["THREAD_STATUS_CHANGED"]
    payload: ThreadStatePayload


class HumanTurnPayload(CamelModel):
    turn_deadline_at: datetime
    round_number: int | None = None


class HumanTurnOpened(EventEnvelope):
    event_type: Literal["HUMAN_TURN_OPENED"]
    payload: HumanTurnPayload


class HumanTimeoutPayload(CamelModel):
    expired_at: datetime
    round_number: int | None = None


class HumanTimedOut(EventEnvelope):
    event_type: Literal["HUMAN_TIMEOUT"]
    payload: HumanTimeoutPayload


class RankedSummary(CamelModel):
    rank: int
    thread_id: str
    vendor_name: str
    composite_score: float
    unit_price: float


class RankingPayload(CamelModel):
    ranked_offers: list[RankedSummary]


class RankingReady(EventEnvelope):
    event_type: Literal["RANKING_READY"]
    payload: RankingPayload


class OutcomePayload(CamelModel):
    status: Literal["NoDeal", "Failed"]


class RfqOutcome(EventEnvelope):
    event_type: Literal["RFQ_NO_DEAL", "RFQ_FAILED"]
    payload: OutcomePayload


class ThreadErrorPayload(CamelModel):
    vendor_key: str
    error: str


class ThreadError(EventEnvelope):
    event_type: Literal["THREAD_ERROR"]
    payload: ThreadErrorPayload


class ExecutionPayload(CamelModel):
    generation: int
    abandoned_leases: int


class ExecutionResumed(EventEnvelope):
    event_type: Literal["EXECUTION_RESUMED"]
    payload: ExecutionPayload


class InvitationPayload(CamelModel):
    version: int
    expires_at: datetime | None


class InvitationChanged(EventEnvelope):
    event_type: Literal["VENDOR_INVITATION_CHANGED"]
    payload: InvitationPayload


class LegacyPayload(CamelModel):
    original_type: str


class LegacyEvent(EventEnvelope):
    event_type: Literal["LEGACY_EVENT"]
    payload: LegacyPayload


class AuditEvent(
    RootModel[
        Annotated[
            RfqCreated
            | RfqLifecycle
            | RoundRecorded
            | ThreadStateChanged
            | HumanTurnOpened
            | HumanTimedOut
            | RankingReady
            | RfqOutcome
            | ThreadError
            | ExecutionResumed
            | InvitationChanged
            | LegacyEvent,
            Field(discriminator="event_type"),
        ]
    ]
):
    """The same durable envelope used in REST snapshots and SSE data."""


def serialize_audit_event(row: AuditEventRecord) -> AuditEvent:
    payload = row.payload
    if row.event_type == "THREAD_ERROR":
        error = payload.get("error")
        # Historical provider diagnostics may contain raw upstream response text.
        allowed = (
            "Model attempt budget exhausted for this actor turn",
            "Execution lease recovery budget exhausted",
            "Stored vendor round has no usable offer",
            "Claimed human turn has no durable submission",
        )
        payload = {
            "vendor_key": payload.get("vendor_key"),
            "error": error if error in allowed else "Model provider unavailable.",
        }
    base = {
        "event_id": row.id,
        "cursor": row.cursor,
        "rfq_id": row.rfq_id,
        "thread_id": row.thread_id,
        "created_at": row.created_at,
    }
    try:
        return AuditEvent.model_validate({**base, "event_type": row.event_type, "payload": payload})
    except ValidationError:
        # Preserve the record's identity and position without forwarding unknown fields.
        return AuditEvent(
            LegacyEvent(
                event_id=row.id,
                cursor=row.cursor,
                rfq_id=row.rfq_id,
                thread_id=row.thread_id,
                created_at=row.created_at,
                event_type="LEGACY_EVENT",
                payload=LegacyPayload(original_type=row.event_type),
            )
        )
