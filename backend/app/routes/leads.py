"""The dashboard: numbers, the lead list, one lead, and what a seller can do with it."""

import re
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, computed_field
from sqlalchemy import func, or_, select

from app.deps import CurrentSeller, Db
from app.models import Call, Event, Followup, Invoice, Lead, Message, Quote
from app.services import guards
from app.services.guards import IST, VOICE_CALL, this_month
from app.services.invoices import money, suggest_invoice, was_recovered
from app.services.lead_scoring import CATALOGUE_VIEW
from app.services.outbound import cancel_followups, deliver, lock_lead
from app.services.quotes import REPLACED, close_quotes, reopen_quote, was_answered, win_quote
from app.services.today import CLOSED, HANDLED, UNTOUCHED

router = APIRouter()
PAGE_SIZE = 25  # short enough to scroll through on a phone
QUICK = timedelta(minutes=5)
UNDO_WITHIN = timedelta(minutes=10)


class LeadRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    buyer_name: str | None
    buyer_phone: str | None
    buyer_city: str | None
    product_asked: str | None
    requirement_text: str | None
    status: str
    score: int | None
    tier: str | None
    score_reason: str | None
    is_repeat: bool
    query_type: str | None
    first_contacted_at: datetime | None
    created_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    direction: str
    channel: str
    body: str | None
    media_url: str | None = Field(exclude=True)
    sent_at: datetime

    @computed_field
    def has_pdf(self) -> bool:
        return self.media_url is not None


class CallOut(BaseModel):
    """`simulated` means that nobody was phoned."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    outcome: str | None
    started_at: datetime
    seconds: int
    answers: dict[str, str]
    simulated: bool


class FollowupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    invoice_id: UUID | None
    kind: str
    status: str
    due_at: datetime
    sent_at: datetime | None
    cancelled_reason: str | None


class QuoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    quote_number: str | None
    amount: int | None
    status: str
    lost_reason: str | None
    sent_at: datetime
    valid_until: date | None
    pdf_url: str | None = Field(exclude=True)

    @computed_field
    def has_pdf(self) -> bool:
        return self.pdf_url is not None


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invoice_number: str
    amount: int
    due_date: date
    status: str
    paid_at: datetime | None
    payment_link: str | None
    recovered: bool = False  # paid after a reminder from us


class LeadBrief(BaseModel):
    """What the quote and payment pages show about the buyer."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    buyer_name: str | None
    buyer_phone: str | None
    buyer_city: str | None
    product_asked: str | None
    status: str


def near(day: date) -> date:
    """Catches a wrong year."""
    if abs(day - guards.now_in_india().date()) > timedelta(days=366):
        raise ValueError("too far away")
    return day


async def followups_of(db: Db, where) -> list[FollowupOut]:
    found = await db.scalars(select(Followup).where(where).order_by(Followup.due_at))
    return [FollowupOut.model_validate(f) for f in found]


async def thread_of(db: Db, lead_id: UUID) -> list[MessageOut]:
    found = await db.scalars(
        select(Message)
        .where(Message.lead_id == lead_id, Message.channel == "whatsapp")
        .order_by(Message.sent_at)
    )
    return [MessageOut.model_validate(m) for m in found]


class LeadDetail(LeadRow):
    buyer_email: str | None
    buyer_state: str | None
    quantity_text: str | None
    automation_paused: bool
    first_reply_at: datetime | None
    can_send: bool
    messages: list[MessageOut]
    call: CallOut | None  # there is never more than one
    suggested_invoice: dict | None  # for the won quote
    followups: list[FollowupOut]
    quotes: list[QuoteOut]
    invoices: list[InvoiceOut]


@router.get("/dashboard")
async def dashboard(seller: CurrentSeller, db: Db) -> dict:
    first = this_month()
    month = datetime(first.year, first.month, 1, tzinfo=IST)
    new = Lead.created_at >= month
    row = (
        await db.execute(
            select(
                func.count().label("total"),
                func.count().filter(new).label("received"),
                func.count()
                .filter(new, Lead.first_contacted_at <= Lead.created_at + QUICK)
                .label("touched_quickly"),
                func.count().filter(Lead.first_reply_at >= month).label("replies"),
                func.count().filter(UNTOUCHED).label("untouched"),
            ).where(Lead.seller_id == seller.id)
        )
    ).one()
    chased = select(Followup.id).where(Followup.quote_id == Quote.id, Followup.status == "sent")
    quotes = (
        await db.execute(
            select(
                func.count().label("sent"),
                func.count().filter(chased.exists()).label("chased"),
                func.count().filter(was_answered()).label("replied"),
                func.count().filter(Quote.status == "won").label("won"),
            ).where(
                Quote.seller_id == seller.id,
                Quote.sent_at >= month,
                Quote.lost_reason.is_distinct_from(REPLACED),
            )
        )
    ).one()
    calls = (
        await db.execute(
            select(
                func.count().label("placed"),
                func.count().filter(Call.outcome == "qualified").label("qualified"),
            ).where(Call.seller_id == seller.id, Call.started_at >= month)
        )
    ).one()
    return dict(row._mapping) | {
        "calls": dict(calls._mapping),
        "quotes": dict(quotes._mapping),
        "money": await money(db, seller.id, month),
    }


def matches(text: str, *more):
    """What a seller types to find a buyer: a name, a place, a product or part of a number.
    `more` are other columns to look in, such as the invoice number."""
    found = [
        column.icontains(text, autoescape=True)
        for column in (Lead.buyer_name, Lead.buyer_city, Lead.product_asked, *more)
    ]
    # However it is written: +91 98250 12345, 098250-12345 or only the last digits
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 3 and not re.search(r"[^\d\s()+-]", text):
        if len(digits) > 10:
            digits = digits[-10:]
        found.append(Lead.buyer_phone.contains(digits.lstrip("0") or digits))
    return or_(*found)


@router.get("/leads")
async def list_leads(
    seller: CurrentSeller,
    db: Db,
    untouched: bool = False,
    sort: Literal["score", "newest"] = "score",
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> dict:
    where = [Lead.seller_id == seller.id, *([UNTOUCHED] if untouched else [])]
    if q.strip():
        where.append(matches(q.strip()))
    newest = (Lead.created_at.desc(), Lead.id)
    order = (
        newest
        if sort == "newest"
        else (
            Lead.status.in_(CLOSED),  # nothing left to do there, so these come last
            Lead.score.desc().nulls_last(),
            *newest,
        )
    )
    leads = await db.scalars(
        select(Lead).where(*where).order_by(*order).limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE)
    )
    total = await db.scalar(select(func.count()).select_from(Lead).where(*where))
    rows = [LeadRow.model_validate(lead) for lead in leads]
    for row in rows:  # the list shows only the start of long texts
        row.requirement_text = row.requirement_text and row.requirement_text[:200]
    return {"leads": rows, "total": total, "pages": max(1, -(-total // PAGE_SIZE))}


async def own_lead(lead_id: UUID, seller: CurrentSeller, db: Db) -> Lead:
    """Locked, so that a click cannot overlap with a message being sent."""
    lead = await lock_lead(db, lead_id)
    if lead is None or lead.seller_id != seller.id:
        raise HTTPException(404, "no_such_lead")
    return lead


OwnLead = Annotated[Lead, Depends(own_lead)]


def may_get_first_reply(lead: Lead) -> bool:
    return (
        lead.first_reply_at is None
        and lead.status in ("new", "scored", "first_sent")
        and lead.query_type != CATALOGUE_VIEW
    )


@router.get("/leads/{lead_id}")
async def lead_detail(lead_id: UUID, seller: CurrentSeller, db: Db) -> LeadDetail:
    lead = await db.get(Lead, lead_id)
    if lead is None or lead.seller_id != seller.id:
        raise HTTPException(404, "no_such_lead")
    call = await db.scalar(select(Call).where(Call.lead_id == lead.id))
    followups = await db.scalars(
        select(Followup).where(Followup.lead_id == lead.id).order_by(Followup.due_at)
    )
    followups = followups.all()
    first_reply_started = any(
        f.kind == "first_reply" and f.status in ("sending", "sent") for f in followups
    )
    waiting = any(
        f.status == "scheduled" and not f.invoice_id and f.kind != VOICE_CALL for f in followups
    )
    quotes = await db.scalars(
        select(Quote).where(Quote.lead_id == lead.id).order_by(Quote.sent_at.desc())
    )
    quotes = quotes.all()
    invoices = await db.execute(
        select(Invoice, was_recovered())
        .where(Invoice.lead_id == lead.id)
        .order_by(Invoice.created_at.desc())
    )
    won_quote = next((q for q in quotes if q.status == "won"), None)
    row = {name: getattr(lead, name) for name in LeadDetail.model_fields if hasattr(lead, name)}
    return LeadDetail(
        **row,
        can_send=waiting or (may_get_first_reply(lead) and not first_reply_started),
        messages=await thread_of(db, lead.id),
        call=call and CallOut.model_validate(call),
        followups=[FollowupOut.model_validate(f) for f in followups],
        quotes=[QuoteOut.model_validate(q) for q in quotes],
        invoices=[invoice_out(i, recovered) for i, recovered in invoices],
        suggested_invoice=await suggest_invoice(db, won_quote) if won_quote else None,
    )


def invoice_out(invoice: Invoice, recovered: bool | None) -> InvoiceOut:
    return InvoiceOut.model_validate(invoice).model_copy(update={"recovered": bool(recovered)})


def log(db: Db, lead: Lead, event: str, **payload) -> None:
    db.add(Event(seller_id=lead.seller_id, lead_id=lead.id, type=event, payload=payload))


class ContactedIn(BaseModel):
    via: Literal["call", "whatsapp", "other"]


@router.post("/leads/{lead_id}/contacted", status_code=204)
async def contacted(data: ContactedIn, lead: OwnLead, db: Db) -> None:
    """The seller tapped Call, WhatsApp or Done, so the lead is off the Today list."""
    lead.first_contacted_at = lead.first_contacted_at or func.now()
    if lead.status in ("new", "scored"):
        lead.status = "first_sent"
    log(db, lead, "seller_contacted", via=data.via)
    await db.commit()


@router.post("/leads/{lead_id}/not-done", status_code=204)
async def not_done(lead: OwnLead, db: Db) -> None:
    """Undo for the Done button. Calls and WhatsApp messages did happen, so those stay."""
    done = await db.scalar(
        select(Event)
        .where(
            Event.lead_id == lead.id,
            Event.type == "seller_contacted",
            Event.payload["via"].astext == "other",
            Event.created_at > func.now() - UNDO_WITHIN,
        )
        .order_by(Event.id.desc())
        .limit(1)
    )
    if done is None:
        raise HTTPException(409, "nothing_to_undo")
    # Stays in the log under another name, so nothing counts it as contact any more
    done.type = "seller_contact_undone"
    if lead.first_contacted_at == done.created_at:  # both are the time of that tap
        messages = select(Message.sent_at.label("at")).where(
            Message.lead_id == lead.id, Message.direction == "out"
        )
        others = select(Event.created_at.label("at")).where(
            Event.lead_id == lead.id, Event.type.in_(HANDLED), Event.id != done.id
        )
        since = messages.union_all(others).subquery()
        lead.first_contacted_at = await db.scalar(select(func.min(since.c.at)))
        if lead.first_contacted_at is None and lead.status == "first_sent":
            lead.status = "new" if lead.score is None else "scored"
    await db.commit()


class PauseIn(BaseModel):
    paused: bool


@router.post("/leads/{lead_id}/pause", status_code=204)
async def pause(data: PauseIn, lead: OwnLead, db: Db) -> None:
    lead.automation_paused = data.paused
    log(db, lead, "lead_paused" if data.paused else "lead_resumed")
    await db.commit()


async def win_lead(db: Db, lead: Lead) -> None:
    lead.status = "won"
    await win_quote(db, lead.id)
    await cancel_followups(db, [lead.id], "lead_closed", payments=False)
    log(db, lead, "lead_won")


@router.post("/leads/{lead_id}/won", status_code=204)
async def won(lead: OwnLead, db: Db) -> None:
    await win_lead(db, lead)
    await db.commit()


class LostIn(BaseModel):
    reason: Literal["price", "no_answer", "bought_elsewhere", "not_serious", "other"]


@router.post("/leads/{lead_id}/lost", status_code=204)
async def lost(data: LostIn, lead: OwnLead, db: Db) -> None:
    lead.status = "lost"
    await close_quotes(db, [lead.id], data.reason)
    await cancel_followups(db, [lead.id], "lead_closed")
    log(db, lead, "lead_lost", reason=data.reason)
    await db.commit()


@router.post("/leads/{lead_id}/reopen", status_code=204)
async def reopen(lead: OwnLead, db: Db) -> None:
    """Undo for won, lost and spam. Cancelled reminders stay cancelled."""
    if lead.status in CLOSED:
        await reopen_quote(db, lead.id)
        quoted = select(Quote.id).where(Quote.lead_id == lead.id, Quote.status == "sent")
        lead.status = (
            "quote_sent"
            if await db.scalar(select(quoted.exists()))
            else "replied"
            if lead.first_reply_at
            else "first_sent"
            if lead.first_contacted_at
            else "scored"
        )
        if lead.tier == "spam":
            lead.tier, lead.score = "warm", 45
        log(db, lead, "lead_reopened")
    await db.commit()


@router.post("/leads/{lead_id}/send")
async def send_now(lead: OwnLead, db: Db, request: Request) -> dict[str, str]:
    """Send the next message now. If the first reply never went out, send that."""
    followup = await db.scalar(
        select(Followup)
        .where(
            Followup.lead_id == lead.id,
            Followup.status == "scheduled",
            Followup.invoice_id.is_(None),  # these have their own button
            Followup.kind != VOICE_CALL,
        )
        .order_by(Followup.due_at)
        .limit(1)
    )
    if followup is None:
        if not may_get_first_reply(lead):
            raise HTTPException(409, "nothing_to_send")
        started = select(Followup.id).where(
            Followup.lead_id == lead.id,
            Followup.kind == "first_reply",
            Followup.status.in_(("sending", "sent")),
        )
        if await db.scalar(select(started.exists())):
            raise HTTPException(409, "nothing_to_send")
        followup = Followup(
            lead_id=lead.id, seller_id=lead.seller_id, kind="first_reply", due_at=func.now()
        )
        db.add(followup)
        await db.flush()
    followup_id = followup.id
    log(db, lead, "seller_sent_now", kind=followup.kind)
    await db.commit()
    state = request.app.state
    result = await deliver(state.sessionmaker, state.whatsapp, followup_id, manual=True)
    return {"outcome": result.outcome}
