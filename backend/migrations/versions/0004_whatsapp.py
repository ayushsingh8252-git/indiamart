"""WhatsApp templates, the do-not-contact list, and two lead details from IndiaMART."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

NOW = sa.text("now()")
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("leads", sa.Column("query_type", sa.Text))
    op.add_column("leads", sa.Column("buyer_state", sa.Text))
    op.create_unique_constraint("uq_sellers_wa_phone_id", "sellers", ["wa_phone_id"])
    op.create_index("ix_followups_seller_sent", "followups", ["seller_id", "sent_at"])
    op.create_table(
        "wa_templates",
        sa.Column(
            "seller_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sellers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("language", sa.Text, nullable=False),
        sa.Column("meta_id", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("updated_at", TIME, nullable=False, server_default=NOW),
    )
    op.create_index("ix_wa_templates_meta_id", "wa_templates", ["meta_id"])
    op.create_table(
        "dnd_suppression",
        sa.Column("phone", sa.Text, primary_key=True),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("added_at", TIME, nullable=False, server_default=NOW),
    )


def downgrade() -> None:
    op.drop_table("dnd_suppression")
    op.drop_table("wa_templates")
    op.drop_index("ix_followups_seller_sent", "followups")
    op.drop_constraint("uq_sellers_wa_phone_id", "sellers")
    op.drop_column("leads", "buyer_state")
    op.drop_column("leads", "query_type")
