import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

Id = Annotated[uuid.UUID, mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))]
SellerId = Annotated[uuid.UUID, mapped_column(ForeignKey("sellers.id", ondelete="CASCADE"))]
LeadId = Annotated[uuid.UUID, mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))]
Str = Annotated[str, mapped_column(Text)]
Time = Annotated[datetime, mapped_column(DateTime(timezone=True))]
CreatedAt = Annotated[datetime, mapped_column(DateTime(timezone=True), server_default=func.now())]
Off = Annotated[bool, mapped_column(server_default=text("false"))]
On = Annotated[bool, mapped_column(server_default=text("true"))]


class Seller(Base):
    __tablename__ = "sellers"
    __table_args__ = (UniqueConstraint("wa_phone_id", name="uq_sellers_wa_phone_id"),)

    id: Mapped[Id]
    email: Mapped[Str] = mapped_column(unique=True)
    password_hash: Mapped[Str]
    company_name: Mapped[Str]
    owner_name: Mapped[Str | None]
    phone: Mapped[Str]
    city: Mapped[Str]
    category: Mapped[Str]
    plan: Mapped[Str] = mapped_column(server_default="trial")  # trial | starter | growth
    indiamart_webhook_secret: Mapped[Str] = mapped_column(unique=True)
    wa_phone_id: Mapped[Str | None]  # unique: it decides whose buyer is writing
    wa_token: Mapped[Str | None]  # encrypted
    wa_waba_id: Mapped[Str | None]  # encrypted
    wa_number: Mapped[Str | None]
    catalogue_text: Mapped[Str | None]
    # State names as IndiaMART writes them. Empty means everywhere
    delivery_states: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    min_order_value: Mapped[int | None]
    # Budget use is tracked in UsageMonthly; the *_used columns are not read
    voice_budget_rupees: Mapped[int] = mapped_column(server_default="300")
    voice_budget_used: Mapped[int] = mapped_column(server_default="0")
    llm_budget_rupees: Mapped[int] = mapped_column(server_default="200")
    llm_budget_used: Mapped[int] = mapped_column(server_default="0")
    onboarding_step: Mapped[Str] = mapped_column(server_default="im")  # im | wa | catalogue | done
    created_at: Mapped[CreatedAt]
    last_seen_at: Mapped[Time | None]  # to the hour
    # Nothing is sent from then on; deleted 30 days later. See services/privacy.py
    deletion_requested_at: Mapped[Time | None]


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        UniqueConstraint("seller_id", "im_lead_id", name="uq_leads_seller_im_lead"),
        Index("ix_leads_seller_created", "seller_id", "created_at"),
        Index("ix_leads_seller_phone", "seller_id", "buyer_phone"),
    )

    id: Mapped[Id]
    seller_id: Mapped[SellerId]
    im_lead_id: Mapped[Str]
    buyer_name: Mapped[Str | None]
    buyer_phone: Mapped[Str | None]
    buyer_email: Mapped[Str | None]
    buyer_city: Mapped[Str | None]
    buyer_state: Mapped[Str | None]
    # W enquiry | B bought lead | P phone call | BIZ catalogue view | WA WhatsApp enquiry
    query_type: Mapped[Str | None]
    requirement_text: Mapped[Str | None]
    product_asked: Mapped[Str | None]
    quantity_text: Mapped[Str | None]
    # new | scored | first_sent | replied | qualified | quote_sent | negotiating | won | lost | spam
    status: Mapped[Str] = mapped_column(server_default="new")
    score: Mapped[int | None]
    tier: Mapped[Str | None]  # hot | warm | cold | spam
    score_reason: Mapped[Str | None]
    is_repeat: Mapped[Off]
    automation_paused: Mapped[Off]
    first_contacted_at: Mapped[Time | None]
    first_reply_at: Mapped[Time | None]
    created_at: Mapped[CreatedAt]


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_lead_sent", "lead_id", "sent_at"),)

    id: Mapped[Id]
    lead_id: Mapped[LeadId]
    seller_id: Mapped[SellerId]
    direction: Mapped[Str]  # out | in
    channel: Mapped[Str]  # whatsapp; old rows may say voice
    template_name: Mapped[Str | None]
    body: Mapped[Str | None]
    media_url: Mapped[Str | None]
    wa_message_id: Mapped[Str | None] = mapped_column(unique=True)
    # Not used any more: calls have their own table
    call_duration_seconds: Mapped[int | None]
    call_outcome: Mapped[Str | None]  # answered | no_answer | busy | failed
    call_transcript: Mapped[Str | None]
    sent_at: Mapped[CreatedAt]


class Quote(Base):
    """A quote the seller has sent. A lead has one current quote; older ones are "replaced"."""

    __tablename__ = "quotes"
    __table_args__ = (
        Index("ix_quotes_seller_sent", "seller_id", "sent_at"),
        Index("ix_quotes_seller_status", "seller_id", "status"),
        Index("ix_quotes_lead", "lead_id"),
    )

    id: Mapped[Id]
    lead_id: Mapped[LeadId]
    seller_id: Mapped[SellerId]
    quote_number: Mapped[Str | None]
    amount: Mapped[int | None]  # rupees; unknown if the PDF did not say it clearly
    pdf_url: Mapped[Str | None]  # path inside the uploads folder
    status: Mapped[Str] = mapped_column(server_default="sent")
    # sent | replied | negotiating | won | lost
    sent_at: Mapped[CreatedAt]
    won_at: Mapped[Time | None]
    valid_until: Mapped[date | None]
    # price | no_answer | bought_elsewhere | not_serious | other | buyer_opted_out | replaced
    lost_reason: Mapped[Str | None]


class Invoice(Base):
    """Money a buyer owes the seller."""

    __tablename__ = "invoices"
    __table_args__ = (
        Index("ix_invoices_seller", "seller_id", "status", "due_date"),
        Index("ix_invoices_lead", "lead_id"),
    )

    id: Mapped[Id]
    quote_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("quotes.id", ondelete="SET NULL"))
    lead_id: Mapped[LeadId]
    seller_id: Mapped[SellerId]
    invoice_number: Mapped[Str]
    amount: Mapped[int]  # rupees
    due_date: Mapped[date]
    status: Mapped[Str] = mapped_column(server_default="unpaid")  # unpaid | paid | disputed
    paid_at: Mapped[Time | None]
    paid_amount: Mapped[int | None]
    payment_link: Mapped[Str | None]
    created_at: Mapped[CreatedAt]


class InvoiceIntent(Base):
    """What a buyer answered about an invoice, and how it was understood."""

    __tablename__ = "invoice_intents"
    __table_args__ = (Index("ix_invoice_intents_invoice", "invoice_id"),)

    id: Mapped[Id]
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    lead_id: Mapped[LeadId]
    seller_id: Mapped[SellerId]
    raw_reply: Mapped[Str | None]
    intent: Mapped[Str]  # promise_date | dispute | paid | unknown
    promise_date: Mapped[date | None]
    dispute_reason: Mapped[Str | None]  # the buyer's own words
    parsed_at: Mapped[CreatedAt]


class Followup(Base):
    __tablename__ = "followups"
    __table_args__ = (
        Index("ix_followups_quote", "quote_id"),
        Index("ix_followups_seller_sent", "seller_id", "sent_at"),
        Index("ix_followups_due", "due_at", postgresql_where=text("status = 'scheduled'")),
        Index(
            "uq_followups_active",
            "lead_id",
            "kind",
            unique=True,
            postgresql_where=text("status = 'scheduled' AND invoice_id IS NULL"),
        ),
        Index(
            "uq_followups_active_invoice",
            "invoice_id",
            "kind",
            unique=True,
            postgresql_where=text("status = 'scheduled' AND invoice_id IS NOT NULL"),
        ),
        Index("ix_followups_invoice", "invoice_id"),
    )

    id: Mapped[Id]
    lead_id: Mapped[LeadId]
    seller_id: Mapped[SellerId]
    quote_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("quotes.id", ondelete="CASCADE"))
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE")
    )
    kind: Mapped[Str]
    due_at: Mapped[Time]
    # scheduled | sending | sent | cancelled | failed
    status: Mapped[Str] = mapped_column(server_default="scheduled")
    sent_at: Mapped[Time | None]
    cancelled_reason: Mapped[Str | None]  # see services/guards.py
    created_at: Mapped[CreatedAt]


class Call(Base):
    """An AI call. The unique lead makes a second attempt impossible (Section 1)."""

    __tablename__ = "calls"
    __table_args__ = (
        UniqueConstraint("lead_id", name="uq_calls_lead"),
        Index("ix_calls_seller_started", "seller_id", "started_at"),
    )

    id: Mapped[Id]
    lead_id: Mapped[LeadId]
    seller_id: Mapped[SellerId]
    followup_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("followups.id", ondelete="SET NULL")
    )
    provider: Mapped[Str]  # "mock" means simulated: nobody was phoned
    provider_call_id: Mapped[Str | None]
    # dialing | completed | capped (stopped after two minutes) | no_answer | busy | failed
    status: Mapped[Str] = mapped_column(server_default="dialing")
    # qualified | unclear | not_interested | no_calls. Empty if the buyer said nothing
    outcome: Mapped[Str | None]
    started_at: Mapped[CreatedAt]
    seconds: Mapped[int] = mapped_column(server_default="0")
    # While dialing, what the longest allowed call would cost
    cost_rupees: Mapped[Decimal] = mapped_column(Numeric(8, 4), server_default="0")
    answers: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    turns: Mapped[list[list[str]]] = mapped_column(JSONB, server_default="[]")  # [speaker, text]

    @property
    def simulated(self) -> bool:
        return self.provider == "mock"


class CallConsent(Base):
    """The written enquiry that allows a call. Kept as proof; no phone number in here."""

    __tablename__ = "call_consents"
    __table_args__ = (
        UniqueConstraint("lead_id", name="uq_call_consents_lead"),
        Index("ix_call_consents_seller", "seller_id", "enquired_at"),
    )

    id: Mapped[Id]
    lead_id: Mapped[LeadId]
    seller_id: Mapped[SellerId]
    source: Mapped[Str]  # indiamart
    enquiry_id: Mapped[Str]  # IndiaMART's number for the enquiry
    query_type: Mapped[Str]
    enquired_at: Mapped[Time]
    created_at: Mapped[CreatedAt]


class SellerSettings(Base):
    __tablename__ = "seller_settings"

    seller_id: Mapped[SellerId] = mapped_column(primary_key=True)
    voice_enabled: Mapped[Off]
    quote_chase_enabled: Mapped[On]
    payment_reminder_enabled: Mapped[On]
    paused: Mapped[Off]


class AuthToken(Base):
    """One-time sign-in links. Only a hash is stored."""

    __tablename__ = "auth_tokens"

    token_hash: Mapped[Str] = mapped_column(primary_key=True)
    seller_id: Mapped[SellerId] = mapped_column(index=True)
    expires_at: Mapped[Time]
    used_at: Mapped[Time | None]
    created_at: Mapped[CreatedAt]


class UsageMonthly(Base):
    __tablename__ = "usage_monthly"

    seller_id: Mapped[SellerId] = mapped_column(primary_key=True)
    month: Mapped[date] = mapped_column(primary_key=True)
    kind: Mapped[Str] = mapped_column(primary_key=True)  # whatsapp | voice | llm
    units: Mapped[Decimal] = mapped_column(Numeric(14, 2), server_default="0")
    cost_rupees: Mapped[Decimal] = mapped_column(Numeric(12, 4), server_default="0")


class WebhookInbox(Base):
    """Incoming leads exactly as received, saved before anything else can fail."""

    __tablename__ = "webhook_inbox"
    __table_args__ = (
        Index("ix_webhook_inbox_seller", "seller_id", "received_at"),
        Index(
            "ix_webhook_inbox_waiting", "received_at", postgresql_where=text("processed_at IS NULL")
        ),
    )

    id: Mapped[Id]
    seller_id: Mapped[SellerId]
    raw: Mapped[Str]
    received_at: Mapped[CreatedAt]
    processed_at: Mapped[Time | None]
    error: Mapped[Str | None]


class Event(Base):
    """Audit trail. Never put names, phone numbers, emails or message text in the payload."""

    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_seller_created", "seller_id", "created_at"),
        Index("ix_events_lead", "lead_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    seller_id: Mapped[uuid.UUID | None]
    lead_id: Mapped[uuid.UUID | None]
    type: Mapped[Str]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    created_at: Mapped[CreatedAt]


class WaTemplate(Base):
    """What Meta decided about each of the seller's message templates."""

    __tablename__ = "wa_templates"
    __table_args__ = (Index("ix_wa_templates_meta_id", "meta_id"),)

    seller_id: Mapped[SellerId] = mapped_column(primary_key=True)
    name: Mapped[Str] = mapped_column(primary_key=True)
    language: Mapped[Str]
    meta_id: Mapped[Str]
    status: Mapped[Str]
    category: Mapped[Str]
    updated_at: Mapped[CreatedAt]


class DndSuppression(Base):
    """People who must not be contacted. Any reason blocks calls; "whatsapp_stop" blocks both.

    Without a seller, the row applies to every seller.
    """

    __tablename__ = "dnd_suppression"
    __table_args__ = (
        UniqueConstraint(
            "phone",
            "seller_id",
            name="uq_dnd_suppression_phone_seller",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    phone: Mapped[Str]
    seller_id: Mapped[SellerId | None]
    reason: Mapped[Str]
    added_at: Mapped[CreatedAt]
