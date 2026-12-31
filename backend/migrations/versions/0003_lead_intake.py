"""Raw incoming leads and the activity log."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

NOW = sa.text("now()")
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "webhook_inbox",
        sa.Column(
            "id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
        ),
        sa.Column(
            "seller_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sellers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("raw", sa.Text, nullable=False),
        sa.Column("received_at", TIME, nullable=False, server_default=NOW),
        sa.Column("processed_at", TIME),
        sa.Column("error", sa.Text),
    )
    op.create_index("ix_webhook_inbox_seller", "webhook_inbox", ["seller_id", "received_at"])
    op.create_index(
        "ix_webhook_inbox_waiting",
        "webhook_inbox",
        ["received_at"],
        postgresql_where=sa.text("processed_at IS NULL"),
    )
    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("seller_id", UUID(as_uuid=True)),
        sa.Column("lead_id", UUID(as_uuid=True)),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("payload", JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", TIME, nullable=False, server_default=NOW),
    )
    op.create_index("ix_events_seller_created", "events", ["seller_id", "created_at"])
    op.create_index("ix_events_lead", "events", ["lead_id"])


def downgrade() -> None:
    op.drop_table("events")
    op.drop_table("webhook_inbox")
