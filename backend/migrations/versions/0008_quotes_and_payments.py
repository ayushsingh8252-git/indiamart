"""How long a quote is valid, and what buyers said about an invoice."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    def link(name: str, table: str) -> sa.Column:
        key = sa.ForeignKey(f"{table}.id", ondelete="CASCADE")
        return sa.Column(name, UUID(as_uuid=True), key, nullable=False)

    op.add_column("quotes", sa.Column("valid_until", sa.Date))
    op.create_index("ix_quotes_seller_status", "quotes", ["seller_id", "status"])
    op.drop_index("ix_invoices_seller", "invoices")
    op.create_index("ix_invoices_seller", "invoices", ["seller_id", "status", "due_date"])
    op.create_table(
        "invoice_intents",
        sa.Column(
            "id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
        ),
        link("invoice_id", "invoices"),
        link("lead_id", "leads"),
        link("seller_id", "sellers"),
        sa.Column("raw_reply", sa.Text),
        sa.Column("intent", sa.Text, nullable=False),
        sa.Column("promise_date", sa.Date),
        sa.Column("dispute_reason", sa.Text),
        sa.Column(
            "parsed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_invoice_intents_invoice", "invoice_intents", ["invoice_id"])


def downgrade() -> None:
    op.drop_table("invoice_intents")
    op.drop_index("ix_invoices_seller", "invoices")
    op.create_index("ix_invoices_seller", "invoices", ["seller_id", "status"])
    op.drop_index("ix_quotes_seller_status", "quotes")
    op.drop_column("quotes", "valid_until")
