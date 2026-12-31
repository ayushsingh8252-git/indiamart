"""The first screen: what to do now, and whether everything works."""

from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from app.deps import CurrentSeller, Db, Queue
from app.routes.leads import LeadRow
from app.services.today import calls_for, last_words, problem, tasks_for

router = APIRouter()
FIRST = 8  # more than this is not a short list


class TaskInvoice(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    invoice_number: str
    amount: int
    due_date: date


class TaskOut(BaseModel):
    kind: str
    at: datetime
    lead: LeadRow
    invoice: TaskInvoice | None
    said: str | None  # the buyer's latest message
    answers: dict[str, str]  # from the AI call
    simulated: bool  # that call was only a test


@router.get("/today")
async def today(seller: CurrentSeller, db: Db, redis: Queue, everything: bool = False) -> dict:
    tasks = await tasks_for(db, seller.id)
    shown = tasks if everything else tasks[:FIRST]
    said, calls = await last_words(db, shown), await calls_for(db, shown)
    out = []
    for task in shown:
        message, call = said.get(task.lead.id), calls.get(task.lead.id)
        row = LeadRow.model_validate(task.lead)
        row.requirement_text = row.requirement_text and row.requirement_text[:200]
        out.append(
            TaskOut(
                kind=task.kind,
                at=task.at,
                lead=row,
                invoice=task.invoice and TaskInvoice.model_validate(task.invoice),
                said=message.body[:200] if message and message.body else None,
                answers=call.answers if call else {},
                simulated=bool(call and call.simulated),
            )
        )
    return {"tasks": out, "total": len(tasks), "problem": await problem(db, redis, seller)}
