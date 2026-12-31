"""Quotes: adding one, its four reminders, the stop rule, and reading PDFs."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.main import app
from app.models import Event, Followup, Lead, Message, Quote, SellerSettings, WaTemplate
from app.sample_pdf import make_pdf
from app.services import quote_pdf
from app.services.quote_pdf import find_amount, find_number, find_phones, read_pdf, to_rupees
from app.services.whatsapp import WhatsAppError
from app.worker import queue_missed_alerts
from tests.conftest import SIGNUP
from tests.test_dashboard import act, add_leads, only_lead, send
from tests.test_followups import names, pass_time
from tests.test_intake import change, rows
from tests.test_whatsapp import (  # noqa: F401  fixtures
    BUYER,
    connected,
    ctx,
    receive_lead,
    reply,
    run_jobs,
    wa,
)

PDF = make_pdf(
    [
        "QUOTATION", "Quotation No: AC/2026-17", "Asha Chemicals, Mobile 98250 12345",
        "To: Prabhat, Mobile +91 99999 99999", "Caustic Soda Flakes  500 kg  Rs. 42 per kg",
        "Sub Total 21,000.00", "GST 18% 3,780.00", "Grand Total Rs. 24,780.00",
    ]
)  # fmt: skip


async def upload(client, pdf=None, status=200, **fields):
    # An empty file is what browsers send when none is chosen
    files = {"file": ("q.pdf", pdf, "application/pdf") if pdf else ("", b"")}
    r = await client.post("/quotes/upload", files=files, data=fields)
    assert r.status_code == status, r.text
    return r.json()


async def quote_for_lead(client, pdf=None, **fields):
    lead = await only_lead()
    return await upload(client, pdf, lead_id=str(lead.id), **{"amount": "24780"} | fields)


async def quote_states():
    return {
        f.kind: (f.status, f.cancelled_reason)
        for f in await rows(Followup)
        if f.kind.startswith("quote_")
    }


async def the_quote() -> Quote:
    async with app.state.sessionmaker() as db:
        return await db.scalar(select(Quote).order_by(Quote.sent_at.desc()).limit(1))


def files():
    return [p for p in get_settings().uploads_dir.rglob("*") if p.is_file()]


@pytest.fixture(autouse=True)
def no_old_files():
    for path in files():
        path.unlink()


# --- Definition of done


async def test_uploaded_quote_schedules_four_followups(connected, wa, ctx):
    await receive_lead(connected, ctx)
    result = await upload(connected, PDF)
    lead = await only_lead()
    assert (result["lead_id"], result["amount"]) == (str(lead.id), 24780)
    assert lead.status == "quote_sent"
    quote = await the_quote()
    assert (quote.quote_number, quote.amount, quote.status) == ("AC/2026-17", 24780, "sent")
    now = datetime.now(UTC)
    followups = await rows(Followup)
    assert {
        f.kind: round((f.due_at - now).total_seconds() / 86400, 2)
        for f in followups
        if f.status == "scheduled"
    } == {"quote_d2": 2, "quote_d4": 4, "quote_d7": 7, "quote_d14": 14}
    assert {f.cancelled_reason for f in followups if f.kind.startswith("chase")} == {"quote_sent"}
    assert len(wa.sent) == 1  # the seller has sent the quote; we only remind
    types = [e.type for e in await rows(Event)]
    assert types.count("quote_captured") == 1


async def test_reminders_on_days_2_4_7_14_with_the_pdf_on_2_and_7(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, PDF)
    await pass_time(ctx, days=1, hours=23)
    assert len(wa.sent) == 1
    for ago in ({"hours": 2}, {"days": 2}, {"days": 3}, {"days": 7}, {"days": 30}):
        await pass_time(ctx, **ago)
    assert names(wa.sent)[1:] == ["quote_d2_pdf", "quote_d4", "quote_d7_pdf", "quote_d14"]
    first_reply, d2, d4, d7, d14 = wa.documents
    assert (first_reply, d4, d14) == (None, None, None)
    assert d2 == d7 == ("Quote-AC-2026-17.pdf", PDF)
    lead = (await connected.get(f"/leads/{(await only_lead()).id}")).json()
    assert [m["has_pdf"] for m in lead["messages"]] == [False, True, False, True, False]
    assert "media_url" not in lead["messages"][1] and "pdf_url" not in lead["quotes"][0]


async def test_manual_quote_sends_text_only(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, amount="₹ 24,780", quote_number=" Q-1 ")
    quote = await the_quote()
    assert (quote.amount, quote.quote_number, quote.pdf_url) == (24780, "Q-1", None)
    await pass_time(ctx, days=2, hours=1)
    assert names(wa.sent) == ["first_reply", "quote_d2"]


async def test_no_pdf_if_that_text_is_not_approved_or_the_file_is_gone(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, PDF)
    async with app.state.sessionmaker() as db:
        for t in (await db.scalars(select(WaTemplate))).all():
            if t.name == "quote_d2_pdf":
                t.status = "PENDING"
        await db.commit()
    await pass_time(ctx, days=2, hours=1)
    files()[0].unlink()
    await pass_time(ctx, days=2)
    await pass_time(ctx, days=3)
    assert names(wa.sent)[1:] == ["quote_d2", "quote_d4", "quote_d7"]


# --- Stop rule


async def test_quote_after_a_reply_is_still_chased(connected, wa, ctx):
    """Most quotes go to buyers who have answered before."""
    await receive_lead(connected, ctx)
    await reply(connected, "Please send a quote")
    await quote_for_lead(connected)
    await pass_time(ctx, days=2, hours=1)
    assert names(wa.sent) == ["first_reply", "quote_d2"]


async def test_reply_to_a_quote_stops_everything_and_tells_the_seller(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await reply(connected, "Please send a quote")
    await run_jobs(ctx)
    await quote_for_lead(connected)
    await pass_time(ctx, days=2, hours=1)
    assert len(wa.alerts) == 1
    await reply(connected, "Too expensive", id="wamid.in2")
    await run_jobs(ctx)
    assert len(wa.alerts) == 2
    assert (await the_quote()).status == "replied"
    assert (await only_lead()).status == "replied"
    states = await quote_states()
    assert states.pop("quote_d2") == ("sent", None)
    assert set(states.values()) == {("cancelled", "buyer_replied")}
    await reply(connected, "Hello?", id="wamid.in3")
    await run_jobs(ctx)
    await pass_time(ctx, days=20)
    assert len(wa.sent) == 2 and len(wa.alerts) == 2


async def test_missed_alert_about_a_quote(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await reply(connected)
    await run_jobs(ctx)
    await quote_for_lead(connected)
    await reply(connected, "ok", id="wamid.in2")
    await app.state.redis.flushdb()  # the queue lost it
    await change(Event, created_at=func.now() - timedelta(minutes=1))
    for _ in range(2):
        await queue_missed_alerts(ctx)
        await run_jobs(ctx)
    assert len(wa.alerts) == 2


async def test_reply_while_a_reminder_goes_out(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    wa.during_send = lambda: reply(connected)
    wa.error = WhatsAppError(131000, retry=True)
    await pass_time(ctx, days=2, hours=1)
    states = await quote_states()
    assert states["quote_d2"][0] == "failed"  # not planned again
    assert "scheduled" not in {status for status, _ in states.values()}


async def test_failed_reminder_is_tried_again_for_a_buyer_who_replied_before(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await reply(connected)
    await quote_for_lead(connected)
    wa.error = WhatsAppError(131000, retry=True)
    await pass_time(ctx, days=2, hours=1)
    assert (await quote_states())["quote_d2"][0] == "scheduled"


async def test_stop_closes_the_quote_without_an_alert(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    await reply(connected, "STOP")
    await change(Event, created_at=func.now() - timedelta(minutes=1))
    await queue_missed_alerts(ctx)
    await run_jobs(ctx)
    quote = await the_quote()
    assert (quote.status, quote.lost_reason) == ("lost", "buyer_opted_out")
    assert wa.alerts == []
    await pass_time(ctx, days=20)
    assert len(wa.sent) == 1


async def test_reply_belongs_to_the_lead_with_the_quote(connected, ctx):
    await receive_lead(connected, ctx)
    first = await only_lead()
    await quote_for_lead(connected)
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="2")
    await reply(connected)
    [answer] = [m for m in await rows(Message) if m.direction == "in"]
    assert answer.lead_id == first.id


async def test_quote_during_the_first_reply_leaves_no_old_reminders(connected, wa, ctx):
    async def add():
        await quote_for_lead(connected)

    wa.during_send = add
    await receive_lead(connected, ctx)
    kinds = {f.kind for f in await rows(Followup) if f.status == "scheduled"}
    assert kinds == {"quote_d2", "quote_d4", "quote_d7", "quote_d14"}


async def test_switched_off(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    await change(SellerSettings, quote_chase_enabled=False)
    await pass_time(ctx, days=2, hours=1)
    assert (await quote_states())["quote_d2"] == ("cancelled", "quote_chase_off")
    assert len(wa.sent) == 1


async def test_quiet_hours_apply(connected, wa, ctx, noon):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    noon["hour"] = 22
    await pass_time(ctx, days=2, hours=1)
    assert len(wa.sent) == 1


# --- One current quote per lead


async def test_new_quote_replaces_the_old_one(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, amount="100")
    await quote_for_lead(connected, amount="90")
    states = {q.amount: (q.status, q.lost_reason) for q in await _quotes()}
    assert states == {100: ("lost", "replaced"), 90: ("sent", None)}
    assert len([f for f in await rows(Followup) if f.status == "scheduled"]) == 4
    await pass_time(ctx, days=2, hours=1)
    assert len(wa.sent) == 2
    assert (await connected.get("/dashboard")).json()["quotes"]["sent"] == 1


async def _quotes():
    async with app.state.sessionmaker() as db:
        return (await db.scalars(select(Quote))).all()


async def test_replacing_during_a_failed_send(connected, wa, ctx):
    """The old reminder must not come back next to the new one of the same kind."""
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)

    async def replace():
        wa.during_send = None
        await quote_for_lead(connected, amount="90")

    wa.during_send, wa.error = replace, WhatsAppError(131000, retry=True)
    await pass_time(ctx, days=2, hours=1)
    d2 = [f.status for f in await rows(Followup) if f.kind == "quote_d2"]
    assert sorted(d2) == ["failed", "scheduled"]


async def test_two_quotes_at_once(connected, ctx):
    await receive_lead(connected, ctx)
    await asyncio.gather(*[quote_for_lead(connected) for _ in range(3)])
    assert sorted(q.status for q in await _quotes()) == ["lost", "lost", "sent"]


# --- Won, lost, undo, send now, numbers


async def test_won_and_undo(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    await act(connected, "won")
    quote = await the_quote()
    assert quote.status == "won" and quote.won_at
    assert "scheduled" not in {status for status, _ in (await quote_states()).values()}
    await act(connected, "reopen")
    quote = await the_quote()
    assert (quote.status, quote.won_at) == ("sent", None)
    assert (await only_lead()).status == "quote_sent"
    await act(connected, "send", status=409)


async def test_lost_then_the_buyer_returns_and_buys(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    await act(connected, "lost", {"reason": "price"})
    assert (await the_quote()).lost_reason == "price"
    await reply(connected, "OK, I will take it")
    assert (await only_lead()).status == "replied"
    assert (await the_quote()).status != "lost"
    await act(connected, "won")
    quote = await the_quote()
    assert (quote.status, quote.lost_reason) == ("won", None)


async def test_send_quote_reminder_now(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await reply(connected)
    await quote_for_lead(connected)
    lead = (await connected.get(f"/leads/{(await only_lead()).id}")).json()
    assert lead["can_send"] is True
    await pass_time(ctx, hours=2)
    assert await send(connected) == "sent"
    assert names(wa.sent)[-1] == "quote_d2"


async def test_quote_makes_an_untouched_lead_touched(connected, wa, ctx):
    await add_leads({"status": "scored", "buyer_phone": BUYER})
    await quote_for_lead(connected)
    assert (await connected.get("/dashboard")).json()["untouched"] == 0
    await pass_time(ctx, days=2, hours=1)
    assert names(wa.sent) == ["quote_d2"]


async def test_numbers(connected, ctx):
    empty = {"sent": 0, "chased": 0, "replied": 0, "won": 0}
    assert (await connected.get("/dashboard")).json()["quotes"] == empty
    await receive_lead(connected, ctx)
    await quote_for_lead(connected)
    await pass_time(ctx, days=2, hours=1)
    await change(Quote, sent_at=func.now())
    await reply(connected)
    await act(connected, "won")
    numbers = (await connected.get("/dashboard")).json()["quotes"]
    assert numbers == {"sent": 1, "chased": 1, "replied": 1, "won": 1}
    await change(Quote, sent_at=func.now() - timedelta(days=40))
    assert (await connected.get("/dashboard")).json()["quotes"] == empty


# --- Upload problems


async def test_typed_values_win_over_the_pdf(connected, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, PDF, amount="25000", quote_number="X1")
    quote = await the_quote()
    assert (quote.amount, quote.quote_number) == (25000, "X1")


async def test_unreadable_total_can_be_added_later(connected, ctx):
    await receive_lead(connected, ctx)
    result = await quote_for_lead(connected, make_pdf(["Price list"]), amount="")
    assert result["amount"] is None
    url = f"/quotes/{result['quote_id']}/amount"
    assert (await connected.post(url, json={"amount": 5000})).status_code == 204
    assert (await the_quote()).amount == 5000
    for bad in (0, -1, 3_000_000_000, "x"):
        assert (await connected.post(url, json={"amount": bad})).status_code == 422


@pytest.mark.parametrize(
    "pdf,fields,status,detail",
    [
        (b"GIF89a", {}, 422, "not_a_pdf"),
        (b"%PDF-" + b"x" * (5 * 1024 * 1024), {}, 413, "pdf_too_big"),
        (None, {}, 422, "quote_empty"),
        (None, {"amount": "abc"}, 422, "amount"),
        (None, {"amount": "0"}, 422, "amount"),
        (make_pdf(["Mobile 8888888888"]), {}, 409, "buyer_not_found"),
        (make_pdf(["Mobile 9825012345"]), {}, 409, "buyer_not_found"),  # the seller's own
        (b"%PDF-1.4 broken", {}, 409, "buyer_not_found"),
        (PDF, {"lead_id": "../etc"}, 404, "no_such_lead"),
        (PDF, {"lead_id": str(uuid4())}, 404, "no_such_lead"),
    ],
)
async def test_rejected_uploads_leave_nothing_behind(connected, ctx, pdf, fields, status, detail):
    await receive_lead(connected, ctx)
    assert (await upload(connected, pdf, status, **fields))["detail"] == detail
    assert files() == [] and await _quotes() == []
    assert (await only_lead()).status == "first_sent"


async def test_two_buyers_in_one_pdf_is_unclear(connected, ctx):
    await receive_lead(connected, ctx)
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="2", SENDER_MOBILE="+91-8888888888")
    both = make_pdf(["Mobile 9999999999", "Mobile 8888888888", "Total 500"])
    assert (await upload(connected, both, 409))["detail"] == "buyer_not_found"


async def test_closed_lead_must_be_opened_first(connected, ctx):
    await receive_lead(connected, ctx)
    await act(connected, "won")
    assert (await upload(connected, PDF, 409))["detail"] == "lead_closed"
    await receive_lead(connected, ctx, UNIQUE_QUERY_ID="2")
    newest = max(await rows(Lead), key=lambda lead: lead.created_at)
    assert (await upload(connected, PDF))["lead_id"] == str(newest.id)


async def test_other_sellers_see_nothing(connected, ctx):
    await receive_lead(connected, ctx)
    quote = (await upload(connected, PDF))["quote_id"]
    lead = str((await only_lead()).id)
    r = await connected.get(f"/quotes/{quote}/pdf")
    assert (r.content, r.headers["content-type"]) == (PDF, "application/pdf")
    other = SIGNUP | {"email": "b@example.com", "phone": "9825012346"}
    await connected.post("/auth/signup", json=other)
    assert (await connected.get(f"/quotes/{quote}/pdf")).status_code == 404
    r = await connected.post(f"/quotes/{quote}/amount", json={"amount": 1})
    assert r.status_code == 404
    assert (await upload(connected, PDF, 404, lead_id=lead))["detail"] == "no_such_lead"
    assert (await upload(connected, PDF, 409))["detail"] == "buyer_not_found"
    assert len(files()) == 1


async def test_login_is_needed(client):
    await upload(client, PDF, 401)
    assert (await client.get(f"/quotes/{uuid4()}/pdf")).status_code == 401


# --- Reading


@pytest.mark.parametrize(
    "text,amount",
    [
        ("Grand Total: Rs. 59,000/-", 59000),
        ("Total 50,000\nGST 9,000\nGrand Total 59,000", 59000),
        ("Total Amount (INR)\n1,18,000.50", 118001),
        ("TOTAL 59000", 59000),
        ("Total Qty 500 kg\nTotal 21,000", 21000),
        ("Total 500 kg ₹21,000", 21000),
        ("Sub Total 21,000", None),
        ("Total GST 3,780", None),
        ("Total 1,000 21,000", None),  # which one?
        ("Grand Total 100\nGrand Total 200", None),
        ("Grand Total 24,780\nPage 2\nGrand Total 24,780", 24780),
        ("Rate ₹42 per kg", None),
        ("Total amount in words: two 2 thousand", None),
        ("Grand Total\nDelivery in 15 days", None),
        ("Grand Total incl. GST 18% 24,780", 24780),
        ("Grand Total 24,780 on 12/01/2026", 24780),
        ("Grand Total 0", None),
        ("Subtotal 99", None),
        ("", None),
    ],
)
def test_total(text, amount):
    assert find_amount(text) == amount


@pytest.mark.parametrize(
    "text,rupees",
    [("₹59,000", 59000), ("1,18,000.50", 118001), ("5 000", 5000), ("Rs. 10/-", 10),
     ("-5", None), ("1e9", None), ("५००", None), ("99999999999", None), ("10-20", None)],
)  # fmt: skip
def test_typed_amounts(text, rupees):
    assert to_rupees(text) == rupees


def test_numbers_and_phones():
    assert find_number("Quotation No: AC/17\nQuotation No. AC/17") == "AC/17"
    assert find_number("Quote Ref # 42") == "42"
    assert find_number("Quotation No: 1\nQuotation No: 2") is None
    assert find_number("Quotation for soda") is None
    text = "98250-12345, +91 99999 99999, 08888888888, GST 24ABCDE1234F1Z5, A/c 123456789012345"
    assert find_phones(text) == ["+919825012345", "+919999999999", "+918888888888"]


async def test_reading_gives_up_after_a_while(tmp_path, monkeypatch):
    path = tmp_path / "q.pdf"
    path.write_bytes(PDF)
    found = await read_pdf(path)
    assert (found.amount, found.number) == (24780, "AC/2026-17")
    monkeypatch.setattr(quote_pdf, "TIMEOUT_SECONDS", 0.01)
    assert await read_pdf(path) == quote_pdf.QuotePdf()
