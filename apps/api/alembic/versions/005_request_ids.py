"""Store optional request_id on negotiation_rounds and audit_events for telemetry correlation."""

import sqlalchemy as sa

from alembic import op

revision = "005_request_ids"
down_revision = "004_committed_event_cursors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "negotiation_rounds", sa.Column("request_id", sa.String(length=64), nullable=True)
    )
    op.create_index("ix_negotiation_rounds_request_id", "negotiation_rounds", ["request_id"])
    op.add_column("audit_events", sa.Column("request_id", sa.String(length=64), nullable=True))
    op.create_index("ix_audit_events_request_id", "audit_events", ["request_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_request_id", table_name="audit_events")
    op.drop_column("audit_events", "request_id")
    op.drop_index("ix_negotiation_rounds_request_id", table_name="negotiation_rounds")
    op.drop_column("negotiation_rounds", "request_id")
