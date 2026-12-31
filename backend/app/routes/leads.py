"""The dashboard: numbers, the lead list, one lead, and what a seller can do with it."""

from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, select

from app.deps import CurrentSeller, Db
from app.models import Event, Followup, Lead, Message
from app.services.guards import IST, this_month
from app.services.inbound import cancel_followups
from app.services.lead_scoring import CATALOGUE_VIEW
from app.services.outbound import deliver, lock_lead

router = APIRouter()
PAGE_SIZE = 50
QUICK = timedelta(minutes=5)
CLOSED = ("won", "lost", "spam")

UNTOUCHED = and_(
    Lead.first_contacted_at.is_(None), Lead.first_reply_at.is_(None), Lead.status.not_in(CLOSED)
)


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
    call_duration_seconds: int | None
    call_outcome: str | None
    call_transcript: str | None
    sent_at: datetime


class FollowupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    status: str
    due_at: datetime
    cancelled_reason: str | None


class LeadDetail(LeadRow):
    buyer_email: str | None
    buyer_state: str | None
    quantity_text: str | None
    automation_paused: bool
    first_reply_at: datetime | None
    can_send: bool
    messages: list[MessageOut]
    followups: list[FollowupOut]


@router.get("/dashboard")
async def dashboard(seller: CurrentSeller, db: Db) -> dict[str, int]:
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
    return dict(row._mapping)


@router.get("/leads")
async def list_leads(
    seller: CurrentSeller,
    db: Db,
    untouched: bool = False,
    sort: Literal["score", "newest"] = "score",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> dict:
    where = [Lead.seller_id == seller.id, *([UNTOUCHED] if untouched else [])]
    newest = (Lead.created_at.desc(), Lead.id)
    order = newest if sort == "newest" else (Lead.score.desc().nulls_last(), *newest)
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


def can_send(lead: Lead) -> bool:
    return (
        lead.first_reply_at is None
        and lead.status not in CLOSED
        and lead.query_type != CATALOGUE_VIEW
    )


@router.get("/leads/{lead_id}")
async def lead_detail(lead_id: UUID, seller: CurrentSeller, db: Db) -> LeadDetail:
    lead = await db.get(Lead, lead_id)
    if lead is None or lead.seller_id != seller.id:
        raise HTTPException(404, "no_such_lead")
    messages = await db.scalars(
        select(Message).where(Message.lead_id == lead.id).order_by(Message.sent_at)
    )
    followups = await db.scalars(
        select(Followup).where(Followup.lead_id == lead.id).order_by(Followup.due_at)
    )
    followups = followups.all()
    first_reply_started = any(
        f.kind == "first_reply" and f.status in ("sending", "sent") for f in followups
    )
    waiting = any(f.status == "scheduled" for f in followups)
    row = {name: getattr(lead, name) for name in LeadDetail.model_fields if hasattr(lead, name)}
    return LeadDetail(
        **row,
        can_send=can_send(lead) and (waiting or not first_reply_started),
        messages=[MessageOut.model_validate(m) for m in messages],
        followups=[FollowupOut.model_validate(f) for f in followups],
    )


def log(db: Db, lead: Lead, event: str, **payload) -> None:
    db.add(Event(seller_id=lead.seller_id, lead_id=lead.id, type=event, payload=payload))


class ContactedIn(BaseModel):
    via: Literal["call", "whatsapp"]


@router.post("/leads/{lead_id}/contacted", status_code=204)
async def contacted(data: ContactedIn, lead: OwnLead, db: Db) -> None:
    """The seller tapped Call or WhatsApp, so the lead is no longer untouched."""
    lead.first_contacted_at = lead.first_contacted_at or func.now()
    if lead.status in ("new", "scored"):
        lead.status = "first_sent"
    log(db, lead, "seller_contacted", via=data.via)
    await db.commit()


class PauseIn(BaseModel):
    paused: bool


@router.post("/leads/{lead_id}/pause", status_code=204)
async def pause(data: PauseIn, lead: OwnLead, db: Db) -> None:
    lead.automation_paused = data.paused
    log(db, lead, "lead_paused" if data.paused else "lead_resumed")
    await db.commit()


@router.post("/leads/{lead_id}/won", status_code=204)
async def won(lead: OwnLead, db: Db) -> None:
    lead.status = "won"
    await cancel_followups(db, [lead.id], "lead_closed")
    log(db, lead, "lead_won")
    await db.commit()


class LostIn(BaseModel):
    reason: Literal["price", "no_answer", "bought_elsewhere", "not_serious", "other"]


@router.post("/leads/{lead_id}/lost", status_code=204)
async def lost(data: LostIn, lead: OwnLead, db: Db) -> None:
    lead.status = "lost"
    await cancel_followups(db, [lead.id], "lead_closed")
    log(db, lead, "lead_lost", reason=data.reason)
    await db.commit()


@router.post("/leads/{lead_id}/reopen", status_code=204)
async def reopen(lead: OwnLead, db: Db) -> None:
    """Undo for won, lost and spam. Cancelled reminders stay cancelled."""
    if lead.status in CLOSED:
        lead.status = (
            "replied"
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
    if not can_send(lead):
        raise HTTPException(409, "nothing_to_send")
    followup = await db.scalar(
        select(Followup)
        .where(Followup.lead_id == lead.id, Followup.status == "scheduled")
        .order_by(Followup.due_at)
        .limit(1)
    )
    if followup is None:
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
