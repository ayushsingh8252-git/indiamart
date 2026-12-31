"""The Calls page: what the AI assistant found out, and the switch for it."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from app.deps import Config, CurrentSeller, Db
from app.models import Call, Followup, Lead, SellerSettings
from app.routes.leads import PAGE_SIZE, CallOut, LeadBrief
from app.services.call_lock import open_to_buyers, stopped_because
from app.services.calls import switch_calls
from app.services.guards import VOICE_CALL

router = APIRouter()
SHOW = {
    "details": Call.outcome == "qualified",
    "missed": Call.status.in_(("no_answer", "busy", "failed")),
    "refused": Call.outcome.in_(("not_interested", "no_calls")),
}


class CallRow(CallOut):
    lead: LeadBrief


class CallDetail(CallRow):
    turns: list[tuple[str, str]]


class SwitchIn(BaseModel):
    on: bool


def row(kind: type[CallRow], call: Call, lead: Lead) -> CallRow:
    fields = {name: getattr(call, name) for name in kind.model_fields if name != "lead"}
    return kind(**fields, lead=LeadBrief.model_validate(lead))


@router.get("/calls")
async def list_calls(
    seller: CurrentSeller,
    db: Db,
    config: Config,
    show: Literal["all", "details", "missed", "refused"] = "all",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> dict:
    """Newest first."""
    where = [Call.seller_id == seller.id, *([SHOW[show]] if show != "all" else [])]
    found = await db.execute(
        select(Call, Lead)
        .join(Lead, Lead.id == Call.lead_id)
        .where(*where)
        .order_by(Call.started_at.desc(), Call.id)
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    )
    total = await db.scalar(select(func.count()).select_from(Call).where(*where))
    planned = await db.execute(
        select(func.count(), func.min(Followup.due_at)).where(
            Followup.seller_id == seller.id,
            Followup.kind == VOICE_CALL,
            Followup.status == "scheduled",
        )
    )
    count, following = planned.one()
    settings = await db.get(SellerSettings, seller.id)
    return {
        "calls": [row(CallRow, call, lead) for call, lead in found],
        "total": total,
        "pages": max(1, -(-total // PAGE_SIZE)),
        "planned": count,
        "next_call": following,
        "on": bool(settings and settings.voice_enabled),
        "available": open_to_buyers(config) and not await stopped_because(db),
        "simulated": config.voice_backend == "mock",
    }


@router.post("/calls/switch", status_code=204)
async def switch(data: SwitchIn, seller: CurrentSeller, db: Db, config: Config) -> None:
    if data.on and not open_to_buyers(config):
        raise HTTPException(409, "calls_not_available")
    await switch_calls(db, seller.id, data.on, "seller")
    await db.commit()


@router.get("/calls/{call_id}")
async def call_detail(call_id: UUID, seller: CurrentSeller, db: Db) -> CallDetail:
    call = await db.get(Call, call_id)
    if call is None or call.seller_id != seller.id:
        raise HTTPException(404, "no_such_call")
    return row(CallDetail, call, await db.get(Lead, call.lead_id))
