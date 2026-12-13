"""Initial schema for procurement RFQs, threads, rounds, audits, idempotency, and quotas."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rfqs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("parent_rfq_id", sa.String(length=36), nullable=True),
        sa.Column("scenario_key", sa.String(length=64), nullable=True),
        sa.Column("item_name", sa.String(length=200), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("target_unit_price", sa.Float(), nullable=False),
        sa.Column("max_unit_price", sa.Float(), nullable=False),
        sa.Column("max_delivery_days", sa.Integer(), nullable=False),
        sa.Column("preferred_payment_term", sa.String(length=16), nullable=False),
        sa.Column("allowed_payment_terms", sa.JSON(), nullable=False),
        sa.Column("scoring_preset", sa.String(length=32), nullable=False),
        sa.Column("weight_price", sa.Integer(), nullable=False),
        sa.Column("weight_delivery", sa.Integer(), nullable=False),
        sa.Column("weight_payment", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("winning_thread_id", sa.String(length=36), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["parent_rfq_id"], ["rfqs.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_rfqs_expires_at", "rfqs", ["expires_at"])

    op.create_table(
        "vendor_threads",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("rfq_id", sa.String(length=36), nullable=False),
        sa.Column("vendor_key", sa.String(length=64), nullable=False),
        sa.Column("vendor_name", sa.String(length=120), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("current_round", sa.Integer(), nullable=False),
        sa.Column("latest_unit_price", sa.Float(), nullable=True),
        sa.Column("latest_delivery_days", sa.Integer(), nullable=True),
        sa.Column("latest_payment_terms", sa.String(length=16), nullable=True),
        sa.Column("latest_message", sa.Text(), nullable=True),
        sa.Column("price_score", sa.Float(), nullable=True),
        sa.Column("delivery_score", sa.Float(), nullable=True),
        sa.Column("payment_score", sa.Float(), nullable=True),
        sa.Column("composite_score", sa.Float(), nullable=True),
        sa.Column("seat_token_hash", sa.String(length=64), nullable=True),
        sa.Column("turn_deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["rfq_id"], ["rfqs.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("rfq_id", "vendor_key", name="uq_vendor_threads_rfq_vendor"),
    )
    op.create_index("ix_vendor_threads_rfq_id", "vendor_threads", ["rfq_id"])
    op.create_index("idx_vendor_threads_deadline", "vendor_threads", ["status", "turn_deadline_at"])

    op.create_table(
        "negotiation_rounds",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("rfq_id", sa.String(length=36), nullable=False),
        sa.Column("thread_id", sa.String(length=36), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("unit_price", sa.Float(), nullable=True),
        sa.Column("delivery_days", sa.Integer(), nullable=True),
        sa.Column("payment_terms", sa.String(length=16), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("guardrail_status", sa.String(length=32), nullable=False),
        sa.Column("guardrail_violations", sa.JSON(), nullable=False),
        sa.Column("retry_used", sa.Boolean(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["rfq_id"], ["rfqs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["thread_id"], ["vendor_threads.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "thread_id", "round_number", "actor", name="uq_rounds_thread_round_actor"
        ),
    )
    op.create_index("ix_negotiation_rounds_rfq_id", "negotiation_rounds", ["rfq_id"])
    op.create_index("ix_negotiation_rounds_thread_id", "negotiation_rounds", ["thread_id"])
    op.create_index(
        "idx_rounds_thread_round",
        "negotiation_rounds",
        ["thread_id", "round_number", "created_at"],
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("rfq_id", sa.String(length=36), nullable=False),
        sa.Column("thread_id", sa.String(length=36), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["rfq_id"], ["rfqs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["thread_id"], ["vendor_threads.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_audit_events_rfq_id", "audit_events", ["rfq_id"])
    op.create_index("ix_audit_events_thread_id", "audit_events", ["thread_id"])
    op.create_index("ix_audit_events_event_type", "audit_events", ["event_type"])
    op.create_index("idx_audit_rfq_time", "audit_events", ["rfq_id", "created_at"])

    op.create_table(
        "idempotency_keys",
        sa.Column("idempotency_key", sa.String(length=128), primary_key=True),
        sa.Column("endpoint", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("response_body", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_idempotency_keys_expires_at", "idempotency_keys", ["expires_at"])

    op.create_table(
        "rate_limit_buckets",
        sa.Column("bucket_key", sa.String(length=128), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rate_limit_buckets_expires_at", "rate_limit_buckets", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_rate_limit_buckets_expires_at", table_name="rate_limit_buckets")
    op.drop_table("rate_limit_buckets")
    op.drop_index("ix_idempotency_keys_expires_at", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
    op.drop_index("idx_audit_rfq_time", table_name="audit_events")
    op.drop_index("ix_audit_events_event_type", table_name="audit_events")
    op.drop_index("ix_audit_events_thread_id", table_name="audit_events")
    op.drop_index("ix_audit_events_rfq_id", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("idx_rounds_thread_round", table_name="negotiation_rounds")
    op.drop_index("ix_negotiation_rounds_thread_id", table_name="negotiation_rounds")
    op.drop_index("ix_negotiation_rounds_rfq_id", table_name="negotiation_rounds")
    op.drop_table("negotiation_rounds")
    op.drop_index("idx_vendor_threads_deadline", table_name="vendor_threads")
    op.drop_index("ix_vendor_threads_rfq_id", table_name="vendor_threads")
    op.drop_table("vendor_threads")
    op.drop_index("ix_rfqs_expires_at", table_name="rfqs")
    op.drop_table("rfqs")
