"""The rules every automatic message must pass. Checked at the moment of sending."""

import re
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CallConsent,
    DndSuppression,
    Followup,
    Invoice,
    Lead,
    Message,
    Quote,
    Seller,
    SellerSettings,
    UsageMonthly,
    WaTemplate,
)

IST = timezone(timedelta(hours=5, minutes=30))
OPTED_OUT = "whatsapp_stop"
MONTHLY_BUDGET = Decimal(500)
HOURLY_LIMIT = 100
TEMPLATE_WAIT = timedelta(hours=24)
# Rupees per message to an Indian number
PRICES = {"UTILITY": Decimal("0.115"), "MARKETING": Decimal("0.8631")}


# When each reminder is due, counted from the first reply
CHASES = {
    "chase_d1": timedelta(days=1),
    "chase_d3": timedelta(days=3),
    "chase_d7": timedelta(days=7),
}
# Counted from when the seller sent the quote
QUOTE_CHASES = {
    "quote_d2": timedelta(days=2),
    "quote_d4": timedelta(days=4),
    "quote_d7": timedelta(days=7),
    "quote_d14": timedelta(days=14),
}
# Days counted from the date the invoice is due
PAY_STEPS = {"pay_before_due": -1, "pay_on_due": 0, "pay_7d": 7, "pay_15d": 15}
VOICE_CALL = "voice_call"
CALL_AFTER = timedelta(hours=4)  # counted from the first message, if it stays unanswered
CALL_GIVE_UP = timedelta(days=3)
ENQUIRY_LASTS = timedelta(days=7)  # TRAI: an enquiry allows calls for seven days
CALL_HOURS = range(10, 19)  # Section 1. A call must also be over by then
CALL_LENGTH = timedelta(seconds=165)  # ringing plus the two-minute cap
CALLS_PER_DAY = 50
SAME_BUYER_GAP = timedelta(days=7)
NO_CALLS = "call_stop"  # said during a call; WhatsApp is not affected
REMINDERS = {*CHASES, *QUOTE_CHASES, *PAY_STEPS}
CHASE_GAP = timedelta(hours=12)
MANUAL_GAP = timedelta(hours=1)  # when the seller presses "send now"
# Reminders go out in these hours, Indian time. First replies go out at any hour
REMINDER_HOURS = range(9, 20)


class Block(NamedTuple):
    reason: str
    retry_in: timedelta | None = None  # None means give up


def price(category: str) -> Decimal:
    return PRICES.get(category, PRICES["MARKETING"])


def waited(followup: Followup) -> timedelta:
    """How long a message is overdue, however often it was put off."""
    # Payment reminders follow the calendar; their created_at is already the planned time
    planned = followup.created_at + (CHASES | QUOTE_CHASES).get(followup.kind, timedelta())
    return datetime.now(UTC) - planned


def answered(followup: Followup, lead: Lead, quote: Quote | None) -> bool:
    """Quotes usually go to buyers who have replied, so for those only a later reply counts.

    Every reply cancels payment reminders, but new ones may be planned after it.
    """
    if followup.kind in PAY_STEPS:
        return False
    if followup.kind in QUOTE_CHASES:
        return quote is None or quote.status != "sent"
    return lead.first_reply_at is not None


def now_in_india() -> datetime:
    return datetime.now(IST)


def until_reminder_hours() -> timedelta | None:
    """How long until reminders may be sent, or None if they may be sent now."""
    now = now_in_india()
    if now.hour in REMINDER_HOURS:
        return None
    opening = now.replace(hour=REMINDER_HOURS.start, minute=0, second=0, microsecond=0)
    return (opening if now < opening else opening + timedelta(days=1)) - now


def until_call_hours(now: datetime | None = None) -> timedelta | None:
    """How long until a buyer may be phoned, or None if now is fine."""
    now = now or now_in_india()
    opening = now.replace(hour=CALL_HOURS.start, minute=0, second=0, microsecond=0)
    if now < opening:
        return opening - now
    if now + CALL_LENGTH <= opening.replace(hour=CALL_HOURS.stop):
        return None
    return opening + timedelta(days=1) - now


def first_call_in() -> timedelta:
    """From the first message to the call, moved into calling hours."""
    return CALL_AFTER + (until_call_hours(now_in_india() + CALL_AFTER) or timedelta())


async def check_call(
    db: AsyncSession,
    followup: Followup,
    lead: Lead,
    seller: Seller,
    available: bool,
    most: Decimal,
) -> Block | None:
    """The rules for phoning a buyer. Call with the lead and seller rows locked.

    `most` is what the longest allowed call costs.
    """
    if seller.deletion_requested_at:
        return Block("account_closing")
    if lead.first_reply_at is not None:
        return Block("buyer_replied")
    if lead.status != "first_sent":
        known = {"spam": "lead_spam", "quote_sent": "quote_sent", "replied": "buyer_replied"}
        return Block(known.get(lead.status, "lead_closed"))
    if lead.tier not in ("hot", "warm"):
        return Block("lead_cold")
    if lead.automation_paused:
        return Block("lead_paused")
    settings = await db.get(SellerSettings, seller.id)
    if seller.plan == "paused" or (settings and settings.paused):
        return Block("seller_paused")
    if not (available and settings and settings.voice_enabled):
        return Block("voice_off")
    if not re.fullmatch(r"\+91([6-9]\d{9}|55501\d{5})", lead.buyer_phone or ""):
        return Block("not_an_indian_mobile")
    enquired_at = await db.scalar(
        select(CallConsent.enquired_at).where(CallConsent.lead_id == lead.id)
    )
    if enquired_at is None:
        return Block("no_written_enquiry")
    if datetime.now(UTC) - enquired_at > ENQUIRY_LASTS:
        return Block("call_too_late")
    listed = select(DndSuppression.id).where(  # any reason blocks calls
        DndSuppression.phone == lead.buyer_phone,
        or_(DndSuppression.seller_id == seller.id, DndSuppression.seller_id.is_(None)),
    )
    if await db.scalar(select(listed.exists())):
        return Block("on_dnd_list")
    calls = select(Followup.id).where(
        Followup.seller_id == seller.id,
        Followup.kind == VOICE_CALL,
        Followup.sent_at.is_not(None),
        Followup.id != followup.id,
    )
    same_buyer = calls.join(Lead, Lead.id == Followup.lead_id).where(
        or_(
            Followup.lead_id == lead.id,
            and_(
                Lead.buyer_phone == lead.buyer_phone,
                Followup.sent_at > func.now() - SAME_BUYER_GAP,
            ),
        )
    )
    if await db.scalar(select(same_buyer.exists())):
        return Block("already_called")
    if datetime.now(UTC) - followup.created_at > CALL_AFTER + CALL_GIVE_UP:
        return Block("call_too_late")
    now = now_in_india()
    wait = until_call_hours()
    if wait:
        return Block("quiet_hours", wait)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = await db.scalar(
        select(func.count()).select_from(calls.where(Followup.sent_at >= midnight).subquery())
    )
    if today >= CALLS_PER_DAY:
        tomorrow = midnight + timedelta(days=1, hours=CALL_HOURS.start)
        return Block("daily_call_limit", tomorrow - now)
    spent = await db.scalar(
        select(UsageMonthly.cost_rupees).where(
            UsageMonthly.seller_id == seller.id,
            UsageMonthly.month == this_month(),
            UsageMonthly.kind == "voice",
        )
    )
    if (spent or 0) + most > seller.voice_budget_rupees:
        return Block("voice_budget_hit")
    return None


def this_month() -> date:
    return datetime.now(IST).date().replace(day=1)


async def check_whatsapp(
    db: AsyncSession,
    followup: Followup,
    lead: Lead,
    seller: Seller,
    template: WaTemplate | None,
    quote: Quote | None,
    invoice: Invoice | None,
    connected: bool,
    manual: bool = False,
) -> Block | None:
    """Call with the lead and seller rows locked, so that two sends cannot both pass."""
    if seller.deletion_requested_at:
        return Block("account_closing")
    if quote and quote.status in ("won", "lost"):
        return Block("lead_closed")
    if answered(followup, lead, quote):
        return Block("buyer_replied")
    if lead.tier == "spam" or lead.status == "spam":
        return Block("lead_spam")
    if lead.status == "lost" or (lead.status == "won" and followup.kind not in PAY_STEPS):
        return Block("lead_closed")
    if followup.kind in PAY_STEPS:
        if invoice is None or invoice.status != "unpaid":
            return Block("invoice_paid" if invoice and invoice.status == "paid" else "disputed")
        # The texts say whether the due date is ahead or behind, and must be true
        is_late = now_in_india().date() > invoice.due_date
        if is_late and PAY_STEPS[followup.kind] <= 0:
            return Block("too_late")
        if not is_late and PAY_STEPS[followup.kind] > 0:
            return Block("not_due_yet", timedelta(days=1))
    if lead.automation_paused:
        return Block("lead_paused")
    settings = await db.get(SellerSettings, seller.id)
    if seller.plan == "paused" or (settings and settings.paused):
        return Block("seller_paused")
    if followup.kind in QUOTE_CHASES and settings and not settings.quote_chase_enabled:
        return Block("quote_chase_off")
    if followup.kind in PAY_STEPS and settings and not settings.payment_reminder_enabled:
        return Block("payment_reminders_off")
    # Prices are only known for India, and a landline cannot receive WhatsApp.
    # Numbers with 55501 belong to the demo data and reach nobody
    if not re.fullmatch(r"\+91([6-9]\d{9}|55501\d{5})", lead.buyer_phone or ""):
        return Block("not_an_indian_mobile")
    opted_out = select(DndSuppression.id).where(
        DndSuppression.phone == lead.buyer_phone,
        DndSuppression.reason == OPTED_OUT,
        or_(DndSuppression.seller_id == seller.id, DndSuppression.seller_id.is_(None)),
    )
    if await db.scalar(select(opted_out.exists())):
        return Block("buyer_opted_out")
    if not connected:
        return Block("whatsapp_not_connected")
    if template is None or template.status != "APPROVED":
        retry = timedelta(minutes=15) if waited(followup) < TEMPLATE_WAIT else None
        return Block("template_not_approved", retry)
    if followup.kind in REMINDERS:
        # After an outage several reminders can be due at once
        recent = select(Message.id).where(
            Message.lead_id == lead.id,
            Message.direction == "out",
            Message.channel == "whatsapp",
            Message.sent_at > func.now() - (MANUAL_GAP if manual else CHASE_GAP),
        )
        if await db.scalar(select(recent.exists())):
            return Block("too_soon", CHASE_GAP)
        wait = None if manual else until_reminder_hours()
        if wait:
            return Block("quiet_hours", wait)
    sent = await db.scalar(
        select(func.count())
        .select_from(Followup)
        .where(
            Followup.seller_id == seller.id,
            Followup.status.in_(("sending", "sent")),
            Followup.sent_at > func.now() - timedelta(hours=1),
            Followup.kind != VOICE_CALL,
        )
    )
    if sent >= HOURLY_LIMIT:
        return Block("hourly_limit", timedelta(minutes=10))
    spent = await db.scalar(
        select(UsageMonthly.cost_rupees).where(
            UsageMonthly.seller_id == seller.id,
            UsageMonthly.month == this_month(),
            UsageMonthly.kind == "whatsapp",
        )
    )
    if (spent or 0) + price(template.category) > MONTHLY_BUDGET:
        return Block("budget_hit")
    return None


async def add_usage(
    db: AsyncSession, seller_id: UUID, kind: str, month: date, units: int, cost: Decimal
) -> None:
    row = insert(UsageMonthly).values(
        seller_id=seller_id, month=month, kind=kind, units=units, cost_rupees=cost
    )
    await db.execute(
        row.on_conflict_do_update(
            index_elements=["seller_id", "month", "kind"],
            set_={
                "units": UsageMonthly.units + row.excluded.units,
                "cost_rupees": UsageMonthly.cost_rupees + row.excluded.cost_rupees,
            },
        )
    )
