"""SQLAlchemy ORM models and Neon Postgres (NullPool, no prepared stmts) / SQLite helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.pool import NullPool, StaticPool


def utc_now() -> datetime:
    """Return the current UTC timestamp with tzinfo=UTC."""
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Normalize naive or offset datetimes to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def normalize_db_url(db_url: str) -> str:
    """Normalize PostgreSQL scheme to psycopg v3 driver while preserving SQLite URLs."""
    if db_url.startswith("postgres://"):
        return "postgresql+psycopg://" + db_url.removeprefix("postgres://")
    if db_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + db_url.removeprefix("postgresql://")
    return db_url


def create_db_engine(db_url: str) -> Engine:
    """Build SQLAlchemy Engine using NullPool + prepare_threshold=None on Postgres."""
    normalized = normalize_db_url(db_url)
    if normalized.startswith("sqlite"):
        sqlite_kwargs: dict[str, Any] = {
            "future": True,
            "connect_args": {"check_same_thread": False},
        }
        if normalized in ("sqlite://", "sqlite:///:memory:"):
            sqlite_kwargs["poolclass"] = StaticPool
        engine = create_engine(normalized, **sqlite_kwargs)

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fk(dbapi_conn: Any, _connection_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    return create_engine(
        normalized,
        poolclass=NullPool,
        future=True,
        connect_args={"prepare_threshold": None, "connect_timeout": 10},
    )


class UtcDateTime(TypeDecorator[datetime]):
    """Store timestamps in UTC and rehydrate naive SQLite reads as aware UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return ensure_utc(value)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return ensure_utc(value)


class Base(DeclarativeBase):
    """Base declarative class for all procurement ORM models."""


class RfqRecord(Base):
    """Procurement request configuration, status, optimistic lock, and retention metadata."""

    __tablename__ = "rfqs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    parent_rfq_id: Mapped[str | None] = mapped_column(
        ForeignKey("rfqs.id", ondelete="SET NULL"),
        nullable=True,
    )
    scenario_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    item_name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer)
    target_unit_price: Mapped[float] = mapped_column(Float)
    max_unit_price: Mapped[float] = mapped_column(Float)
    max_delivery_days: Mapped[int] = mapped_column(Integer)
    preferred_payment_term: Mapped[str] = mapped_column(String(16))
    allowed_payment_terms: Mapped[list[str]] = mapped_column(JSON)
    scoring_preset: Mapped[str] = mapped_column(String(32))
    weight_price: Mapped[int] = mapped_column(Integer)
    weight_delivery: Mapped[int] = mapped_column(Integer)
    weight_payment: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="Draft")
    winning_thread_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)
    finalized_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    owner_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    execution_generation: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    execution_lease_until: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    execution_abandons: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_event_cursor: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(
        UtcDateTime,
        default=lambda: utc_now() + timedelta(days=30),
        index=True,
    )

    threads: Mapped[list[VendorThreadRecord]] = relationship(
        back_populates="rfq",
        cascade="all, delete-orphan",
        order_by="VendorThreadRecord.created_at",
    )


class VendorThreadRecord(Base):
    """Per-vendor negotiation state, latest compliant offer, scores, and human turn deadline."""

    __tablename__ = "vendor_threads"
    __table_args__ = (
        UniqueConstraint("rfq_id", "vendor_key", name="uq_vendor_threads_rfq_vendor"),
        Index("idx_vendor_threads_deadline", "status", "turn_deadline_at"),
        Index("uq_vendor_seat_digest", "seat_token_hash", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    rfq_id: Mapped[str] = mapped_column(ForeignKey("rfqs.id", ondelete="CASCADE"), index=True)
    vendor_key: Mapped[str] = mapped_column(String(64))
    vendor_name: Mapped[str] = mapped_column(String(120))
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32), default="Active")
    current_round: Mapped[int] = mapped_column(Integer, default=0)
    latest_unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_delivery_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latest_payment_terms: Mapped[str | None] = mapped_column(String(16), nullable=True)
    latest_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    delivery_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    payment_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    composite_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    seat_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    seat_token_expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    invite_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    turn_ref: Mapped[str | None] = mapped_column(String(36), nullable=True)
    inference_key: Mapped[str | None] = mapped_column(String(32), nullable=True)
    inference_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pending_reply_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    turn_deadline_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)

    rfq: Mapped[RfqRecord] = relationship(back_populates="threads")


class NegotiationRoundRecord(Base):
    """Append-only structured round history and guardrail outcome per vendor thread."""

    __tablename__ = "negotiation_rounds"
    __table_args__ = (
        UniqueConstraint("thread_id", "round_number", "actor", name="uq_rounds_thread_round_actor"),
        Index("idx_rounds_thread_round", "thread_id", "round_number", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    rfq_id: Mapped[str] = mapped_column(ForeignKey("rfqs.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("vendor_threads.id", ondelete="CASCADE"),
        index=True,
    )
    round_number: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(32))
    unit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    delivery_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(16), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    guardrail_status: Mapped[str] = mapped_column(String(32), default="PASSED")
    guardrail_violations: Mapped[list[str]] = mapped_column(JSON, default=list)
    retry_used: Mapped[bool] = mapped_column(Boolean, default=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)


class AuditEventRecord(Base):
    """Ordered audit and SSE replay event log scoped to an RFQ."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("idx_audit_rfq_time", "rfq_id", "created_at"),
        UniqueConstraint("rfq_id", "cursor", name="uq_audit_rfq_cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cursor: Mapped[int] = mapped_column(Integer)
    rfq_id: Mapped[str] = mapped_column(ForeignKey("rfqs.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[str | None] = mapped_column(
        ForeignKey("vendor_threads.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)


class IdempotencyKeyRecord(Base):
    """Atomic idempotency claim and cached JSON response storage."""

    __tablename__ = "idempotency_keys"

    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), default="IN_PROGRESS")
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(
        UtcDateTime,
        default=lambda: utc_now() + timedelta(hours=24),
        index=True,
    )


class RateLimitBucketRecord(Base):
    """Fixed-window counters for privacy-hashed IP hourly caps and global daily caps."""

    __tablename__ = "rate_limit_buckets"

    bucket_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
