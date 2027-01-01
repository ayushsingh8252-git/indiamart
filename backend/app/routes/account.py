"""The seller's own account: download the leads, delete a buyer, close the account."""

import csv
import io
import logging
import re
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy import select

from app.deps import Config, CurrentSeller, Db, Queue, limit_attempts
from app.models import Lead
from app.routes.leads import OwnLead
from app.services.guards import IST
from app.services.privacy import Busy, close_account, erase_buyer, keep_account

router = APIRouter()
log = logging.getLogger("uvicorn.error")


@router.get("/legal")
async def legal(config: Config) -> dict:
    """What the privacy policy has to name. Empty until the owner fills it in."""
    return {
        "name": config.business_name,
        "address": config.business_address,
        "email": config.privacy_email,
        "days": config.account_deletion_days,
    }


class Sure(BaseModel):
    sure: Literal[True]  # the box next to the button


@router.post("/account/delete", status_code=204)
async def delete_account(data: Sure, seller: CurrentSeller, db: Db, redis: Queue) -> None:
    seller_id = seller.id
    if await close_account(db, seller_id):
        try:
            await redis.enqueue_job("tell_seller_of_deletion", str(seller_id))
        except (RedisError, OSError):
            log.warning("Seller %s was not sent an email about the deletion", seller_id)


@router.post("/account/keep", status_code=204)
async def keep(seller: CurrentSeller, db: Db) -> None:
    await keep_account(db, seller.id)


@router.post("/leads/{lead_id}/delete-buyer", status_code=204)
async def delete_buyer(data: Sure, lead: OwnLead, db: Db) -> None:
    try:
        await erase_buyer(db, lead)
    except Busy:
        raise HTTPException(409, "busy") from None
    await db.commit()


def cell(value: object) -> str:
    """Excel runs text that starts like a formula, and buyers decide what is in here."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(IST).strftime("%d-%m-%Y %H:%M")
    text = str(value)
    # As sellers write it. Without the space, Excel would turn it into a calculated number
    if mobile := re.fullmatch(r"\+91(\d{5})(\d{5})", text):
        return f"{mobile[1]} {mobile[2]}"
    return f"'{text}" if text[:1] in "=+-@\t\r" else text


COLUMNS = {
    "Date": "created_at",
    "Buyer": "buyer_name",
    "Mobile": "buyer_phone",
    "Email": "buyer_email",
    "City": "buyer_city",
    "State": "buyer_state",
    "Product": "product_asked",
    "Quantity": "quantity_text",
    "Enquiry": "requirement_text",
    "Status": "status",
}


@router.get("/account/leads.csv")
async def download_leads(seller: CurrentSeller, db: Db, redis: Queue) -> Response:
    await limit_attempts(redis, f"limit:download:{seller.id}", 10, 15 * 60)
    found = await db.execute(
        select(*(getattr(Lead, column) for column in COLUMNS.values()))
        .where(Lead.seller_id == seller.id)
        .order_by(Lead.created_at.desc())
    )
    file = io.StringIO()
    writer = csv.writer(file)
    writer.writerow(COLUMNS)
    writer.writerows([cell(value) for value in row] for row in found)
    # The mark at the start tells Excel that this is UTF-8, so Hindi names stay readable
    return Response(("\ufeff" + file.getvalue()).encode(), media_type="text/csv; charset=utf-8")
