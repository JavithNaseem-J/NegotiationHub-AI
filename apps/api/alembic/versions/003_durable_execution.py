"""Persist execution ownership and retry progress."""

import sqlalchemy as sa

from alembic import op

revision = "003_durable_execution"
down_revision = "002_rfq_capabilities"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rfqs", sa.Column("execution_generation", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("rfqs", sa.Column("execution_lease_until", sa.DateTime(timezone=True)))
    op.add_column(
        "rfqs", sa.Column("execution_abandons", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("vendor_threads", sa.Column("inference_key", sa.String(32)))
    op.add_column(
        "vendor_threads",
        sa.Column("inference_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("vendor_threads", sa.Column("pending_reply_key", sa.String(64)))


def downgrade() -> None:
    op.drop_column("vendor_threads", "pending_reply_key")
    op.drop_column("vendor_threads", "inference_attempts")
    op.drop_column("vendor_threads", "inference_key")
    op.drop_column("rfqs", "execution_abandons")
    op.drop_column("rfqs", "execution_lease_until")
    op.drop_column("rfqs", "execution_generation")
