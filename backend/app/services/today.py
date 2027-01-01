"""What the seller should do today: a short list, worked out from what has happened."""

from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Call,
    Event,
    Followup,
    Invoice,
    Lead,
    Message,
    Seller,
    SellerSettings,
    UsageMonthly,
    WaTemplate,
    WebhookInbox,
)
from app.services import guards
from app.services.outbound import CARD_MISSING

LOOK_BACK = timedelta(days=30)
ASK_AGAIN = timedelta(days=3)  # about a late payment, after the seller has contacted the buyer
QUIET = timedelta(days=3)  # no lead for this long usually means IndiaMART was disconnected
AT_MOST = 200

CLOSED = ("won", "lost", "spam")
UNTOUCHED = and_(
    Lead.first_contacted_at.is_(None), Lead.first_reply_at.is_(None), Lead.status.not_in(CLOSED)
)

OPENS = ("wa_received", "payment_reply", "call_ended")
HANDLED = (
    "seller_contacted",
    "seller_sent_now",
    "lead_won",
    "lead_lost",
    "quote_captured",
    "invoice_created",
)


class Task(NamedTuple):
    kind: str  # call_back | dispute | reply | check_payment | overdue | new_lead
    at: datetime
    lead: Lead
    invoice: Invoice | None = None


def rank(task: Task) -> tuple:
    hot = task.lead.tier == "hot"
    order = ["call_back", "dispute", "reply", "hot", "check_payment", "overdue", "new_lead"]
    kind = "hot" if task.kind == "new_lead" and hot else task.kind
    return order.index(kind), not hot, -task.at.timestamp()


class History:
    """What is still open after going through the events, oldest first."""

    def __init__(self) -> None:
        self.replies: dict[UUID, dict[int, datetime]] = {}
        self.calls: dict[UUID, datetime] = {}
        self.said_paid: dict[str, datetime] = {}
        self.disputed: dict[str, datetime] = {}
        self.handled: dict[UUID, datetime] = {}

    def add(self, event: Event) -> None:
        lead, data, at = event.lead_id, event.payload, event.created_at
        invoice = data.get("invoice_id")
        if event.type == "wa_received":
            if data.get("stop"):
                self.close(lead)
            else:
                self.replies.setdefault(lead, {})[event.id] = at
        elif event.type == "payment_reply":
            if data["intent"] == "other":
                return  # it stays an ordinary reply
            self.replies.get(lead, {}).pop(data["event_id"], None)
            open_now = {"paid": self.said_paid, "dispute": self.disputed}.get(data["intent"])
            if open_now is not None:
                open_now.update(dict.fromkeys(data["invoices"], at))
        elif event.type == "call_ended":
            if data.get("tell"):
                self.calls[lead] = at
        elif event.type in ("payment_confirmed", "invoice_reopened", "invoice_disputed"):
            self.said_paid.pop(invoice, None)
            if data.get("source") == "seller":  # they know; ask again in a few days
                self.disputed[invoice] = self.handled[lead] = at
        elif event.type == "payment_received" and data.get("source") == "seller":
            self.said_paid.pop(invoice, None)
        elif event.type in HANDLED:
            self.close(lead)
            self.handled[lead] = at

    def close(self, lead: UUID) -> None:
        self.replies.pop(lead, None)
        self.calls.pop(lead, None)


async def tasks_for(db: AsyncSession, seller_id: UUID) -> list[Task]:
    now = datetime.now(UTC)
    history = History()
    events = await db.scalars(
        select(Event)
        .where(
            Event.seller_id == seller_id,
            Event.lead_id.is_not(None),
            Event.created_at > now - LOOK_BACK,
            Event.type.in_(
                (
                    *OPENS,
                    *HANDLED,
                    "payment_confirmed",
                    "payment_received",
                    "invoice_reopened",
                    "invoice_disputed",
                )
            ),
        )
        .order_by(Event.id)
    )
    for event in events:
        history.add(event)

    found: list[Task] = []
    waiting = {lead: max(ids.values()) for lead, ids in history.replies.items() if ids}
    leads = await db.scalars(
        select(Lead).where(
            Lead.seller_id == seller_id,
            Lead.id.in_(waiting.keys() | history.calls.keys()),
            Lead.status.not_in(("lost", "spam")),
        )
    )
    for lead in leads:
        if lead.id in history.calls:
            found.append(Task("call_back", history.calls[lead.id], lead))
        else:
            found.append(Task("reply", waiting[lead.id], lead))

    today = guards.now_in_india().date()
    planned = select(Followup.id).where(
        Followup.invoice_id == Invoice.id, Followup.status.in_(("scheduled", "sending"))
    )
    owed = await db.execute(
        select(Invoice, Lead, planned.exists())
        .join(Lead, Lead.id == Invoice.lead_id)
        .where(Invoice.seller_id == seller_id)
        .order_by(Invoice.due_date)
    )
    for invoice, lead, has_reminder in owed:
        key = str(invoice.id)
        handled = history.handled.get(lead.id)
        if invoice.status == "paid":
            if key in history.said_paid:
                found.append(Task("check_payment", history.said_paid[key], lead, invoice))
        elif invoice.status == "disputed":
            at = history.disputed.get(key, invoice.created_at)
            if handled is None or handled < max(at, now - ASK_AGAIN):
                found.append(Task("dispute", at, lead, invoice))
        elif invoice.due_date < today and not has_reminder:
            if handled is None or handled < now - ASK_AGAIN:
                due = datetime.combine(invoice.due_date, datetime.min.time(), guards.IST)
                found.append(Task("overdue", due, lead, invoice))

    untouched = await db.scalars(
        select(Lead)
        .where(
            Lead.seller_id == seller_id,
            UNTOUCHED,
            Lead.created_at > now - LOOK_BACK,
        )
        .order_by(Lead.score.desc().nulls_last(), Lead.created_at.desc())
        .limit(AT_MOST)
    )
    found += [Task("new_lead", lead.created_at, lead) for lead in untouched]

    # One thing at a time for each lead; the next one shows once this is done
    first: dict[UUID, Task] = {}
    for task in sorted(found, key=rank):
        first.setdefault(task.lead.id, task)
    return list(first.values())


async def last_words(db: AsyncSession, tasks: list[Task]) -> dict[UUID, Message]:
    """The buyer's latest message, for the tasks about one."""
    ids = [t.lead.id for t in tasks if t.kind in ("reply", "dispute", "check_payment")]
    latest = await db.scalars(
        select(Message)
        .where(Message.lead_id.in_(ids), Message.direction == "in")
        .ext(distinct_on(Message.lead_id))
        .order_by(Message.lead_id, Message.sent_at.desc())
    )
    return {message.lead_id: message for message in latest}


async def calls_for(db: AsyncSession, tasks: list[Task]) -> dict[UUID, Call]:
    ids = [task.lead.id for task in tasks if task.kind == "call_back"]
    calls = await db.scalars(select(Call).where(Call.lead_id.in_(ids)))
    return {call.lead_id: call for call in calls}


async def card_state(db: AsyncSession, seller_id: UUID) -> str:
    """Meta only tells us by refusing a message. "unknown" until the first one was sent."""
    last = await db.scalar(
        select(Event)
        .where(
            Event.seller_id == seller_id,
            or_(
                Event.type == "wa_sent",
                and_(Event.type == "wa_failed", Event.payload["code"].astext == str(CARD_MISSING)),
            ),
        )
        .order_by(Event.id.desc())
        .limit(1)
    )
    if last is None:
        return "unknown"
    return "ok" if last.type == "wa_sent" else "needed"


async def problem(db: AsyncSession, redis: Redis, seller: Seller) -> str | None:
    """The first thing that stops LeadLocker from working. None if all is well."""

    async def any_of(query) -> bool:
        return bool(await db.scalar(select(query.exists())))

    leads = select(Lead.id).where(Lead.seller_id == seller.id)
    arrived = select(WebhookInbox.id).where(WebhookInbox.seller_id == seller.id)
    if not await any_of(leads) and not await any_of(arrived):
        return "indiamart"
    if seller.wa_token is None:
        return "whatsapp_setup" if seller.wa_number else "whatsapp"
    if await redis.exists(f"alerting:expired:{seller.id}"):
        return "whatsapp_expired"
    if await card_state(db, seller.id) == "needed":
        return "whatsapp_card"
    settings = await db.get(SellerSettings, seller.id)
    if settings and settings.paused:
        return "paused"
    usage = await db.get(UsageMonthly, (seller.id, guards.this_month(), "whatsapp"))
    if usage and usage.cost_rupees + guards.price("UTILITY") > guards.MONTHLY_BUDGET:
        return "budget"
    status = await db.scalar(
        select(WaTemplate.status).where(
            WaTemplate.seller_id == seller.id, WaTemplate.name == "first_reply"
        )
    )
    if status != "APPROVED":
        return "whatsapp_waiting" if status in (None, "PENDING", "IN_APPEAL") else "rejected"
    recent = leads.where(Lead.created_at > func.now() - QUIET)
    earlier = leads.where(Lead.created_at > func.now() - LOOK_BACK)
    if await any_of(earlier) and not await any_of(recent):
        return "indiamart_quiet"
    return None
