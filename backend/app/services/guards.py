"""The rules every automatic message must pass. Checked at the moment of sending."""

import re
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    DndSuppression,
    Followup,
    Lead,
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


class Block(NamedTuple):
    reason: str
    retry_in: timedelta | None = None  # None means give up


def price(category: str) -> Decimal:
    return PRICES.get(category, PRICES["MARKETING"])


def this_month() -> date:
    return datetime.now(IST).date().replace(day=1)


async def check_whatsapp(
    db: AsyncSession,
    followup: Followup,
    lead: Lead,
    seller: Seller,
    template: WaTemplate | None,
    connected: bool,
) -> Block | None:
    """Call with the lead and seller rows locked, so that two sends cannot both pass."""
    if lead.first_reply_at:
        return Block("buyer_replied")
    if lead.tier == "spam" or lead.status == "spam":
        return Block("lead_spam")
    if lead.status in ("won", "lost"):
        return Block("lead_closed")
    if lead.automation_paused:
        return Block("lead_paused")
    settings = await db.get(SellerSettings, seller.id)
    if seller.plan == "paused" or (settings and settings.paused):
        return Block("seller_paused")
    # Prices are only known for India, and a landline cannot receive WhatsApp
    if not re.fullmatch(r"\+91[6-9]\d{9}", lead.buyer_phone or ""):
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
        waited = datetime.now(UTC) - followup.created_at
        retry = timedelta(minutes=15) if waited < TEMPLATE_WAIT else None
        return Block("template_not_approved", retry)
    sent = await db.scalar(
        select(func.count())
        .select_from(Followup)
        .where(
            Followup.seller_id == seller.id,
            Followup.status.in_(("sending", "sent")),
            Followup.sent_at > func.now() - timedelta(hours=1),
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
