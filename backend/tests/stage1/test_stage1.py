"""The ten checks that Stage 1 (quotes and payment reminders) must pass, by the names it gives."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.main import app
from app.models import Event, Followup, Invoice, InvoiceIntent, Lead, Quote, Seller
from app.services import guards
from tests.test_dashboard import add_leads
from tests.test_followups import pass_time
from tests.test_intake import rows
from tests.test_invoices import (
    add,
    answer,
    money,
    on_invoice,
    planned,
    send_step,
    the_invoice,
    today,
)
from tests.test_quotes import PDF, quote_for_lead, the_quote, upload
from tests.test_whatsapp import (  # noqa: F401  fixtures
    connected,
    ctx,
    receive_lead,
    reply,
    wa,
)


async def states(prefix):
    return {
        f.kind: (f.status, f.cancelled_reason)
        for f in await rows(Followup)
        if f.kind.startswith(prefix)
    }


async def reminded(client, ctx, kind="pay_on_due"):
    """An invoice whose reminder has gone out."""
    await receive_lead(client, ctx)
    await add(client)
    await send_step(ctx, kind)


async def test_quote_upload_schedules_followups(connected, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, PDF)
    assert await states("quote_") == dict.fromkeys(
        ("quote_d2", "quote_d4", "quote_d7", "quote_d14"), ("scheduled", None)
    )
    assert await states("chase_") == dict.fromkeys(
        ("chase_d1", "chase_d3", "chase_d7"), ("cancelled", "quote_sent")
    )


async def test_buyer_reply_cancels_quote_followups(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, PDF)
    await pass_time(ctx, days=2, hours=1)
    assert len(wa.sent) == 2
    await reply(connected, "price is high")
    left = await states("quote_")
    assert left.pop("quote_d2") == ("sent", None)
    assert set(left.values()) == {("cancelled", "buyer_replied")}
    assert (await the_quote()).status == "replied"


async def test_quote_won_triggers_invoice_suggestion(connected, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, PDF)
    quote = await the_quote()
    r = await connected.post(f"/quotes/{quote.id}/won")
    assert r.json() == {
        "suggested_invoice": {
            "invoice_number": "INV-AC/2026-17",
            "amount": 24780,
            "due_date": str(today() + timedelta(days=15)),
        }
    }
    assert (await the_quote()).status == "won"
    assert "scheduled" not in {status for status, _ in (await states("quote_")).values()}
    assert [e.type for e in await rows(Event)].count("quote_won") == 1


async def test_invoice_creation_schedules_reminders(connected, ctx):
    await receive_lead(connected, ctx)
    await add(connected, due_date=str(today() + timedelta(days=7)))
    assert await planned() == {
        kind: today() + timedelta(days=days)
        for kind, days in (
            ("pay_before_due", 6),
            ("pay_on_due", 7),
            ("pay_7d", 14),
            ("pay_15d", 22),
        )
    }
    hours = {f.due_at.astimezone(guards.IST).hour for f in await rows(Followup) if f.invoice_id}
    assert hours == {9}


async def test_invoice_paid_cancels_reminders_and_increments_recovered(connected, ctx):
    await reminded(connected, ctx)
    assert (await money(connected))["recovered"] == 0
    await on_invoice(connected, "paid")
    assert await planned() == {}
    assert (await money(connected))["recovered"] == 24780


async def test_invoice_reply_paid_intent(connected, wa, ctx):
    await reminded(connected, ctx)
    await answer(connected, ctx, "I have paid")
    [intent] = await rows(InvoiceIntent)
    assert (intent.intent, intent.raw_reply) == ("paid", "I have paid")
    assert (await the_invoice()).status == "paid"
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_payment_paid_v1"]


async def test_invoice_reply_promise_date_reschedules(connected, wa, ctx):
    await reminded(connected, ctx)
    await answer(connected, ctx, "I will pay next Monday")
    [intent] = await rows(InvoiceIntent)
    assert (intent.intent, intent.promise_date.weekday()) == ("promise_date", 0)
    assert intent.promise_date > today()
    assert min((await planned()).values()) == intent.promise_date + timedelta(days=1)
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_payment_promise_v1"]


async def test_invoice_reply_dispute_pauses_ladder(connected, wa, ctx):
    await reminded(connected, ctx)
    await answer(connected, ctx, "wrong amount")
    [intent] = await rows(InvoiceIntent)
    assert (intent.intent, intent.dispute_reason) == ("dispute", "wrong amount")
    assert (await the_invoice()).status == "disputed"
    assert await planned() == {}
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_payment_dispute_v1"]


async def test_recovered_rupees_only_counts_with_reminder_sent(connected, ctx):
    await receive_lead(connected, ctx)
    await add(connected)
    await on_invoice(connected, "paid")
    numbers = await money(connected)
    assert (numbers["paid"], numbers["recovered"]) == (1, 0)


async def test_dashboard_numbers(connected):
    """14 quotes (9 chased, 3 replied, 1 won); 5 invoices (2 paid, 3 unpaid, 2 of them late)."""
    leads = await add_leads(*[{}] * 14)
    now = datetime.now(UTC)
    async with app.state.sessionmaker() as db:
        seller_id = await db.scalar(select(Seller.id))
        for i, lead_id in enumerate(leads):
            ids = {"lead_id": lead_id, "seller_id": seller_id}
            quote = Quote(**ids, amount=1000, status="won" if i == 0 else "sent")
            db.add(quote)
            await db.flush()
            if i < 9:
                followup = {"kind": "quote_d2", "status": "sent", "due_at": now, "sent_at": now}
                db.add(Followup(**ids, quote_id=quote.id, **followup))
            if i < 3:
                payload = {"quote_id": str(quote.id)}
                db.add(Event(**ids, type="quote_replied", payload=payload))
        for i, (status, days) in enumerate(
            [("paid", -3), ("paid", 5), ("unpaid", -3), ("unpaid", -9), ("unpaid", 5)]
        ):
            ids = {"lead_id": leads[i], "seller_id": seller_id}
            invoice = Invoice(
                **ids,
                invoice_number=f"INV-{i}",
                amount=[50_000, 28_000, 70_000, 50_000, 9_000][i],
                due_date=today() + timedelta(days=days),
                status=status,
                paid_at=func.now() if status == "paid" else None,
            )
            db.add(invoice)
            await db.flush()
            sent = {"status": "sent", "due_at": now, "sent_at": now - timedelta(seconds=5)}
            db.add(Followup(**ids, invoice_id=invoice.id, kind="pay_on_due", **sent))
        await db.commit()
    numbers = (await connected.get("/dashboard")).json()
    assert numbers["quotes"] == {"sent": 14, "chased": 9, "replied": 3, "won": 1}
    assert numbers["money"] == {
        "invoices": 5,
        "paid": 2,
        "unpaid": 3,
        "late": 2,
        "recovered": 78_000,
        "overdue": 120_000,
        "overdue_paid": 50_000,
    }
