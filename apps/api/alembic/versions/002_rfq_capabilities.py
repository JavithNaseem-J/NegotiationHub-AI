"""Store anonymous owner digests, invitation generations, and human turn references."""

import sqlalchemy as sa

from alembic import op

revision = "002_rfq_capabilities"
down_revision = "001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rfqs", sa.Column("owner_digest", sa.String(64), nullable=True))
    op.add_column("vendor_threads", sa.Column("seat_token_expires_at", sa.DateTime(timezone=True)))
    op.add_column(
        "vendor_threads",
        sa.Column("invite_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("vendor_threads", sa.Column("turn_ref", sa.String(36), nullable=True))
    op.create_index("uq_vendor_seat_digest", "vendor_threads", ["seat_token_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_vendor_seat_digest", table_name="vendor_threads")
    op.drop_column("vendor_threads", "turn_ref")
    op.drop_column("vendor_threads", "invite_version")
    op.drop_column("vendor_threads", "seat_token_expires_at")
    op.drop_column("rfqs", "owner_digest")
