"""Invoices, and the payment reminders that belong to them."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

SCHEDULED = "status = 'scheduled'"


def upgrade() -> None:
    def link(name: str, table: str, nullable: bool, ondelete: str) -> sa.Column:
        key = sa.ForeignKey(f"{table}.id", ondelete=ondelete)
        return sa.Column(name, UUID(as_uuid=True), key, nullable=nullable)

    time = sa.DateTime(timezone=True)
    op.create_table(
        "invoices",
        sa.Column(
            "id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
        ),
        link("quote_id", "quotes", True, "SET NULL"),
        link("lead_id", "leads", False, "CASCADE"),
        link("seller_id", "sellers", False, "CASCADE"),
        sa.Column("invoice_number", sa.Text, nullable=False),
        sa.Column("amount", sa.Integer, nullable=False),
        sa.Column("due_date", sa.Date, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="unpaid"),
        sa.Column("paid_at", time),
        sa.Column("paid_amount", sa.Integer),
        sa.Column("payment_link", sa.Text),
        sa.Column("created_at", time, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_invoices_seller", "invoices", ["seller_id", "status"])
    op.create_index("ix_invoices_lead", "invoices", ["lead_id"])
    op.add_column("followups", link("invoice_id", "invoices", True, "CASCADE"))
    op.create_index("ix_followups_invoice", "followups", ["invoice_id"])
    # One lead can have several invoices, each with its own reminders
    op.drop_index("uq_followups_active", "followups")
    op.create_index(
        "uq_followups_active",
        "followups",
        ["lead_id", "kind"],
        unique=True,
        postgresql_where=sa.text(f"{SCHEDULED} AND invoice_id IS NULL"),
    )
    op.create_index(
        "uq_followups_active_invoice",
        "followups",
        ["invoice_id", "kind"],
        unique=True,
        postgresql_where=sa.text(f"{SCHEDULED} AND invoice_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM followups WHERE invoice_id IS NOT NULL")
    op.drop_index("uq_followups_active_invoice", "followups")
    op.drop_index("uq_followups_active", "followups")
    op.drop_column("followups", "invoice_id")
    op.create_index(
        "uq_followups_active",
        "followups",
        ["lead_id", "kind"],
        unique=True,
        postgresql_where=sa.text(SCHEDULED),
    )
    op.drop_table("invoices")
