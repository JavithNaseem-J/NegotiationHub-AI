"""Persistence repository, optimistic locking, idempotency, and quota limiter."""

from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import (
    ColumnElement,
    CursorResult,
    Interval,
    case,
    delete,
    func,
    inspect,
    literal,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    AuditEventRecord,
    IdempotencyKeyRecord,
    NegotiationRoundRecord,
    RateLimitBucketRecord,
    RfqRecord,
    UtcDateTime,
    VendorThreadRecord,
    ensure_utc,
    utc_now,
)
from app.domain.guardrails import BuyerRules
from app.domain.scoring import ScoringPreset, ScoringWeights
from app.telemetry import get_current_request_id

FINALIZED_RFQ_STATUSES = frozenset({"Approved", "Rejected", "NoDeal", "Failed", "Cancelled"})
EXECUTION_LEASE_SECONDS = 60
MAX_INFERENCE_ATTEMPTS = 3
MAX_ABANDONED_LEASES = 3
_UNSET = object()


class RepositoryError(Exception):
    """Base error for persistence and concurrency violations."""


class NotFoundError(RepositoryError):
    """Raised when a requested RFQ or vendor thread does not exist."""


class ConflictError(RepositoryError):
    """Raised when optimistic locking or an in-flight idempotency claim collides."""


class InFlightIdempotencyError(ConflictError):
    """Raised when a duplicate Idempotency-Key request is still in progress."""


class StaleExecutionError(ConflictError):
    """Raised when ownership changes or the execution lease expires."""


class ImmutableRfqError(RepositoryError):
    """Raised when attempting to modify an Approved or Rejected RFQ (BR-04)."""


class IdempotencyMismatchError(RepositoryError):
    """Raised when an Idempotency-Key is reused for a different endpoint or payload."""


class InvalidSeatTokenError(RepositoryError):
    """Raised when a Live Human Vendor X-Vendor-Seat-Token is missing or invalid."""


class InvalidBuyerCapabilityError(RepositoryError):
    """Raised when a buyer capability is missing, invalid, expired or revoked."""

    def __init__(self) -> None:
        super().__init__("Invalid or inactive buyer capability")


class InvalidEventCursorError(RepositoryError):
    """Raised for an invalid or obsolete observation cursor."""


class RateLimitExceededError(RepositoryError):
    """Raised when public IP hourly or global daily demo caps are reached (FR-12)."""

    def __init__(self, message: str, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True, slots=True)
class ExecutionLease:
    rfq_id: str
    generation: int
    abandons: int


@dataclass(frozen=True, slots=True)
class ReplyIntent:
    key: str
    endpoint: str
    body: bytes


@dataclass(frozen=True, slots=True)
class RfqBundle:
    """Hydrated RFQ aggregate containing threads, round history, and audit events."""

    rfq: RfqRecord
    threads: list[VendorThreadRecord]
    rounds: list[NegotiationRoundRecord]
    events: list[AuditEventRecord]


def _sha256_hex(raw: str | bytes) -> str:
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    return hashlib.sha256(data).hexdigest()


def _rowcount(session: Session, stmt: Any) -> int:
    """Execute a DML statement and return affected row count with strict typing."""
    result = cast("CursorResult[Any]", session.execute(stmt))
    return int(result.rowcount or 0)


def _lease_clock(session: Session, now: datetime) -> datetime | ColumnElement[datetime]:
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        return func.clock_timestamp(type_=UtcDateTime())
    return ensure_utc(now)


class AuditRepository:
    """Transactional data-access layer enforcing optimistic locks, BR-03/BR-04, and audit logs."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def _add_event(
        self,
        session: Session,
        rfq_id: str,
        event_type: str,
        payload: dict[str, Any],
        *,
        thread_id: str | None = None,
        request_id: str | None = None,
        now: datetime,
    ) -> AuditEventRecord:
        """Allocate in the same transaction and hold the RFQ row until commit."""
        cursor = session.scalar(
            update(RfqRecord)
            .where(RfqRecord.id == rfq_id)
            .values(
                last_event_cursor=RfqRecord.last_event_cursor + 1,
                updated_at=RfqRecord.updated_at,
            )
            .returning(RfqRecord.last_event_cursor)
        )
        if cursor is None:
            raise NotFoundError("RFQ is unavailable")
        resolved_req_id = request_id if request_id is not None else get_current_request_id()
        event = AuditEventRecord(
            rfq_id=rfq_id,
            cursor=cursor,
            thread_id=thread_id,
            event_type=event_type,
            payload=payload,
            request_id=resolved_req_id,
            created_at=now,
        )
        session.add(event)
        return event

    def _thread_status_event(
        self,
        session: Session,
        thread: VendorThreadRecord,
        previous: str,
        current: str,
        round_number: int,
        *,
        now: datetime,
    ) -> None:
        if previous != current:
            self._add_event(
                session,
                thread.rfq_id,
                "THREAD_STATUS_CHANGED",
                {"previous_status": previous, "new_status": current, "round_number": round_number},
                thread_id=thread.id,
                now=now,
            )

    @staticmethod
    def _lock_rfq(session: Session, rfq_id: str) -> None:
        # Writes to a thread and its audit must use the same RFQ-first lock order
        # as execution transactions and invitation changes.
        if (
            _rowcount(
                session,
                update(RfqRecord)
                .where(RfqRecord.id == rfq_id)
                .values(updated_at=RfqRecord.updated_at),
            )
            != 1
        ):
            raise NotFoundError("RFQ is unavailable")

    @contextmanager
    def buyer_write(
        self, rfq_id: str, *, owner_digest: str | None, now: datetime, transaction: Session | None
    ) -> Iterator[Session]:
        """Serialize a buyer mutation with RFQ writes and owner revocation."""
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            if owner_digest is None:
                self._lock_rfq(session, rfq_id)
            elif (
                _rowcount(
                    session,
                    update(RfqRecord)
                    .where(self._active_owner(rfq_id, owner_digest, now))
                    .values(updated_at=RfqRecord.updated_at),
                )
                != 1
            ):
                raise InvalidBuyerCapabilityError()
            yield session
            if transaction is None:
                session.commit()

    def claim_execution(self, rfq_id: str, *, now: datetime) -> ExecutionLease | None:
        """Claim a Draft or Negotiating RFQ, serializing takeover with fenced writes."""
        now = ensure_utc(now)
        with self._session_factory.begin() as session:
            lease_now = _lease_clock(session, now)
            duration = timedelta(seconds=EXECUTION_LEASE_SECONDS)
            deadline = (
                lease_now + duration
                if isinstance(lease_now, datetime)
                else lease_now + literal(duration, type_=Interval())
            )
            rfq = session.scalar(
                update(RfqRecord)
                .where(
                    RfqRecord.id == rfq_id,
                    RfqRecord.status.in_(("Draft", "Negotiating")),
                    or_(
                        RfqRecord.execution_lease_until.is_(None),
                        RfqRecord.execution_lease_until <= lease_now,
                    ),
                )
                .values(
                    execution_generation=RfqRecord.execution_generation + 1,
                    execution_lease_until=deadline,
                    execution_abandons=RfqRecord.execution_abandons
                    + case((RfqRecord.execution_lease_until.is_not(None), 1), else_=0),
                    updated_at=RfqRecord.updated_at,
                )
                .returning(RfqRecord)
            )
            if rfq is None:
                current = session.get(RfqRecord, rfq_id)
                if current is None:
                    raise NotFoundError("RFQ is unavailable")
                if current.status in {"Draft", "Negotiating"}:
                    raise InFlightIdempotencyError("Negotiation execution is already in progress")
                return None
            if rfq.status == "Draft":
                self.transition_rfq_status(
                    rfq_id,
                    expected_version=rfq.version,
                    new_status="Negotiating",
                    now=now,
                    transaction=session,
                )
            else:
                self._add_event(
                    session,
                    rfq_id,
                    "EXECUTION_RESUMED",
                    {
                        "generation": rfq.execution_generation,
                        "abandoned_leases": rfq.execution_abandons,
                    },
                    now=now,
                )
            return ExecutionLease(rfq_id, rfq.execution_generation, rfq.execution_abandons)

    @contextmanager
    def execution_write(
        self, lease: ExecutionLease, *, now: datetime, progress: bool = True
    ) -> Iterator[Session]:
        """Fence a short transaction on the RFQ row before publishing any execution result."""
        with self._session_factory.begin() as session:
            fence = (
                update(RfqRecord)
                .where(
                    RfqRecord.id == lease.rfq_id,
                    RfqRecord.execution_generation == lease.generation,
                    RfqRecord.execution_lease_until > _lease_clock(session, now),
                    RfqRecord.status == "Negotiating",
                )
                .values(
                    updated_at=RfqRecord.updated_at,
                    execution_abandons=0 if progress else RfqRecord.execution_abandons,
                )
            )
            if _rowcount(session, fence) != 1:
                raise StaleExecutionError("Negotiation execution lease is no longer active")
            yield session

    def release_execution(self, lease: ExecutionLease) -> None:
        with self._session_factory.begin() as session:
            session.execute(
                update(RfqRecord)
                .where(
                    RfqRecord.id == lease.rfq_id,
                    RfqRecord.execution_generation == lease.generation,
                )
                .values(execution_lease_until=None, updated_at=RfqRecord.updated_at)
            )

    def reserve_inference(
        self, lease: ExecutionLease, thread_id: str, key: str, *, now: datetime
    ) -> bool:
        """Charge a logical model attempt before contacting the model adapter."""
        with self.execution_write(lease, now=now, progress=False) as session:
            thread = session.get(VendorThreadRecord, thread_id)
            if thread is None or thread.rfq_id != lease.rfq_id:
                raise NotFoundError("Vendor thread is unavailable")
            attempts = thread.inference_attempts if thread.inference_key == key else 0
            if attempts >= MAX_INFERENCE_ATTEMPTS:
                return False
            session.execute(
                update(VendorThreadRecord)
                .where(VendorThreadRecord.id == thread_id)
                .values(
                    inference_key=key,
                    inference_attempts=attempts + 1,
                    updated_at=VendorThreadRecord.updated_at,
                )
            )
            return True

    def create_rfq(
        self,
        *,
        item_name: str,
        quantity: int,
        buyer_rules: BuyerRules,
        preferred_payment_term: str,
        scoring_preset: ScoringPreset,
        weights: ScoringWeights,
        vendors: list[tuple[str, str, str]],
        parent_rfq_id: str | None = None,
        scenario_key: str | None = None,
        now: datetime | None = None,
        owner_digest: str | None = None,
        transaction: Session | None = None,
    ) -> tuple[str, dict[str, str]]:
        """Persist an RFQ. Internal fixtures without an owner can get a temporary seat token."""
        live_count = sum(1 for _, _, mode in vendors if mode == "LIVE_HUMAN")
        if live_count > 1:
            raise ValueError("At most one LIVE_HUMAN vendor thread is allowed per RFQ")
        vendor_keys = [vk for vk, _, _ in vendors]
        if len(set(vendor_keys)) != len(vendor_keys):
            raise ValueError("Duplicate vendorKey values are not allowed in one RFQ")

        current_now = ensure_utc(now) if now is not None else utc_now()
        rfq_id = str(uuid4())
        seat_tokens: dict[str, str] = {}

        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            rfq = RfqRecord(
                id=rfq_id,
                parent_rfq_id=parent_rfq_id,
                scenario_key=scenario_key,
                item_name=item_name,
                quantity=quantity,
                target_unit_price=buyer_rules.target_unit_price,
                max_unit_price=buyer_rules.max_unit_price,
                max_delivery_days=buyer_rules.max_delivery_days,
                preferred_payment_term=preferred_payment_term,
                allowed_payment_terms=list(buyer_rules.allowed_payment_terms),
                scoring_preset=scoring_preset.value,
                weight_price=weights.price,
                weight_delivery=weights.delivery,
                weight_payment=weights.payment,
                status="Draft",
                owner_digest=owner_digest,
                version=1,
                created_at=current_now,
                updated_at=current_now,
                expires_at=current_now + timedelta(days=30),
            )
            session.add(rfq)
            session.flush()

            for vendor_key, vendor_name, mode in vendors:
                thread_id = str(uuid4())
                token_hash: str | None = None
                if mode == "LIVE_HUMAN" and owner_digest is None:
                    raw_token = secrets.token_urlsafe(24)
                    token_hash = _sha256_hex(raw_token)
                    seat_tokens[thread_id] = raw_token

                session.add(
                    VendorThreadRecord(
                        id=thread_id,
                        rfq_id=rfq_id,
                        vendor_key=vendor_key,
                        vendor_name=vendor_name,
                        mode=mode,
                        status="Active",
                        seat_token_hash=token_hash,
                        seat_token_expires_at=(
                            current_now + timedelta(hours=24) if token_hash else None
                        ),
                        version=1,
                        created_at=current_now,
                        updated_at=current_now,
                    )
                )

            self._add_event(
                session,
                rfq_id,
                "RFQ_CREATED",
                {
                    "item_name": item_name,
                    "quantity": quantity,
                    "vendor_count": len(vendors),
                    "parent_rfq_id": parent_rfq_id,
                },
                now=current_now,
            )
            if transaction is None:
                session.commit()

        return rfq_id, seat_tokens

    @staticmethod
    def _validate_owner_grant(
        owner_digest_row: str | None, expires_at: datetime, digest: str, now: datetime
    ) -> None:
        if (
            owner_digest_row is None
            or expires_at <= ensure_utc(now)
            or not hmac.compare_digest(owner_digest_row, digest)
        ):
            raise InvalidBuyerCapabilityError()

    def authorize_buyer(self, rfq_id: str, digest: str, *, now: datetime) -> None:
        """Check ownership or deny uniformly regardless of the RFQ's existence."""
        with self._session_factory() as session:
            grant = session.execute(
                select(RfqRecord.owner_digest, RfqRecord.expires_at).where(RfqRecord.id == rfq_id)
            ).one_or_none()
            if grant is None:
                raise InvalidBuyerCapabilityError()
            self._validate_owner_grant(grant.owner_digest, grant.expires_at, digest, now)

    def revoke_buyer(self, rfq_id: str, digest: str, *, now: datetime) -> None:
        """Revoke RFQ access and the associated vendor invitation together."""
        with self._session_factory() as session:
            owner = self._active_owner(rfq_id, digest, now)
            clear_owner = (
                update(RfqRecord)
                .where(owner)
                .values(owner_digest=None, updated_at=RfqRecord.updated_at)
            )
            if _rowcount(session, clear_owner) != 1:
                raise InvalidBuyerCapabilityError()
            session.execute(
                update(VendorThreadRecord)
                .where(VendorThreadRecord.rfq_id == rfq_id, VendorThreadRecord.mode == "LIVE_HUMAN")
                .values(
                    seat_token_hash=None,
                    seat_token_expires_at=None,
                    invite_version=VendorThreadRecord.invite_version + 1,
                )
            )
            session.commit()

    @staticmethod
    def _active_owner(rfq_id: str, digest: str, now: datetime) -> ColumnElement[bool]:
        return (
            (RfqRecord.id == rfq_id)
            & (RfqRecord.owner_digest == digest)
            & (RfqRecord.expires_at > ensure_utc(now))
        )

    def set_invitation(
        self,
        rfq_id: str,
        owner_digest: str,
        seat_id: str,
        *,
        expected_version: int,
        token_digest: str | None,
        now: datetime,
    ) -> VendorThreadRecord:
        """Register, rotate or revoke a seat digest. An exact retry returns the same expiry."""
        current_now = ensure_utc(now)
        with self._session_factory() as session:
            # Lock the owner row first on Postgres, in the same order as owner revocation.
            owner = select(RfqRecord.expires_at).where(
                self._active_owner(rfq_id, owner_digest, now)
            )
            mutable_owner_exists = owner.where(
                RfqRecord.status.notin_(FINALIZED_RFQ_STATUSES)
            ).exists()
            if session.bind is not None and session.bind.dialect.name == "postgresql":
                owner = owner.with_for_update()
            retention = session.scalar(owner)
            if retention is None:
                raise InvalidBuyerCapabilityError()
            expires = min(retention, current_now + timedelta(hours=24))
            registration = (
                update(VendorThreadRecord)
                .where(
                    VendorThreadRecord.id == seat_id,
                    VendorThreadRecord.rfq_id == rfq_id,
                    VendorThreadRecord.mode == "LIVE_HUMAN",
                    VendorThreadRecord.invite_version == expected_version,
                    mutable_owner_exists,
                )
                .values(
                    seat_token_hash=token_digest,
                    seat_token_expires_at=expires if token_digest is not None else None,
                    invite_version=expected_version + 1,
                )
                .returning(VendorThreadRecord)
            )
            if token_digest is not None:
                registration = registration.where(
                    or_(
                        VendorThreadRecord.seat_token_hash.is_(None),
                        VendorThreadRecord.seat_token_hash != token_digest,
                    )
                )
            try:
                seat = session.scalar(registration)
            except IntegrityError:
                raise ConflictError("Use a fresh vendor capability for this invitation.") from None
            if seat is None:
                seat = session.get(VendorThreadRecord, seat_id)
                if seat is None or seat.rfq_id != rfq_id or seat.mode != "LIVE_HUMAN":
                    raise InvalidSeatTokenError("Invalid or inactive human vendor seat")
                if (
                    seat.invite_version != expected_version + 1
                    or seat.seat_token_hash != token_digest
                ):
                    status = session.scalar(select(RfqRecord.status).where(RfqRecord.id == rfq_id))
                    if status in FINALIZED_RFQ_STATUSES:
                        raise ImmutableRfqError(f"RFQ {rfq_id} is immutable ({status})")
                    raise ConflictError("Invitation changed. Refresh its version before retrying.")
            else:
                self._add_event(
                    session,
                    rfq_id,
                    "VENDOR_INVITATION_CHANGED",
                    {
                        "version": seat.invite_version,
                        "expires_at": expires.isoformat() if token_digest is not None else None,
                    },
                    thread_id=seat.id,
                    now=current_now,
                )
            session.commit()
            return seat

    def verify_seat_token(
        self, thread_id: str, raw_token: str, *, now: datetime | None = None
    ) -> VendorThreadRecord:
        """Verify X-Vendor-Seat-Token via constant-time hash comparison."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        with self._session_factory() as session:
            thread = session.get(VendorThreadRecord, thread_id)
            if (
                thread is None
                or thread.mode != "LIVE_HUMAN"
                or not thread.seat_token_hash
                or thread.seat_token_expires_at is None
                or thread.seat_token_expires_at <= current_now
            ):
                raise InvalidSeatTokenError("Invalid or inactive human vendor seat")
            presented_hash = _sha256_hex(raw_token)
            if not hmac.compare_digest(thread.seat_token_hash, presented_hash):
                raise InvalidSeatTokenError("Invalid or inactive human vendor seat")
            return thread

    def get_rfq_bundle(
        self,
        rfq_id: str,
        *,
        transaction: Session | None = None,
        vendor_seat_id: str | None = None,
    ) -> RfqBundle:
        """Read a committed aggregate; vendor reads scope rounds and omit private audit events."""
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            if transaction is None:
                # PostgreSQL's default READ COMMITTED can give each SELECT a different view.
                if session.get_bind().dialect.name == "postgresql":
                    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
                else:
                    # sqlite3's legacy transaction mode does not begin on SELECT.
                    session.connection().exec_driver_sql("BEGIN")
            rfq = session.get(RfqRecord, rfq_id)
            if rfq is None:
                raise NotFoundError(f"RFQ {rfq_id} not found")
            threads = list(
                session.scalars(
                    select(VendorThreadRecord)
                    .where(VendorThreadRecord.rfq_id == rfq_id)
                    .order_by(VendorThreadRecord.created_at.asc())
                )
            )
            round_query = select(NegotiationRoundRecord).where(
                NegotiationRoundRecord.rfq_id == rfq_id
            )
            if vendor_seat_id is not None:
                round_query = round_query.where(NegotiationRoundRecord.thread_id == vendor_seat_id)
            rounds = list(
                session.scalars(
                    round_query.order_by(
                        NegotiationRoundRecord.round_number.asc(),
                        NegotiationRoundRecord.created_at.asc(),
                    )
                )
            )
            events = (
                []
                if vendor_seat_id is not None
                else list(
                    session.scalars(
                        select(AuditEventRecord)
                        .where(AuditEventRecord.rfq_id == rfq_id)
                        .order_by(AuditEventRecord.cursor.asc())
                    )
                )
            )
            return RfqBundle(rfq=rfq, threads=threads, rounds=rounds, events=events)

    def transition_rfq_status(
        self,
        rfq_id: str,
        *,
        expected_version: int,
        new_status: str,
        winning_thread_id: str | None = None,
        decision_reason: str | None = None,
        decision_action: str | None = None,
        now: datetime | None = None,
        transaction: Session | None = None,
    ) -> RfqRecord:
        """Atomically transition RFQ status while enforcing BR-03 single winner and BR-04 lock."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            rfq_stmt = select(RfqRecord).where(RfqRecord.id == rfq_id)
            if session.bind is not None and session.bind.dialect.name == "postgresql":
                rfq_stmt = rfq_stmt.with_for_update()
            rfq = session.scalar(rfq_stmt)
            if rfq is None:
                raise NotFoundError(f"RFQ {rfq_id} not found")
            if rfq.status in FINALIZED_RFQ_STATUSES:
                raise ImmutableRfqError(f"RFQ {rfq_id} is already locked as {rfq.status}")
            if rfq.version != expected_version:
                raise ConflictError(f"Version conflict updating RFQ {rfq_id}")
            if new_status == "Approved":
                if not winning_thread_id:
                    raise ValueError("Approved status requires a winning_thread_id (BR-03)")
                winner = session.get(VendorThreadRecord, winning_thread_id)
                if winner is None or winner.rfq_id != rfq_id:
                    raise NotFoundError("Winning thread does not belong to this RFQ")

            previous_status = rfq.status
            finalized = current_now if new_status in FINALIZED_RFQ_STATUSES else rfq.finalized_at
            stmt = (
                update(RfqRecord)
                .where(
                    RfqRecord.id == rfq_id,
                    RfqRecord.version == expected_version,
                    RfqRecord.status.notin_(FINALIZED_RFQ_STATUSES),
                )
                .values(
                    status=new_status,
                    winning_thread_id=winning_thread_id,
                    decision_reason=decision_reason,
                    finalized_at=finalized,
                    version=RfqRecord.version + 1,
                    updated_at=current_now,
                )
            )
            if _rowcount(session, stmt) != 1:
                session.rollback()
                raise ConflictError(f"Version conflict updating RFQ {rfq_id}")

            self._add_event(
                session,
                rfq_id,
                f"RFQ_STATUS_{new_status.upper()}",
                {
                    "previous_status": previous_status,
                    "new_status": new_status,
                    "winning_thread_id": winning_thread_id,
                    "decision_reason": decision_reason,
                    "decision_action": decision_action,
                },
                thread_id=winning_thread_id,
                now=current_now,
            )
            if transaction is None:
                session.commit()
            updated = session.get(RfqRecord, rfq_id)
            assert updated is not None
            return updated

    def cancel_open_threads(self, rfq_id: str, *, now: datetime, transaction: Session) -> None:
        """Close unfinished threads under the caller's RFQ lock."""
        threads = list(
            transaction.scalars(
                select(VendorThreadRecord).where(
                    VendorThreadRecord.rfq_id == rfq_id,
                    VendorThreadRecord.status.in_(("Active", "WaitingHuman", "ProcessingHuman")),
                )
            )
        )
        for thread in threads:
            if thread.pending_reply_key is not None:
                transaction.execute(
                    delete(IdempotencyKeyRecord).where(
                        IdempotencyKeyRecord.idempotency_key == thread.pending_reply_key,
                        IdempotencyKeyRecord.state == "IN_PROGRESS",
                    )
                )
            if (
                _rowcount(
                    transaction,
                    update(VendorThreadRecord)
                    .where(
                        VendorThreadRecord.id == thread.id,
                        VendorThreadRecord.version == thread.version,
                    )
                    .values(
                        status="Cancelled",
                        turn_ref=None,
                        turn_deadline_at=None,
                        pending_reply_key=None,
                        version=VendorThreadRecord.version + 1,
                        updated_at=ensure_utc(now),
                    ),
                )
                != 1
            ):
                raise ConflictError(f"Version conflict cancelling thread {thread.id}")
            self._thread_status_event(
                transaction, thread, thread.status, "Cancelled", thread.current_round, now=now
            )

    def set_human_deadline(
        self,
        thread_id: str,
        *,
        expected_version: int,
        deadline: datetime,
        current_round: int | None = None,
        now: datetime | None = None,
        transaction: Session | None = None,
    ) -> VendorThreadRecord:
        """Atomically mark a human vendor thread as WaitingHuman with a persisted deadline."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        utc_deadline = ensure_utc(deadline)
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            thread = session.get(VendorThreadRecord, thread_id)
            if thread is None:
                raise NotFoundError(f"Thread {thread_id} not found")
            if transaction is None:
                self._lock_rfq(session, thread.rfq_id)
            previous_status = thread.status
            round_number = thread.current_round if current_round is None else current_round
            rfq = session.get(RfqRecord, thread.rfq_id)
            if rfq is not None and rfq.status in FINALIZED_RFQ_STATUSES:
                raise ImmutableRfqError(f"RFQ {rfq.id} is immutable")

            update_values: dict[str, Any] = {
                "status": "WaitingHuman",
                "turn_ref": str(uuid4()),
                "turn_deadline_at": utc_deadline,
                "version": VendorThreadRecord.version + 1,
                "updated_at": current_now,
            }
            if current_round is not None:
                update_values["current_round"] = current_round

            stmt = (
                update(VendorThreadRecord)
                .where(
                    VendorThreadRecord.id == thread_id,
                    VendorThreadRecord.version == expected_version,
                )
                .values(**update_values)
            )
            if _rowcount(session, stmt) != 1:
                session.rollback()
                raise ConflictError(f"Version conflict opening human deadline for {thread_id}")

            self._add_event(
                session,
                thread.rfq_id,
                "HUMAN_TURN_OPENED",
                {"turn_deadline_at": utc_deadline.isoformat(), "round_number": round_number},
                thread_id=thread_id,
                now=current_now,
            )
            self._thread_status_event(
                session,
                thread,
                previous_status,
                "WaitingHuman",
                round_number,
                now=current_now,
            )
            if transaction is None:
                session.commit()
            updated = session.get(VendorThreadRecord, thread_id)
            assert updated is not None
            return updated

    def claim_human_turn(
        self,
        thread: VendorThreadRecord,
        *,
        now: datetime,
        invite_digest: str | None,
        invite_version: int | None,
        pending_reply_key: str | None,
        transaction: Session,
    ) -> None:
        """Claim a still-open turn before resuming the graph or calling the model."""
        with nullcontext(transaction) as session:
            stmt = update(VendorThreadRecord).where(
                VendorThreadRecord.id == thread.id,
                VendorThreadRecord.version == thread.version,
                VendorThreadRecord.status == "WaitingHuman",
                VendorThreadRecord.turn_deadline_at > ensure_utc(now),
            )
            if invite_digest is not None:
                stmt = stmt.where(
                    VendorThreadRecord.seat_token_hash == invite_digest,
                    VendorThreadRecord.invite_version == invite_version,
                    VendorThreadRecord.seat_token_expires_at > ensure_utc(now),
                )
            if (
                _rowcount(
                    session,
                    stmt.values(
                        status="ProcessingHuman",
                        version=VendorThreadRecord.version + 1,
                        turn_deadline_at=None,
                        pending_reply_key=pending_reply_key,
                        updated_at=ensure_utc(now),
                    ),
                )
                != 1
            ):
                raise ConflictError("This vendor turn is no longer open")
            self._thread_status_event(
                session,
                thread,
                "WaitingHuman",
                "ProcessingHuman",
                thread.current_round,
                now=ensure_utc(now),
            )

    def finish_reply(
        self, thread: VendorThreadRecord, body: dict[str, Any], *, transaction: Session
    ) -> None:
        if thread.pending_reply_key is not None:
            self.complete_idempotency(
                thread.pending_reply_key,
                status_code=200,
                response_body=body,
                transaction=transaction,
            )
            transaction.execute(
                update(VendorThreadRecord)
                .where(VendorThreadRecord.id == thread.id)
                .values(pending_reply_key=None, updated_at=VendorThreadRecord.updated_at)
            )

    def update_thread(
        self,
        thread_id: str,
        *,
        expected_version: int,
        status: str | None = None,
        current_round: int | None = None,
        latest_unit_price: float | None | object = _UNSET,
        latest_delivery_days: int | None | object = _UNSET,
        latest_payment_terms: str | None | object = _UNSET,
        latest_message: str | None | object = _UNSET,
        price_score: float | None | object = _UNSET,
        delivery_score: float | None | object = _UNSET,
        payment_score: float | None | object = _UNSET,
        composite_score: float | None | object = _UNSET,
        clear_deadline: bool = False,
        now: datetime | None = None,
        transaction: Session | None = None,
    ) -> VendorThreadRecord:
        """Optimistically update vendor thread state and latest scored offer."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            thread = session.get(VendorThreadRecord, thread_id)
            if thread is None:
                raise NotFoundError(f"Thread {thread_id} not found")
            if transaction is None:
                self._lock_rfq(session, thread.rfq_id)
            previous_status = thread.status
            round_number = thread.current_round if current_round is None else current_round
            rfq = session.get(RfqRecord, thread.rfq_id)
            if rfq is not None and rfq.status in FINALIZED_RFQ_STATUSES:
                raise ImmutableRfqError(f"RFQ {rfq.id} is immutable")

            values: dict[str, Any] = {
                "version": VendorThreadRecord.version + 1,
                "updated_at": current_now,
            }
            if status is not None:
                values["status"] = status
            if current_round is not None:
                values["current_round"] = current_round
            if clear_deadline:
                values["turn_deadline_at"] = None

            optional_fields = {
                "latest_unit_price": latest_unit_price,
                "latest_delivery_days": latest_delivery_days,
                "latest_payment_terms": latest_payment_terms,
                "latest_message": latest_message,
                "price_score": price_score,
                "delivery_score": delivery_score,
                "payment_score": payment_score,
                "composite_score": composite_score,
            }
            for field_name, field_val in optional_fields.items():
                if field_val is not _UNSET:
                    values[field_name] = field_val

            stmt = (
                update(VendorThreadRecord)
                .where(
                    VendorThreadRecord.id == thread_id,
                    VendorThreadRecord.version == expected_version,
                )
                .values(**values)
            )
            if _rowcount(session, stmt) != 1:
                session.rollback()
                raise ConflictError(f"Version conflict updating thread {thread_id}")

            if status is not None:
                self._thread_status_event(
                    session,
                    thread,
                    previous_status,
                    status,
                    round_number,
                    now=current_now,
                )
            if transaction is None:
                session.commit()
            updated = session.get(VendorThreadRecord, thread_id)
            assert updated is not None
            return updated

    def expire_due_human_threads(
        self,
        rfq_id: str,
        *,
        now: datetime | None = None,
    ) -> list[str]:
        """Atomically expire WaitingHuman threads whose persisted deadline has elapsed."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        expired_ids: list[str] = []

        with self._session_factory() as session:
            candidates = list(
                session.scalars(
                    select(VendorThreadRecord).where(
                        VendorThreadRecord.rfq_id == rfq_id,
                        VendorThreadRecord.mode == "LIVE_HUMAN",
                        VendorThreadRecord.status == "WaitingHuman",
                        VendorThreadRecord.turn_deadline_at.is_not(None),
                        VendorThreadRecord.turn_deadline_at <= current_now,
                    )
                )
            )
            if candidates:
                self._lock_rfq(session, rfq_id)
                if session.scalar(select(RfqRecord.status).where(RfqRecord.id == rfq_id)) not in {
                    "Draft",
                    "Negotiating",
                }:
                    return []
            for thread in candidates:
                stmt = (
                    update(VendorThreadRecord)
                    .where(
                        VendorThreadRecord.id == thread.id,
                        VendorThreadRecord.version == thread.version,
                        VendorThreadRecord.status == "WaitingHuman",
                    )
                    .values(
                        status="TimedOut",
                        turn_deadline_at=None,
                        version=VendorThreadRecord.version + 1,
                        updated_at=current_now,
                    )
                )
                if _rowcount(session, stmt) == 1:
                    expired_ids.append(thread.id)
                    session.add(
                        NegotiationRoundRecord(
                            rfq_id=rfq_id,
                            thread_id=thread.id,
                            round_number=thread.current_round,
                            actor="SYSTEM",
                            action="TIMEOUT",
                            message="Human vendor turn deadline expired after 3 minutes",
                            guardrail_status="PASSED",
                            guardrail_violations=[],
                            created_at=current_now,
                        )
                    )
                    self._add_event(
                        session,
                        rfq_id,
                        "HUMAN_TIMEOUT",
                        {
                            "expired_at": current_now.isoformat(),
                            "round_number": thread.current_round,
                        },
                        thread_id=thread.id,
                        now=current_now,
                    )
                    self._thread_status_event(
                        session,
                        thread,
                        "WaitingHuman",
                        "TimedOut",
                        thread.current_round,
                        now=current_now,
                    )
            session.commit()

        return expired_ids

    def record_round(
        self,
        *,
        rfq_id: str,
        thread_id: str,
        round_number: int,
        actor: str,
        action: str,
        unit_price: float | None = None,
        delivery_days: int | None = None,
        payment_terms: str | None = None,
        message: str = "",
        guardrail_status: str = "PASSED",
        guardrail_violations: list[str] | None = None,
        retry_used: bool = False,
        latency_ms: int | None = None,
        inference_mode: str | None = None,
        token_usage: dict[str, int] | None = None,
        request_id: str | None = None,
        now: datetime | None = None,
        transaction: Session | None = None,
    ) -> NegotiationRoundRecord:
        """Append a structured negotiation round and matching audit event."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        violations = list(guardrail_violations or [])
        capped_msg = message[:2000]
        resolved_req_id = request_id if request_id is not None else get_current_request_id()
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            round_row = NegotiationRoundRecord(
                rfq_id=rfq_id,
                thread_id=thread_id,
                round_number=round_number,
                actor=actor,
                action=action,
                unit_price=unit_price,
                delivery_days=delivery_days,
                payment_terms=payment_terms,
                message=capped_msg,
                guardrail_status=guardrail_status,
                guardrail_violations=violations,
                retry_used=retry_used,
                latency_ms=latency_ms,
                request_id=resolved_req_id,
                created_at=current_now,
            )
            event_payload: dict[str, Any] = {
                "round_number": round_number,
                "actor": actor,
                "action": action,
                "unit_price": unit_price,
                "delivery_days": delivery_days,
                "payment_terms": payment_terms,
                "message": capped_msg,
                "guardrail_status": guardrail_status,
                "guardrail_violations": violations,
                "retry_used": retry_used,
                "latency_ms": latency_ms,
                "inference_mode": inference_mode,
            }
            if token_usage is not None:
                event_payload["token_usage"] = dict(token_usage)
            self._add_event(
                session,
                rfq_id,
                "ROUND_RECORDED",
                event_payload,
                thread_id=thread_id,
                request_id=resolved_req_id,
                now=current_now,
            )
            session.add(round_row)
            if transaction is None:
                session.commit()
            return round_row

    def append_event(
        self,
        rfq_id: str,
        event_type: str,
        payload: dict[str, Any],
        *,
        thread_id: str | None = None,
        request_id: str | None = None,
        now: datetime | None = None,
        transaction: Session | None = None,
    ) -> int:
        """Append an arbitrary ordered audit/SSE event and return its monotonic ID."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            event_row = self._add_event(
                session,
                rfq_id,
                event_type,
                payload,
                thread_id=thread_id,
                request_id=request_id,
                now=current_now,
            )
            if transaction is None:
                session.commit()
            else:
                session.flush()
            return event_row.id

    def list_events_after(self, rfq_id: str, after_id: int = 0) -> list[AuditEventRecord]:
        """Return ordered audit events strictly newer than `after_id` for SSE replay."""
        with self._session_factory() as session:
            return list(
                session.scalars(
                    select(AuditEventRecord)
                    .where(
                        AuditEventRecord.rfq_id == rfq_id,
                        AuditEventRecord.id > after_id,
                    )
                    .order_by(AuditEventRecord.id.asc())
                )
            )

    def observation_head(self, rfq_id: str) -> tuple[str, int]:
        with self._session_factory() as session:
            row = session.execute(
                select(RfqRecord.status, RfqRecord.last_event_cursor).where(RfqRecord.id == rfq_id)
            ).one_or_none()
            if row is None:
                raise NotFoundError("RFQ is unavailable")
            return row.status, row.last_event_cursor

    def list_events_after_cursor(self, rfq_id: str, cursor: int) -> list[AuditEventRecord]:
        with self._session_factory() as session:
            return list(
                session.scalars(
                    select(AuditEventRecord)
                    .where(AuditEventRecord.rfq_id == rfq_id, AuditEventRecord.cursor > cursor)
                    .order_by(AuditEventRecord.cursor)
                )
            )

    def poll_buyer_events(
        self,
        rfq_id: str,
        owner_digest: str,
        *,
        after_cursor: int,
        now: datetime,
    ) -> tuple[str, list[AuditEventRecord]]:
        """Authorize buyer, read current RFQ status, and fetch new events in one DB session."""
        with self._session_factory() as session:
            row = session.execute(
                select(
                    RfqRecord.owner_digest,
                    RfqRecord.expires_at,
                    RfqRecord.status,
                    RfqRecord.last_event_cursor,
                ).where(RfqRecord.id == rfq_id)
            ).one_or_none()
            if row is None:
                raise InvalidBuyerCapabilityError()
            self._validate_owner_grant(row.owner_digest, row.expires_at, owner_digest, now)
            if row.last_event_cursor <= after_cursor:
                return row.status, []
            events = list(
                session.scalars(
                    select(AuditEventRecord)
                    .where(
                        AuditEventRecord.rfq_id == rfq_id,
                        AuditEventRecord.cursor > after_cursor,
                    )
                    .order_by(AuditEventRecord.cursor)
                )
            )
            return row.status, events

    def claim_idempotency(
        self,
        key: str,
        endpoint: str,
        payload_bytes: bytes,
        *,
        now: datetime | None = None,
        transaction: Session | None = None,
        ttl: timedelta = timedelta(hours=24),
    ) -> tuple[int, dict[str, Any]] | None:
        """Claim an Idempotency-Key atomically or return its completed cached response."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        request_hash = _sha256_hex(payload_bytes)
        expires_at = current_now + ttl

        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            session.execute(
                delete(IdempotencyKeyRecord).where(
                    IdempotencyKeyRecord.idempotency_key == key,
                    IdempotencyKeyRecord.expires_at <= current_now,
                )
            )
            try:
                with session.begin_nested():
                    session.add(
                        IdempotencyKeyRecord(
                            idempotency_key=key,
                            endpoint=endpoint,
                            request_hash=request_hash,
                            state="IN_PROGRESS",
                            created_at=current_now,
                            expires_at=expires_at,
                        )
                    )
                    session.flush()
            except IntegrityError as exc:
                existing = session.get(IdempotencyKeyRecord, key)
                if existing is None:  # pragma: no cover - defensive race fallback
                    raise ConflictError("Idempotency claim contention") from exc
                if existing.endpoint != endpoint or existing.request_hash != request_hash:
                    raise IdempotencyMismatchError(
                        "Idempotency-Key reused with different endpoint or payload"
                    ) from exc
                if existing.state != "COMPLETED" or existing.status_code is None:
                    raise InFlightIdempotencyError(
                        "Request with this Idempotency-Key is in progress"
                    ) from exc
                return (existing.status_code, existing.response_body or {})

            if transaction is None:
                session.commit()
            return None

    def read_reply(
        self, intent: ReplyIntent, *, now: datetime
    ) -> tuple[int, dict[str, Any]] | None:
        """Check an authenticated reply intent before choosing replay or continuation."""
        with self._session_factory() as session:
            row = session.get(IdempotencyKeyRecord, intent.key)
            if row is None or row.expires_at <= ensure_utc(now):
                return None
            if row.endpoint != intent.endpoint or row.request_hash != _sha256_hex(intent.body):
                raise IdempotencyMismatchError("Idempotency-Key reused with a different reply")
            if row.state == "COMPLETED" and row.status_code is not None:
                return row.status_code, row.response_body or {}
            return None

    def release_idempotency(self, key: str) -> None:
        """Release an IN_PROGRESS Idempotency-Key claim when a request errors before completion."""
        with self._session_factory() as session:
            session.execute(
                delete(IdempotencyKeyRecord).where(
                    IdempotencyKeyRecord.idempotency_key == key,
                    IdempotencyKeyRecord.state == "IN_PROGRESS",
                )
            )
            session.commit()

    def complete_idempotency(
        self,
        key: str,
        *,
        status_code: int,
        response_body: dict[str, Any],
        transaction: Session | None = None,
    ) -> None:
        """Persist final JSON response while stripping raw liveSeatToken secrets (#16)."""
        stored = dict(response_body)
        if stored.get("liveSeatToken") is not None:
            stored["liveSeatToken"] = None
        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            session.execute(
                update(IdempotencyKeyRecord)
                .where(IdempotencyKeyRecord.idempotency_key == key)
                .values(
                    state="COMPLETED",
                    status_code=status_code,
                    response_body=stored,
                )
            )
            if transaction is None:
                session.commit()

    def purge_expired_data(self, *, now: datetime | None = None) -> int:
        """Delete expired RFQs, orphaned LangGraph checkpoints, idempotency keys, and buckets."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        deleted = 0
        with self._session_factory() as session:
            for model in (RfqRecord, IdempotencyKeyRecord, RateLimitBucketRecord):
                deleted += _rowcount(
                    session,
                    delete(model).where(model.expires_at <= current_now),
                )
            inspector = inspect(session.connection())
            cp_delete_stmts = {
                "checkpoint_writes": text(
                    "DELETE FROM checkpoint_writes "
                    "WHERE substr(thread_id, 1, 36) NOT IN (SELECT id FROM rfqs)"
                ),
                "checkpoint_blobs": text(
                    "DELETE FROM checkpoint_blobs "
                    "WHERE substr(thread_id, 1, 36) NOT IN (SELECT id FROM rfqs)"
                ),
                "checkpoints": text(
                    "DELETE FROM checkpoints "
                    "WHERE substr(thread_id, 1, 36) NOT IN (SELECT id FROM rfqs)"
                ),
            }
            for cp_table, stmt in cp_delete_stmts.items():
                if inspector.has_table(cp_table):
                    deleted += _rowcount(session, stmt)
            session.commit()
        return deleted


class RateLimiter:
    """Atomic per-IP hourly and global daily quota limiter backed by fixed-window buckets."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def _ensure_bucket(
        self,
        session: Session,
        bucket_key: str,
        expires_at: datetime,
    ) -> None:
        try:
            with session.begin_nested():
                session.add(
                    RateLimitBucketRecord(
                        bucket_key=bucket_key,
                        count=0,
                        expires_at=expires_at,
                    )
                )
                session.flush()
        except IntegrityError:
            pass

    def _increment_if_below(
        self,
        session: Session,
        bucket_key: str,
        limit: int,
        error_message: str,
        retry_after_seconds: int,
    ) -> None:
        stmt = (
            update(RateLimitBucketRecord)
            .where(
                RateLimitBucketRecord.bucket_key == bucket_key,
                RateLimitBucketRecord.count < limit,
            )
            .values(count=RateLimitBucketRecord.count + 1)
        )
        if _rowcount(session, stmt) != 1:
            session.rollback()
            raise RateLimitExceededError(error_message, retry_after_seconds)

    def check_and_increment(
        self,
        client_ip: str,
        salt: str,
        *,
        ip_limit_per_hour: int,
        daily_limit: int,
        now: datetime | None = None,
        transaction: Session | None = None,
    ) -> None:
        """Atomically enforce both per-IP hourly cap and global daily cap (FR-12)."""
        current_now = ensure_utc(now) if now is not None else utc_now()
        ip_hash = _sha256_hex(f"{salt}:{client_ip}")[:32]
        ip_key = f"ip:{current_now.strftime('%Y%m%d%H')}:{ip_hash}"
        day_key = f"daily:{current_now.strftime('%Y%m%d')}"
        next_hour = current_now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        next_day = current_now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
            days=1
        )

        with (
            nullcontext(transaction) if transaction is not None else self._session_factory()
        ) as session:
            self._ensure_bucket(session, ip_key, current_now + timedelta(hours=2))
            self._ensure_bucket(session, day_key, current_now + timedelta(days=2))
            self._increment_if_below(
                session,
                ip_key,
                ip_limit_per_hour,
                "Per-IP hourly request quota exceeded",
                max(1, math.ceil((next_hour - current_now).total_seconds())),
            )
            self._increment_if_below(
                session,
                day_key,
                daily_limit,
                "Global daily demo cap exceeded",
                max(1, math.ceil((next_day - current_now).total_seconds())),
            )
            if transaction is None:
                session.commit()
