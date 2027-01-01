"""LeadLocker's owner sees all sellers here. Nothing about buyers, and nothing can be changed."""

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.deps import Config, Db, Queue, limit_attempts, visitor
from app.security import sha256
from app.services.call_lock import open_to_buyers, stopped_because
from app.services.owner import sellers_overview, totals
from app.services.privacy import deletes_at

Given = Annotated[HTTPBasicCredentials | None, Depends(HTTPBasic(auto_error=False))]


async def owner_only(request: Request, given: Given, redis: Queue, config: Config) -> None:
    """Any user name will do; the password counts."""
    if not config.admin_password:
        raise HTTPException(404, "switched_off")
    if given is None:
        raise HTTPException(401, "password_needed")
    tries = f"limit:admin:{sha256(visitor(request) or '')[:32]}"
    await limit_attempts(redis, tries, 10, 15 * 60)
    if not hmac.compare_digest(given.password.encode(), config.admin_password.encode()):
        raise HTTPException(401, "wrong_password")
    await redis.delete(tries)


router = APIRouter(prefix="/admin", dependencies=[Depends(owner_only)])


@router.get("/check", status_code=204)
async def check() -> None:
    """Lets the web app ask for the password before it shows anything."""


@router.get("")
async def overview(db: Db, config: Config) -> dict:
    rows = await sellers_overview(db)
    stopped = await stopped_because(db)
    return {
        "totals": totals(rows),
        "calls": "stopped" if stopped else "open" if open_to_buyers(config) else "locked",
        "calls_simulated": config.voice_backend == "mock",
        "sellers": [
            {
                "id": row.seller.id,
                "company_name": row.seller.company_name,
                "phone": row.seller.phone,
                "email": row.seller.email,
                "plan": row.seller.plan,
                "ready": row.seller.onboarding_step == "done",
                "whatsapp": row.seller.wa_token is not None,
                "created_at": row.seller.created_at,
                "last_seen_at": row.seller.last_seen_at,
                "deletes_at": deletes_at(row.seller),
                "leads": row.leads,
                "last_lead": row.last_lead,
                "cost": row.cost,
                "recovered": row.recovered,
                "risk": row.risk,
            }
            for row in rows
        ],
    }
