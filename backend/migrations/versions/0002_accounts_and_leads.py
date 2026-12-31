"""Sellers, leads, messages, follow-ups, settings, sign-in links and usage."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, UUID

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NOW = sa.text("now()")
TIME = sa.DateTime(timezone=True)


def new_id() -> sa.Column:
    return sa.Column(
        "id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def ref(table: str, **kwargs) -> sa.Column:
    return sa.Column(
        f"{table[:-1]}_id",
        UUID(as_uuid=True),
        sa.ForeignKey(f"{table}.id", ondelete="CASCADE"),
        nullable=False,
        **kwargs,
    )


def upgrade() -> None:
    op.create_table(
        "sellers",
        new_id(),
        sa.Column("email", sa.Text, nullable=False, unique=True),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("company_name", sa.Text, nullable=False),
        sa.Column("owner_name", sa.Text),
        sa.Column("phone", sa.Text, nullable=False),
        sa.Column("city", sa.Text, nullable=False),
        sa.Column("category", sa.Text, nullable=False),
        sa.Column("plan", sa.Text, nullable=False, server_default="trial"),
        sa.Column("indiamart_webhook_secret", sa.Text, nullable=False, unique=True),
        sa.Column("wa_phone_id", sa.Text),
        sa.Column("wa_token", sa.Text),
        sa.Column("wa_waba_id", sa.Text),
        sa.Column("wa_number", sa.Text),
        sa.Column("catalogue_text", sa.Text),
        sa.Column("delivery_states", ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("min_order_value", sa.Integer),
        sa.Column("voice_budget_rupees", sa.Integer, nullable=False, server_default="300"),
        sa.Column("voice_budget_used", sa.Integer, nullable=False, server_default="0"),
        sa.Column("llm_budget_rupees", sa.Integer, nullable=False, server_default="200"),
        sa.Column("llm_budget_used", sa.Integer, nullable=False, server_default="0"),
        sa.Column("onboarding_step", sa.Text, nullable=False, server_default="im"),
        sa.Column("created_at", TIME, nullable=False, server_default=NOW),
    )
    op.create_table(
        "leads",
        new_id(),
        ref("sellers"),
        sa.Column("im_lead_id", sa.Text, nullable=False),
        sa.Column("buyer_name", sa.Text),
        sa.Column("buyer_phone", sa.Text),
        sa.Column("buyer_email", sa.Text),
        sa.Column("buyer_city", sa.Text),
        sa.Column("requirement_text", sa.Text),
        sa.Column("product_asked", sa.Text),
        sa.Column("quantity_text", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="new"),
        sa.Column("score", sa.Integer),
        sa.Column("tier", sa.Text),
        sa.Column("score_reason", sa.Text),
        sa.Column("is_repeat", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("automation_paused", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("first_contacted_at", TIME),
        sa.Column("first_reply_at", TIME),
        sa.Column("created_at", TIME, nullable=False, server_default=NOW),
        sa.UniqueConstraint("seller_id", "im_lead_id", name="uq_leads_seller_im_lead"),
    )
    op.create_index("ix_leads_seller_created", "leads", ["seller_id", "created_at"])
    op.create_index("ix_leads_seller_phone", "leads", ["seller_id", "buyer_phone"])
    op.create_table(
        "messages",
        new_id(),
        ref("leads"),
        ref("sellers"),
        sa.Column("direction", sa.Text, nullable=False),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("template_name", sa.Text),
        sa.Column("body", sa.Text),
        sa.Column("media_url", sa.Text),
        sa.Column("wa_message_id", sa.Text, unique=True),
        sa.Column("call_duration_seconds", sa.Integer),
        sa.Column("call_outcome", sa.Text),
        sa.Column("call_transcript", sa.Text),
        sa.Column("sent_at", TIME, nullable=False, server_default=NOW),
    )
    op.create_index("ix_messages_lead_sent", "messages", ["lead_id", "sent_at"])
    op.create_table(
        "followups",
        new_id(),
        ref("leads"),
        ref("sellers"),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("due_at", TIME, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="scheduled"),
        sa.Column("sent_at", TIME),
        sa.Column("cancelled_reason", sa.Text),
        sa.Column("created_at", TIME, nullable=False, server_default=NOW),
    )
    scheduled = sa.text("status = 'scheduled'")
    op.create_index("ix_followups_due", "followups", ["due_at"], postgresql_where=scheduled)
    op.create_index(
        "uq_followups_active",
        "followups",
        ["lead_id", "kind"],
        unique=True,
        postgresql_where=scheduled,
    )
    op.create_table(
        "seller_settings",
        ref("sellers", primary_key=True),
        sa.Column("voice_enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("quote_chase_enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("payment_reminder_enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("paused", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "auth_tokens",
        sa.Column("token_hash", sa.Text, primary_key=True),
        ref("sellers", index=True),
        sa.Column("expires_at", TIME, nullable=False),
        sa.Column("used_at", TIME),
        sa.Column("created_at", TIME, nullable=False, server_default=NOW),
    )
    op.create_table(
        "usage_monthly",
        ref("sellers", primary_key=True),
        sa.Column("month", sa.Date, primary_key=True),
        sa.Column("kind", sa.Text, primary_key=True),
        sa.Column("units", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("cost_rupees", sa.Numeric(12, 4), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    for table in (
        "usage_monthly",
        "auth_tokens",
        "seller_settings",
        "followups",
        "messages",
        "leads",
        "sellers",
    ):
        op.drop_table(table)
