"""The numbers for LeadLocker's owner: the /admin page and the weekly email."""

from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Invoice, Lead, Seller, UsageMonthly
from app.services.guards import IST, this_month
from app.services.invoices import was_recovered
from app.services.privacy import deletes_at

MONTHLY_PRICE = 1999  # rupees, for the first ten sellers
PAYING = ("starter", "growth")
# Each seller pays Meta for their own WhatsApp messages, so those are not our cost
OUR_COSTS = ("voice", "llm", "alert")
GONE_QUIET = timedelta(days=7)


class Row(NamedTuple):
    seller: Seller
    leads: int  # in the last 30 days
    last_lead: datetime | None
    cost: float  # rupees, this month
    recovered: int  # rupees, this month
    risk: str | None  # closing | not_seen | no_leads


def risk(seller: Seller, last_lead: datetime | None, now: datetime) -> str | None:
    """Why this seller may be about to leave. New sellers get a week to start."""
    if seller.deletion_requested_at:
        return "closing"
    if seller.created_at > now - GONE_QUIET:
        return None
    if seller.last_seen_at is None or seller.last_seen_at < now - GONE_QUIET:
        return "not_seen"
    if last_lead is None or last_lead < now - GONE_QUIET:
        return "no_leads"
    return None


async def sellers_overview(db: AsyncSession) -> list[Row]:
    """Those who may leave first, then the newest."""
    now = datetime.now(UTC)
    first = this_month()
    month = datetime(first.year, first.month, 1, tzinfo=IST)
    leads: dict[UUID, tuple] = {
        seller_id: (recent, last)
        for seller_id, recent, last in await db.execute(
            select(
                Lead.seller_id,
                func.count().filter(Lead.created_at > now - timedelta(days=30)),
                func.max(Lead.created_at),
            ).group_by(Lead.seller_id)
        )
    }
    spent = await db.execute(
        select(UsageMonthly.seller_id, func.sum(UsageMonthly.cost_rupees))
        .where(UsageMonthly.month == first, UsageMonthly.kind.in_(OUR_COSTS))
        .group_by(UsageMonthly.seller_id)
    )
    costs = {seller_id: amount for seller_id, amount in spent}
    paid = await db.execute(
        select(Invoice.seller_id, func.sum(Invoice.amount))
        .where(Invoice.paid_at >= month, was_recovered())
        .group_by(Invoice.seller_id)
    )
    recovered = {seller_id: amount for seller_id, amount in paid}
    rows = []
    for seller in await db.scalars(select(Seller).order_by(Seller.created_at.desc())):
        recent, last = leads.get(seller.id, (0, None))
        rows.append(
            Row(
                seller,
                recent,
                last,
                round(float(costs.get(seller.id, 0)), 2),
                int(recovered.get(seller.id, 0)),
                risk(seller, last, now),
            )
        )
    return sorted(rows, key=lambda row: row.risk is None)


def totals(rows: list[Row]) -> dict:
    paying = sum(row.seller.plan in PAYING for row in rows)
    return {
        "sellers": len(rows),
        "paying": paying,
        "mrr": paying * MONTHLY_PRICE,
        "cost": round(sum(row.cost for row in rows), 2),
        "recovered": sum(row.recovered for row in rows),
        "at_risk": sum(row.risk is not None for row in rows),
    }


RISKS = {
    "closing": "asked to delete the account",
    "not_seen": "has not opened LeadLocker for a week",
    "no_leads": "has had no leads for a week",
}


def rupees(amount: float) -> str:
    return f"₹{amount:,.0f}"


async def weekly_report(db: AsyncSession, page: str) -> str:
    rows = await sellers_overview(db)
    all_of_them = totals(rows)
    week = datetime.now(UTC) - timedelta(days=7)
    leads, contacted, replied = (
        await db.execute(
            select(
                func.count().filter(Lead.created_at > week),
                func.count().filter(Lead.first_contacted_at > week),
                func.count().filter(Lead.first_reply_at > week),
            )
        )
    ).one()
    back = await db.scalar(
        select(func.coalesce(func.sum(Invoice.amount), 0)).where(
            Invoice.paid_at > week, was_recovered()
        )
    )
    new = sum(row.seller.created_at > week for row in rows)
    lines = [
        "The last 7 days",
        f"New sellers: {new}",
        f"Leads received: {leads}",
        f"Leads contacted: {contacted}",
        f"Buyers who replied: {replied}",
        f"Recovered for sellers: {rupees(back)}",
        "",
        "Now",
        f"Sellers: {all_of_them['sellers']}, paying: {all_of_them['paying']}",
        f"Monthly income: {rupees(all_of_them['mrr'])}",
        f"Our cost this month: {rupees(all_of_them['cost'])}",
    ]
    worried = [row for row in rows if row.risk]
    if worried:
        lines += ["", "Call these sellers, they may leave:"]
        for seller, *_, why in worried[:20]:
            line = f"- {seller.company_name}, {seller.phone}: {RISKS[why]}"
            if at := deletes_at(seller):
                line += f" (on {at.astimezone(IST):%d %b %Y})"
            lines.append(line)
        if len(worried) > 20:
            lines.append(f"and {len(worried) - 20} more")
    return "\n".join([*lines, "", page])


async def sellers_without_leads(db: AsyncSession) -> list[tuple[Seller, datetime | None]]:
    """No lead in the last 24 hours, though there were some in the week before, or none at all
    in the first week. After a week they count as being at risk instead."""
    now = datetime.now(UTC)
    day, week = now - timedelta(days=1), now - timedelta(days=8)
    last = func.max(Lead.created_at)
    found = await db.execute(
        select(Seller, last)
        .outerjoin(Lead, Lead.seller_id == Seller.id)
        .where(Seller.deletion_requested_at.is_(None), Seller.created_at < day)
        .group_by(Seller.id)
        .having(func.coalesce(last, Seller.created_at).between(week, day))
        .order_by(Seller.created_at)
    )
    return [(seller, at) for seller, at in found]


def no_leads_text(sellers: list[tuple[Seller, datetime | None]]) -> str:
    lines = ["These sellers got no leads in the last 24 hours:", ""]
    for seller, at in sellers:
        when = f"last lead on {at.astimezone(IST):%d %b, %H:%M}" if at else "never got a lead"
        lines.append(f"- {seller.company_name}, {seller.phone}, {seller.email}: {when}")
    return "\n".join([*lines, "", "Their IndiaMART connection may need help."])
