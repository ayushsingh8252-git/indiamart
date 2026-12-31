"""Invoices, their reminders, what buyers answer, and the rupees on the dashboard."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from app.main import app
from app.models import Event, Followup, Invoice, Lead, Message, SellerSettings, UsageMonthly
from app.services import guards
from app.services.invoices import plan
from app.services.llm import Answer
from app.services.whatsapp import WhatsAppError
from app.worker import (
    alert_seller_of_payment,
    queue_due_followups,
    queue_missed_alerts,
    read_payment_reply,
)
from tests import test_whatsapp
from tests.conftest import SIGNUP
from tests.test_dashboard import act, only_lead
from tests.test_followups import names
from tests.test_intake import change, rows
from tests.test_quotes import quote_for_lead, the_quote
from tests.test_whatsapp import (  # noqa: F401  fixtures
    connected,
    ctx,
    post_event,
    receive_lead,
    reply,
    wa,
)

OFFSET = guards.PAY_STEPS


async def run_jobs(ctx):
    """Also the jobs about payments."""
    extra = {
        "read_payment_reply": read_payment_reply,
        "alert_seller_of_payment": alert_seller_of_payment,
    }
    redis = app.state.redis
    for job in await redis.queued_jobs():
        if job.function in extra:
            await extra[job.function](ctx, *job.args)
        else:
            await getattr(test_whatsapp, job.function)(ctx, *job.args)
    await redis.flushdb()


def today() -> date:
    return guards.now_in_india().date()


async def add(client, lead=None, status=204, **changes):
    lead = lead or await only_lead()
    data = {
        "invoice_number": "INV-17",
        "amount": 24780,
        "due_date": str(today() + timedelta(days=20)),
    }
    r = await client.post(f"/leads/{lead.id}/invoices", json=data | changes)
    assert r.status_code == status, r.text
    return r


async def the_invoice(number="INV-17") -> Invoice:
    async with app.state.sessionmaker() as db:
        return await db.scalar(select(Invoice).where(Invoice.invoice_number == number))


async def on_invoice(client, action, status=204):
    r = await client.post(f"/invoices/{(await the_invoice()).id}/{action}")
    assert r.status_code == status, r.text
    return r


async def planned() -> dict[str, date]:
    return {
        f.kind: f.due_at.astimezone(guards.IST).date()
        for f in await rows(Followup)
        if f.status == "scheduled"
    }


async def send_step(ctx, kind):
    """The day of this reminder has come."""
    async with app.state.sessionmaker() as db:
        await db.execute(update(Message).values(sent_at=Message.sent_at - timedelta(days=2)))
        await db.execute(update(Invoice).values(due_date=today() - timedelta(days=OFFSET[kind])))
        await db.execute(
            update(Followup)
            .where(Followup.kind == kind, Followup.status == "scheduled")
            .values(due_at=func.now(), created_at=func.now())
        )
        await db.commit()
    await queue_due_followups(ctx)
    await run_jobs(ctx)


async def answer(client, ctx, text, id="wamid.pay1", **changes):
    await reply(client, text, id=id, **changes)
    await run_jobs(ctx)


async def money(client):
    return (await client.get("/dashboard")).json()["money"]


@pytest.fixture
async def invoiced(connected, ctx):
    await receive_lead(connected, ctx)
    await add(connected)
    return connected


# --- Definition of done


async def test_invoice_reminders_paid_recovered(invoiced, wa, ctx):
    due = today() + timedelta(days=20)
    assert await planned() == {k: due + timedelta(days=d) for k, d in OFFSET.items()}
    assert {
        f.due_at.astimezone(guards.IST).hour
        for f in await rows(Followup)
        if f.kind.startswith("pay")
    } == {9}
    assert (await money(invoiced))["recovered"] == 0
    await send_step(ctx, "pay_before_due")
    assert names(wa.sent) == ["first_reply", "pay_before_due"]
    await answer(invoiced, ctx, "Paid")
    invoice = await the_invoice()
    assert (invoice.status, invoice.paid_amount) == ("paid", 24780)
    assert (await money(invoiced))["recovered"] == 24780
    assert await planned() == {}
    [(_, name, values)] = wa.alerts
    assert name == "leadlocker_seller_payment_paid_v1"
    assert values[:3] == ["Prabhat", "INV-17", "₹24,780"]
    types = [e.type for e in await rows(Event)]
    assert types.count("invoice_created") == types.count("payment_received") == 1


async def test_all_four_reminders_and_their_words(invoiced, wa, ctx):
    await change(Invoice, payment_link="https://pay.example.com/" + "x" * 100)
    for kind in OFFSET:
        await send_step(ctx, kind)
    assert names(wa.sent)[1:] == list(OFFSET)
    values = wa.sent[1][3]
    tomorrow = today() + timedelta(days=1)
    assert values == [
        "Prabhat", "Asha Chemicals", "INV-17", "₹24,780",
        f"{tomorrow.day} {tomorrow:%b %Y}", "https://pay.example.com/" + "x" * 100,
    ]  # fmt: skip


async def test_an_invoice_wins_the_lead_and_its_quote(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    await add(connected)
    quote = await the_quote()
    assert quote.status == "won" and (await the_invoice()).quote_id == quote.id
    assert (await only_lead()).status == "won"
    assert set(await planned()) == set(OFFSET)


# --- When reminders go out


def at(day, hour=12):
    return datetime(2027, 1, day, hour, tzinfo=guards.IST)


@pytest.mark.parametrize(
    ("due", "sent", "start", "now", "expected"),
    [
        (20, [], 5, at(5), {"pay_before_due": 19, "pay_on_due": 20, "pay_7d": 27, "pay_15d": 35}),
        (6, [], 5, at(5, 8), {"pay_before_due": 5, "pay_on_due": 6, "pay_7d": 13, "pay_15d": 21}),
        (6, [], 5, at(5), {"pay_on_due": 6, "pay_7d": 13, "pay_15d": 21}),
        (1, [], 5, at(5), {"pay_7d": 8, "pay_15d": 16}),
        (1, [], 12, at(12), {"pay_7d": 13, "pay_15d": 21}),
        (1, [], 30, at(30, 8), {"pay_7d": 30, "pay_15d": 38}),
        (1, ["pay_before_due", "pay_on_due"], 20, at(8), {"pay_7d": 20, "pay_15d": 28}),
        (1, ["pay_7d"], 10, at(9), {"pay_15d": 16}),
        (1, list(OFFSET), 25, at(20), {"pay_15d": 25}),
        (20, ["pay_before_due"], 15, at(12), {"pay_on_due": 20, "pay_7d": 27, "pay_15d": 35}),
    ],
)
def test_plan(due, sent, start, now, expected):
    first = date(2027, 1, 1)
    planned = plan(first + timedelta(days=due - 1), set(sent), date(2027, 1, start), now)
    assert {k: (d.date() - first).days + 1 for k, d in planned.items()} == expected
    assert all(d > now for d in planned.values())


async def test_reminders_never_say_something_untrue(invoiced, wa, ctx):
    """After an outage "is due on" would be wrong, so it is dropped."""
    await change(Invoice, due_date=today() - timedelta(days=1))
    await change(Followup, due_at=func.now())
    await change(Message, sent_at=func.now() - timedelta(days=2))
    await queue_due_followups(ctx)
    await run_jobs(ctx)
    states = {f.kind: (f.status, f.cancelled_reason) for f in await rows(Followup)}
    assert states["pay_before_due"] == states["pay_on_due"] == ("cancelled", "too_late")
    assert names(wa.sent)[1:] in (["pay_7d"], ["pay_15d"])


async def test_overdue_text_cannot_be_sent_before_the_due_date(invoiced, wa, ctx):
    await change(Message, sent_at=func.now() - timedelta(days=2))
    async with app.state.sessionmaker() as db:
        early = Followup.kind.in_(("pay_before_due", "pay_on_due"))
        await db.execute(update(Followup).where(early).values(status="sent"))
        await db.commit()
    assert (await on_invoice(invoiced, "send", 200)).json() == {"outcome": "not_due_yet"}


# --- What buyers answer


async def test_promise_moves_the_next_reminder(invoiced, wa, ctx):
    await send_step(ctx, "pay_on_due")
    await answer(invoiced, ctx, "Will pay in 10 days")
    after = today() + timedelta(days=11)
    assert await planned() == {"pay_7d": after, "pay_15d": after + timedelta(days=8)}
    [(_, name, values)] = wa.alerts
    assert name == "leadlocker_seller_payment_promise_v1"
    promised = today() + timedelta(days=10)
    assert values[4] == f"{promised.day} {promised:%b %Y}"
    assert (await the_invoice()).status == "unpaid"


async def test_promise_after_the_last_reminder(invoiced, wa, ctx):
    for kind in OFFSET:
        await send_step(ctx, kind)
    await answer(invoiced, ctx, "Payment tomorrow")
    assert await planned() == {"pay_15d": today() + timedelta(days=2)}


async def test_dispute_stops_everything(invoiced, wa, ctx):
    await send_step(ctx, "pay_7d")
    await answer(invoiced, ctx, "The goods were damaged")
    assert (await the_invoice()).status == "disputed"
    assert await planned() == {}
    assert names(wa.alerts and [(0, 0, wa.alerts[0][1], 0)]) == ["seller_payment_dispute"]
    await on_invoice(invoiced, "restart", 409)
    await on_invoice(invoiced, "unpaid")
    assert (await the_invoice()).status == "unpaid" and "pay_15d" in await planned()


async def test_unclear_answer_stops_reminders_until_the_seller_decides(invoiced, wa, ctx):
    await send_step(ctx, "pay_7d")
    await answer(invoiced, ctx, "Cheque sent")
    assert (await the_invoice()).status == "unpaid"
    assert await planned() == {}
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_payment_reply_v1"]
    await answer(invoiced, ctx, "Hello?", id="wamid.pay2")
    assert len(wa.alerts) == 1  # nothing was planned any more, so nothing new to say
    await answer(invoiced, ctx, "Payment done", id="wamid.pay3")
    assert (await the_invoice()).status == "paid"
    assert len(wa.alerts) == 2


async def test_restart_after_a_reply(invoiced, ctx):
    await answer(invoiced, ctx, "ok")
    assert await planned() == {}
    await on_invoice(invoiced, "restart")
    assert set(await planned()) == set(OFFSET)
    await on_invoice(invoiced, "restart")
    assert len([f for f in await rows(Followup) if f.status == "scheduled"]) == 4


async def test_stop_is_respected_for_payments(invoiced, wa, ctx):
    await answer(invoiced, ctx, "STOP")
    assert await planned() == {} and wa.alerts == []
    await on_invoice(invoiced, "restart")
    await send_step(ctx, "pay_7d")
    assert len(wa.sent) == 1
    reasons = {f.cancelled_reason for f in await rows(Followup) if f.kind == "pay_7d"}
    assert reasons == {"buyer_replied", "buyer_opted_out"}


async def test_same_message_twice_counts_once(invoiced, wa, ctx):
    await reply(invoiced, "Paid", id="wamid.pay1")
    await reply(invoiced, "Paid", id="wamid.pay1")
    jobs = [j for j in await app.state.redis.queued_jobs() if j.function == "read_payment_reply"]
    assert len(jobs) == 1
    await asyncio.gather(*[read_payment_reply(ctx, *jobs[0].args) for _ in range(3)])
    types = [e.type for e in await rows(Event)]
    assert types.count("payment_received") == types.count("payment_reply") == 1
    assert len(wa.alerts) == 1


async def test_lost_job_is_repaired(invoiced, wa, ctx):
    await reply(invoiced, "Paid", id="wamid.pay1")
    await app.state.redis.flushdb()
    await change(Event, created_at=func.now() - timedelta(minutes=1))
    await queue_missed_alerts(ctx)
    await run_jobs(ctx)
    assert (await the_invoice()).status == "paid"
    await queue_missed_alerts(ctx)
    await run_jobs(ctx)
    assert len(wa.alerts) == 1


async def test_missed_payment_alert_is_sent_later(invoiced, wa, ctx):
    wa.alert_error, ctx["email"].works = WhatsAppError(131000, retry=True), False
    await answer(invoiced, ctx, "Paid")
    wa.alert_error = None
    await change(Event, created_at=func.now() - timedelta(minutes=1))
    await queue_missed_alerts(ctx)
    await run_jobs(ctx)
    assert [name for _, name, _ in wa.alerts] == ["leadlocker_seller_payment_paid_v1"]


async def test_seller_who_was_faster_wins(invoiced, wa, ctx):
    """The seller marks it paid before the reply is read."""
    await reply(invoiced, "Goods were damaged", id="wamid.pay1")
    await on_invoice(invoiced, "paid")
    await run_jobs(ctx)
    assert (await the_invoice()).status == "paid"
    assert wa.alerts == []


async def test_reply_while_a_payment_reminder_goes_out(invoiced, wa, ctx):
    wa.during_send = lambda: reply(invoiced, "ok", id="wamid.pay1")
    wa.error = WhatsAppError(131000, retry=True)
    await send_step(ctx, "pay_7d")
    assert await planned() == {}


async def test_failed_payment_reminder_is_tried_again(invoiced, wa, ctx):
    wa.error = WhatsAppError(131000, retry=True)
    await send_step(ctx, "pay_7d")
    assert "pay_7d" in await planned()
    wa.error = None
    await send_step(ctx, "pay_7d")
    assert names(wa.sent)[-1] == "pay_7d"


# --- Several invoices


async def test_several_invoices(invoiced, wa, ctx):
    await add(invoiced, invoice_number="INV-18", amount=1000)
    assert len([f for f in await rows(Followup) if f.status == "scheduled"]) == 8
    await answer(invoiced, ctx, "Paid")  # which one?
    assert {i.status for i in await rows(Invoice)} == {"unpaid"}
    assert wa.alerts[0][2][1:3] == ["INV-17, INV-18", "₹25,780"]
    await answer(invoiced, ctx, "Invoice INV-18 is paid", id="wamid.pay2")
    assert (await the_invoice("INV-18")).status == "paid"
    assert (await the_invoice("INV-17")).status == "unpaid"
    await answer(invoiced, ctx, "Payment done", id="wamid.pay3")  # only one is left
    assert (await the_invoice("INV-17")).status == "paid"


async def test_answer_to_a_quoted_reminder(invoiced, wa, ctx):
    await add(invoiced, invoice_number="INV-18", amount=1000)
    async with app.state.sessionmaker() as db:
        await db.execute(
            update(Followup)
            .where(Followup.invoice_id != (await the_invoice("INV-18")).id)
            .values(status="cancelled")
        )
        await db.commit()
    await send_step(ctx, "pay_7d")
    await answer(invoiced, ctx, "Paid", context={"id": f"wamid.{len(wa.sent)}"})
    assert (await the_invoice("INV-18")).status == "paid"
    assert (await the_invoice("INV-17")).status == "unpaid"


async def test_promise_covers_all_invoices(invoiced, ctx):
    await add(invoiced, invoice_number="INV-18")
    await answer(invoiced, ctx, "Will pay everything on 15/06/2099 no wait, in 25 days")
    assert await planned() == {}  # two dates
    await answer(invoiced, ctx, "Will pay in 25 days", id="wamid.pay2")
    kinds = [f.kind for f in await rows(Followup) if f.status == "scheduled"]
    assert sorted(kinds) == ["pay_15d", "pay_15d", "pay_7d", "pay_7d"]


# --- With a model


class FakeLlm:
    providers = ["one"]

    def __init__(self, intent):
        self.intent, self.prompts = intent, []

    async def ask(self, prompt, schema):
        self.prompts.append(prompt)
        return [Answer({"intent": self.intent}, 100, Decimal("0.02"), "groq")]


async def test_model_is_only_asked_when_the_rules_are_unsure(invoiced, ctx):
    ctx["llm"] = FakeLlm("paid")
    await answer(invoiced, ctx, "Will pay tomorrow")
    assert ctx["llm"].prompts == []
    await answer(invoiced, ctx, "Money reached you from 98765 43210", id="wamid.pay2")
    assert (await the_invoice()).status == "unpaid"  # the text has an odd number
    assert "43210" not in ctx["llm"].prompts[0]
    await answer(invoiced, ctx, 'Funds reached you "{message}"', id="wamid.pay3")
    assert (await the_invoice()).status == "paid"
    usage = {u.kind: u.cost_rupees for u in await rows(UsageMonthly)}
    assert usage["llm"] == Decimal("0.04")


async def test_model_budget_is_respected(invoiced, ctx):
    ctx["llm"] = FakeLlm("paid")
    async with app.state.sessionmaker() as db:
        lead = await only_lead()
        await guards.add_usage(db, lead.seller_id, "llm", guards.this_month(), 1, Decimal(200))
        await db.commit()
    await answer(invoiced, ctx, "Funds reached you")
    assert ctx["llm"].prompts == []
    assert (await the_invoice()).status == "unpaid"


# --- Rupees


async def test_paid_without_our_reminder_is_not_recovered(invoiced, ctx):
    await on_invoice(invoiced, "paid")
    assert (await money(invoiced))["recovered"] == 0


async def test_undo_paid(invoiced, wa, ctx):
    await send_step(ctx, "pay_7d")
    await answer(invoiced, ctx, "Paid")
    numbers = await money(invoiced)
    assert (numbers["invoices"], numbers["paid"], numbers["unpaid"]) == (1, 1, 0)
    assert (numbers["recovered"], numbers["overdue"], numbers["overdue_paid"]) == (24780, 0, 24780)
    await on_invoice(invoiced, "unpaid")
    numbers = await money(invoiced)
    assert (numbers["paid"], numbers["unpaid"], numbers["late"]) == (0, 1, 1)
    assert (numbers["recovered"], numbers["overdue"], numbers["overdue_paid"]) == (0, 24780, 0)
    invoice = await the_invoice()
    assert (invoice.paid_at, invoice.paid_amount) == (None, None)
    assert "pay_15d" in await planned()


@pytest.mark.parametrize(("days", "counts"), [(1, True), (29, True), (31, False)])
async def test_recovered_within_30_days_of_the_first_reminder(invoiced, wa, ctx, days, counts):
    await send_step(ctx, "pay_7d")
    await change(Followup, sent_at=func.now() - timedelta(days=days))
    await on_invoice(invoiced, "paid")
    assert ((await money(invoiced))["recovered"] > 0) is counts


async def test_undelivered_reminder_does_not_count(invoiced, wa, ctx):
    await send_step(ctx, "pay_7d")
    status = {
        "id": f"wamid.{len(wa.sent)}",
        "status": "failed",
        "errors": [{"code": 131026}],
    }
    value = {"metadata": {"phone_number_id": "111111"}, "statuses": [status]}
    for _ in range(2):
        assert (await post_event(invoiced, value)).status_code == 200
    await on_invoice(invoiced, "paid")
    assert (await money(invoiced))["recovered"] == 0
    assert [e.type for e in await rows(Event)].count("wa_failed") == 1


async def test_last_month_is_not_this_month(invoiced, wa, ctx):
    await send_step(ctx, "pay_7d")
    await on_invoice(invoiced, "paid")
    await change(Invoice, paid_at=func.now() - timedelta(days=32))
    await change(Followup, sent_at=func.now() - timedelta(days=33))
    assert (await money(invoiced))["recovered"] == 0


# --- What the seller can do


@pytest.mark.parametrize(
    "bad",
    [
        {"amount": 0}, {"amount": 3_000_000_000}, {"amount": "x"}, {"invoice_number": " "},
        {"invoice_number": "x" * 41}, {"due_date": "2020-01-01"}, {"due_date": "soon"},
        {"payment_link": "javascript:alert(1)"}, {"payment_link": "https://a b"},
        {"payment_link": "https://" + "x" * 300},
    ],
)  # fmt: skip
async def test_bad_invoices(connected, ctx, bad):
    await receive_lead(connected, ctx)
    await add(connected, status=422, **bad)
    assert await rows(Invoice) == []


async def test_same_number_twice(invoiced):
    assert (await add(invoiced, status=409)).json()["detail"] == "invoice_exists"


async def test_lost_lead_needs_reopening(connected, ctx):
    await receive_lead(connected, ctx)
    await act(connected, "lost", {"reason": "price"})
    assert (await add(connected, status=409)).json()["detail"] == "lead_closed"


async def test_send_now_pause_delete(invoiced, wa, ctx):
    await change(Message, sent_at=func.now() - timedelta(hours=2))
    await act(invoiced, "pause", {"paused": True})
    assert (await on_invoice(invoiced, "send", 200)).json() == {"outcome": "lead_paused"}
    await act(invoiced, "pause", {"paused": False})
    assert (await on_invoice(invoiced, "send", 200)).json() == {"outcome": "sent"}
    assert (await on_invoice(invoiced, "send", 200)).json() == {"outcome": "too_soon"}
    await on_invoice(invoiced, "paid")
    await on_invoice(invoiced, "send", 409)
    await on_invoice(invoiced, "delete", 409)
    await on_invoice(invoiced, "unpaid")
    await on_invoice(invoiced, "delete")
    assert await rows(Invoice) == []


async def test_deleted_while_sending(invoiced, wa, ctx):
    wa.during_send = lambda: on_invoice(invoiced, "delete")
    await send_step(ctx, "pay_7d")
    assert await rows(Invoice) == []


async def test_payment_reminders_can_be_switched_off(invoiced, wa, ctx):
    await change(SellerSettings, payment_reminder_enabled=False)
    await send_step(ctx, "pay_7d")
    assert len(wa.sent) == 1


async def test_clicking_won_again_keeps_payment_reminders(invoiced, ctx):
    await act(invoiced, "reopen")
    await act(invoiced, "won")
    assert set(await planned()) == set(OFFSET)


async def test_other_sellers_and_strangers(invoiced):
    lead, invoice = await only_lead(), await the_invoice()
    other = SIGNUP | {"email": "b@example.com", "phone": "9825012346"}
    await invoiced.post("/auth/signup", json=other)
    await add(invoiced, lead, 404, invoice_number="X")
    actions = ("paid", "unpaid", "restart", "delete", "send")
    for action in actions:
        await on_invoice(invoiced, action, 404)
    assert (await money(invoiced))["invoices"] == 0
    invoiced.cookies.clear()
    for action in actions:
        await on_invoice(invoiced, action, 401)
    assert (await the_invoice()).status == invoice.status == "unpaid"


async def test_send_follow_up_never_sends_a_payment_reminder(invoiced):
    await act(invoiced, "reopen")
    lead = await only_lead()
    assert (await invoiced.get(f"/leads/{lead.id}")).json()["can_send"] is False
    assert (await invoiced.post(f"/leads/{lead.id}/send")).status_code == 409
