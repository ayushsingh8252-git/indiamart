"""The quote and payment pages: lists, details, one-tap invoices, validity dates, disputes."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.main import app
from app.models import Event, Followup, Quote, SellerSettings, WaTemplate
from app.sample_pdf import make_pdf
from app.services.quote_pdf import find_validity
from app.template_status import FILE, current
from tests.conftest import SIGNUP
from tests.test_dashboard import act, only_lead
from tests.test_followups import names, pass_time
from tests.test_intake import change, rows
from tests.test_invoices import add, answer, on_invoice, planned, the_invoice, today
from tests.test_quotes import PDF, files, no_old_files, quote_for_lead, the_quote, upload
from tests.test_today import kinds
from tests.test_whatsapp import (  # noqa: F401  fixtures
    connected,
    ctx,
    receive_lead,
    reply,
    wa,
)


async def get(client, path):
    r = await client.get(path)
    assert r.status_code == 200, r.text
    return r.json()


async def on_quote(client, action, status=200, body=None):
    r = await client.post(f"/quotes/{(await the_quote()).id}/{action}", json=body)
    assert r.status_code == status, r.text
    return r


@pytest.fixture
async def quoted(connected, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, quote_number="17")
    return connected


# --- Quotes


async def test_quote_list_and_filters(quoted):
    listed = await get(quoted, "/quotes")
    [row] = listed["quotes"]
    assert (listed["total"], listed["pages"]) == (1, 1)
    assert (row["amount"], row["reminders_left"], row["lead"]["buyer_name"]) == (
        24780,
        4,
        "Prabhat",
    )
    assert row["next_reminder"] and "pdf_url" not in row

    async def shown():
        found = [
            show
            for show in ("waiting", "answered", "won", "lost")
            if (await get(quoted, f"/quotes?show={show}"))["total"]
        ]
        return found

    assert await shown() == ["waiting"]
    await reply(quoted, "Price is high")
    assert await shown() == ["answered"]
    await on_quote(quoted, "won")
    assert await shown() == ["won"]
    await act(quoted, "lost", {"reason": "price"})
    assert (await quoted.get("/quotes?show=nonsense")).status_code == 422


@pytest.mark.parametrize(
    "text, found",
    [("prabhat", 1), ("QT-17", 1), ("17", 1), ("99999", 1), ("qt-18", 0), ("%", 0), (" ", 1)],
)
async def test_finding_a_quote_or_an_invoice(connected, ctx, text, found):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, quote_number="QT-17")
    await add(connected, invoice_number="QT-17")
    for path, name in (("/quotes", "quotes"), ("/invoices", "invoices")):
        r = await connected.get(path, params={"q": text})
        assert (len(r.json()[name]), r.json()["total"]) == (found, found), (path, text)
        assert (await connected.get(path, params={"q": "x" * 101})).status_code == 422
    other = SIGNUP | {"email": "other@example.com", "phone": "9825012346"}
    assert (await connected.post("/auth/signup", json=other)).status_code == 204
    for path in ("/quotes", "/invoices"):
        assert (await connected.get(path, params={"q": text})).json()["total"] == 0


async def test_replaced_quotes_are_not_listed(quoted):
    await quote_for_lead(quoted, quote_number="18")
    assert [q["quote_number"] for q in (await get(quoted, "/quotes"))["quotes"]] == ["18"]
    async with app.state.sessionmaker() as db:
        old = await db.scalar(select(Quote).where(Quote.quote_number == "17"))
    assert (await quoted.post(f"/quotes/{old.id}/won")).status_code == 409


async def test_quote_page(quoted):
    page = await get(quoted, f"/quotes/{(await the_quote()).id}")
    assert [f["kind"] for f in page["followups"]] == [
        "quote_d2",
        "quote_d4",
        "quote_d7",
        "quote_d14",
    ]
    assert len(page["messages"]) == 1 and page["suggested_invoice"] is None


async def test_one_tap_invoice(quoted):
    await on_quote(quoted, "invoice", 409)  # not won yet
    await on_quote(quoted, "won")
    [waiting] = await get(quoted, "/invoices/suggested")
    assert waiting["invoice"]["invoice_number"] == "INV-17"
    await on_quote(quoted, "invoice")
    invoice = await the_invoice()
    assert (invoice.amount, invoice.due_date) == (24780, today() + timedelta(days=15))
    assert len(await planned()) == 4
    await on_quote(quoted, "invoice", 409)  # a second tap
    assert await get(quoted, "/invoices/suggested") == []


async def test_suggestion_without_number_or_amount(connected, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, make_pdf(["Mobile 9999999999"]))
    suggested = (await on_quote(connected, "won")).json()["suggested_invoice"]
    assert (suggested["invoice_number"], suggested["amount"]) == ("INV-1", None)
    assert (await on_quote(connected, "invoice", 422)).json()["detail"] == "amount"


async def test_suggested_number_is_never_taken(quoted, ctx):
    await add(quoted)  # INV-17 on the first lead
    await receive_lead(quoted, ctx, UNIQUE_QUERY_ID="2", SENDER_MOBILE="+91-9999999998")
    lead = (await get(quoted, "/leads?untouched=false&sort=newest"))["leads"][0]
    await upload(quoted, lead_id=lead["id"], amount="100", quote_number="17")
    suggested = (await on_quote(quoted, "won")).json()["suggested_invoice"]
    assert suggested["invoice_number"] == "INV-17-2"


async def test_delete_a_quote_added_by_mistake(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, PDF)
    await on_quote(connected, "delete", 204)
    assert await rows(Quote) == [] and files() == []
    assert (await only_lead()).status == "first_sent"
    await pass_time(ctx, days=15)
    assert len(wa.sent) == 1


async def test_answered_quote_cannot_be_deleted(quoted):
    await reply(quoted)
    await on_quote(quoted, "delete", 409)


# --- Valid till


async def test_day_7_says_how_long_the_quote_is_valid(connected, wa, ctx):
    await receive_lead(connected, ctx)
    until = today() + timedelta(days=20)
    await quote_for_lead(connected, valid_until=str(until))
    for days in (2, 2, 3):
        await pass_time(ctx, days=days, minutes=5)
    assert names(wa.sent)[1:] == ["quote_d2", "quote_d4", "quote_d7_valid"]
    assert wa.sent[-1][3][-1] == f"{until.day} {until:%b %Y}"


async def test_date_that_has_passed_or_has_no_approved_text_is_not_mentioned(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await quote_for_lead(connected, valid_until=str(today() + timedelta(days=20)))
    await change(Quote, valid_until=today() - timedelta(days=1))
    await pass_time(ctx, days=7, minutes=5)
    assert "quote_d7_valid" not in names(wa.sent)


async def test_validity_from_the_pdf(connected, ctx):
    await receive_lead(connected, ctx)
    until = today() + timedelta(days=10)
    lines = ["Mobile 9999999999", "Grand Total 5,000", f"Valid till: {until:%d/%m/%Y}"]
    await upload(connected, make_pdf(lines))
    assert (await the_quote()).valid_until == until
    body = {"amount": 6000, "valid_until": None}
    await on_quote(connected, "amount", 204, body)
    assert (await the_quote()).valid_until is None
    await on_quote(connected, "amount", 422, {"amount": 6000, "valid_until": "2035-01-01"})


async def test_bad_validity_is_refused(connected, ctx):
    await receive_lead(connected, ctx)
    lead = await only_lead()
    r = await upload(connected, None, 422, lead_id=str(lead.id), amount="5", valid_until="soon")
    assert r["detail"] == "valid_until"


@pytest.mark.parametrize(
    "text,day",
    [
        ("Valid till 05/02/2027", "2027-02-05"),
        ("Validity: 5-2-27", "2027-02-05"),
        ("This quote is valid until 5th Feb 2027.", "2027-02-05"),
        ("Valid up to: February 5, 2027", "2027-02-05"),
        ("Validity Date : 2027-02-05", "2027-02-05"),
        ("Valid till 05-Feb-2027 only", "2027-02-05"),
        ("Validity: 15 days", None),
        ("Price valid for 30 days", None),
        ("Valid till 31/02/2027", None),
        ("Valid till 05/02/2027\nValid till 06/02/2027", None),
        ("Quotation date 05/02/2027", None),
        ("Invalid 05/02/2027", None),
    ],
)
def test_find_validity(text, day):
    assert find_validity(text) == day


# --- A missing file


async def test_missing_pdf_is_recorded(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await upload(connected, PDF)
    for path in files():
        path.unlink()
    await pass_time(ctx, days=2, minutes=5)
    assert names(wa.sent)[-1] == "quote_d2"
    [event] = [e for e in await rows(Event) if e.type == "attachment_missing"]
    assert event.payload["reason"] == "file_missing"


# --- Payments


async def test_payment_list(quoted):
    await add(quoted, due_date=str(today() - timedelta(days=9)), invoice_number="A")
    await add(quoted, due_date=str(today() + timedelta(days=9)), invoice_number="B")
    await add(quoted, due_date=str(today() - timedelta(days=20)))
    await on_invoice(quoted, "paid")

    async def numbers(show):
        return [
            (i["invoice_number"], i["days_late"])
            for i in (await get(quoted, f"/invoices?show={show}"))["invoices"]
        ]

    assert await numbers("all") == [("A", 9), ("B", 0), ("INV-17", 0)]
    assert await numbers("late") == [("A", 9)]
    assert await numbers("paid") == [("INV-17", 0)]
    assert await numbers("disputed") == []


async def test_seller_reports_a_problem(quoted, wa, ctx):
    await add(quoted)
    await on_invoice(quoted, "dispute", 204)
    assert (await the_invoice()).status == "disputed" and await planned() == {}
    assert await kinds(quoted) == []  # the seller already knows
    await on_invoice(quoted, "unpaid")
    assert len(await planned()) > 0
    await on_invoice(quoted, "paid")
    await on_invoice(quoted, "dispute", 409)


async def test_payment_page_shows_what_the_buyer_said(quoted, wa, ctx):
    await add(quoted)
    await answer(quoted, ctx, "will pay in 5 days")
    await answer(quoted, ctx, "What is this?", id="wamid.pay2")
    page = await get(quoted, f"/invoices/{(await the_invoice()).id}")
    assert [(a["intent"], a["raw_reply"]) for a in page["answers"]] == [
        ("unknown", "What is this?"),
        ("promise_date", "will pay in 5 days"),
    ]
    assert page["answers"][1]["promise_date"] == str(today() + timedelta(days=5))
    assert page["invoice"]["recovered"] is False


# --- Privacy


async def test_pages_of_other_sellers(quoted):
    await on_quote(quoted, "won")
    await on_quote(quoted, "invoice")
    quote, invoice = await the_quote(), await the_invoice()
    other = SIGNUP | {"email": "b@example.com", "phone": "9825012346"}
    await quoted.post("/auth/signup", json=other)
    assert (await get(quoted, "/quotes"))["total"] == (await get(quoted, "/invoices"))["total"] == 0
    assert await get(quoted, "/invoices/suggested") == []
    calls = [
        ("GET", f"/quotes/{quote.id}"), ("GET", f"/invoices/{invoice.id}"),
        ("POST", f"/quotes/{quote.id}/won"), ("POST", f"/quotes/{quote.id}/invoice"),
        ("POST", f"/quotes/{quote.id}/delete"), ("POST", f"/invoices/{invoice.id}/dispute"),
    ]  # fmt: skip
    for method, path in calls:
        assert (await quoted.request(method, path)).status_code == 404
    quoted.cookies.clear()
    for method, path in [*calls, ("GET", "/quotes"), ("GET", "/invoices")]:
        assert (await quoted.request(method, path)).status_code == 401


# --- The list of texts for people


def test_template_file_is_up_to_date():
    import json

    kept = json.loads(FILE.read_text("utf-8"))
    assert kept == current({t["name"]: t["approval"] for t in kept}), (
        "run: python -m app.template_status"
    )
