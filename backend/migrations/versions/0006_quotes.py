"""Quotes, and the reminders that belong to them."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quotes",
        sa.Column(
            "id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
        ),
        sa.Column(
            "lead_id",
            UUID(as_uuid=True),
            sa.ForeignKey("leads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "seller_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sellers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("quote_number", sa.Text),
        sa.Column("amount", sa.Integer),
        sa.Column("pdf_url", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="sent"),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("won_at", sa.DateTime(timezone=True)),
        sa.Column("lost_reason", sa.Text),
    )
    op.create_index("ix_quotes_seller_sent", "quotes", ["seller_id", "sent_at"])
    op.create_index("ix_quotes_lead", "quotes", ["lead_id"])
    op.add_column(
        "followups",
        sa.Column("quote_id", UUID(as_uuid=True), sa.ForeignKey("quotes.id", ondelete="CASCADE")),
    )
    op.create_index("ix_followups_quote", "followups", ["quote_id"])


def downgrade() -> None:
    op.drop_column("followups", "quote_id")
    op.drop_table("quotes")
