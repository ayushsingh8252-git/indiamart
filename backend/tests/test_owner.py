"""The owner's page and emails."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.main import app
from app.models import Invoice, Lead, Seller, UsageMonthly
from app.services.guards import this_month
from app.services.owner import risk
from app.worker import send_weekly_report, tell_owner_of_silence
from tests.conftest import SIGNUP
from tests.test_intake import change, rows
from tests.test_invoices import invoiced, on_invoice, send_step  # noqa: F401
from tests.test_whatsapp import (  # noqa: F401  fixtures
    connected,
    ctx,
    receive_lead,
    wa,
)

PASSWORD = "owner-password-1"


@pytest.fixture(autouse=True)
def owner(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_password", PASSWORD)
    monkeypatch.setattr(get_settings(), "owner_email", "owner@example.com")


async def page(client):
    r = await client.get("/admin", auth=("me", PASSWORD))
    assert r.status_code == 200, r.text
    return r.json()


async def test_only_with_the_password(seller, monkeypatch):
    for path in ("/admin", "/admin/check"):
        assert (await seller.get(path)).status_code == 401  # a seller's login does not count
        assert (await seller.get(path, auth=("me", "wrong"))).status_code == 401
    assert (await seller.get("/admin/check", auth=("me", PASSWORD))).status_code == 204
    monkeypatch.setattr(get_settings(), "admin_password", "")
    assert (await seller.get("/admin", auth=("me", ""))).status_code == 404


async def test_guessing_is_limited(client):
    for _ in range(10):
        assert (await client.get("/admin", auth=("me", "wrong"))).status_code == 401
    assert (await client.get("/admin", auth=("me", PASSWORD))).status_code == 429


async def test_numbers(invoiced, wa, ctx):
    await send_step(ctx, "pay_before_due")
    await on_invoice(invoiced, "paid")
    async with app.state.sessionmaker() as db:
        seller_id = await db.scalar(select(Seller.id))
        for kind in ("voice", "llm"):
            db.add(UsageMonthly(seller_id=seller_id, month=this_month(), kind=kind, cost_rupees=7))
        await db.commit()
    await change(Seller, plan="starter")
    [invoice] = await rows(Invoice)
    seen = await page(invoiced)
    [row] = seen["sellers"]
    assert row["company_name"] == "Asha Chemicals"
    assert (row["leads"], row["recovered"], row["risk"]) == (1, invoice.amount, None)
    assert row["last_seen_at"]
    # What the seller pays Meta for WhatsApp is not our cost
    assert row["cost"] == 14
    assert seen["totals"] == {
        "sellers": 1, "paying": 1, "mrr": 1999, "cost": 14,
        "recovered": invoice.amount, "at_risk": 0,
    }  # fmt: skip
    assert seen["calls"] == "open" and seen["calls_simulated"]
    assert "Prabhat" not in str(seen)  # nothing about buyers


NOW = datetime(2027, 1, 20, tzinfo=UTC)


@pytest.mark.parametrize(
    ("age", "seen", "lead", "expected"),
    [
        (3, None, None, None),  # still new
        (30, 1, 1, None),
        (30, 8, 1, "not_seen"),
        (30, None, 1, "not_seen"),
        (30, 1, 8, "no_leads"),
        (30, 1, None, "no_leads"),
    ],
)
def test_who_may_leave(age, seen, lead, expected):
    def ago(days):
        return None if days is None else NOW - timedelta(days=days)

    seller = Seller(created_at=ago(age), last_seen_at=ago(seen))
    assert risk(seller, ago(lead), NOW) == expected
    seller.deletion_requested_at = NOW
    assert risk(seller, ago(lead), NOW) == "closing"


async def test_weekly_report(invoiced, wa, ctx):
    await send_step(ctx, "pay_before_due")
    await on_invoice(invoiced, "paid")
    r = await invoiced.post("/auth/signup", json=SIGNUP | {"email": "b@example.com"})
    assert r.status_code == 204
    await invoiced.post("/account/delete", json={"sure": True})
    ctx["email"].clear()
    await send_weekly_report(ctx)
    [(to, _, body)] = ctx["email"]
    assert to == "owner@example.com"
    for line in ("New sellers: 2", "Leads received: 1", "Buyers who replied: 0", "paying: 0"):
        assert line in body
    [invoice] = await rows(Invoice)
    assert f"Recovered for sellers: ₹{invoice.amount:,}" in body
    assert "asked to delete the account (on " in body
    assert "https://app.example.com/admin" in body


@pytest.mark.parametrize(
    ("signed_up", "last_lead", "told"),
    [(0.5, None, False), (2, None, True), (9, None, False),
     (40, 0.5, False), (40, 2, True), (40, 9, False)],
)  # fmt: skip
async def test_sellers_without_leads(connected, ctx, signed_up, last_lead, told):
    if last_lead is not None:
        await receive_lead(connected, ctx)
        await change(Lead, created_at=func.now() - timedelta(days=last_lead))
    await change(Seller, created_at=func.now() - timedelta(days=signed_up))
    ctx["email"].clear()
    await tell_owner_of_silence(ctx)
    assert len(ctx["email"]) == told
    if told:
        [(to, _, body)] = ctx["email"]
        assert to == "owner@example.com" and "Asha Chemicals" in body
        assert ("never got a lead" in body) == (last_lead is None)


async def test_last_seen_is_written_once_an_hour(seller):
    async def seen():
        async with app.state.sessionmaker() as db:
            return await db.scalar(select(Seller.last_seen_at))

    await seller.get("/me")
    first = await seen()
    await seller.get("/me")
    assert first and await seen() == first
    await change(Seller, last_seen_at=first - timedelta(hours=2))
    await seller.get("/me")
    assert await seen() >= first
