"""The first screen: what to do now, and whether everything works."""

from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from app.deps import CurrentSeller, Db, Queue
from app.routes.leads import LeadRow
from app.services.today import answers_of, last_words, problem, tasks_for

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


@router.get("/today")
async def today(seller: CurrentSeller, db: Db, redis: Queue, everything: bool = False) -> dict:
    tasks = await tasks_for(db, seller.id)
    shown = tasks if everything else tasks[:FIRST]
    said = await last_words(db, shown)
    out = []
    for task in shown:
        message = said.get(task.lead.id)
        call = task.kind == "call_back"
        row = LeadRow.model_validate(task.lead)
        row.requirement_text = row.requirement_text and row.requirement_text[:200]
        out.append(
            TaskOut(
                kind=task.kind,
                at=task.at,
                lead=row,
                invoice=task.invoice and TaskInvoice.model_validate(task.invoice),
                said=message.body[:200] if message and message.body and not call else None,
                answers=answers_of(message) if call else {},
            )
        )
    return {"tasks": out, "total": len(tasks), "problem": await problem(db, redis, seller)}
