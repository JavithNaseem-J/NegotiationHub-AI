"""Backfill a versioned per-RFQ cursor without changing historical audit IDs."""

import sqlalchemy as sa

from alembic import op

revision = "004_committed_event_cursors"
down_revision = "003_durable_execution"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rfqs", sa.Column("last_event_cursor", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("audit_events", sa.Column("cursor", sa.Integer(), nullable=True))
    op.execute(
        """
        WITH ranked AS (
            SELECT id, row_number() OVER (PARTITION BY rfq_id ORDER BY id) AS position
            FROM audit_events
        )
        UPDATE audit_events
        SET cursor = (SELECT position FROM ranked WHERE ranked.id = audit_events.id)
        """
    )
    op.execute(
        """
        UPDATE rfqs SET last_event_cursor = COALESCE(
            (SELECT MAX(cursor) FROM audit_events WHERE audit_events.rfq_id = rfqs.id), 0
        )
        """
    )
    with op.batch_alter_table("audit_events") as batch:
        batch.alter_column("cursor", existing_type=sa.Integer(), nullable=False)
        batch.create_unique_constraint("uq_audit_rfq_cursor", ["rfq_id", "cursor"])


def downgrade() -> None:
    with op.batch_alter_table("audit_events") as batch:
        batch.drop_constraint("uq_audit_rfq_cursor", type_="unique")
        batch.drop_column("cursor")
    op.drop_column("rfqs", "last_event_cursor")
