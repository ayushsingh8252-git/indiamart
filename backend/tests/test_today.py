"""The Today list: what the seller should do now, and whether everything works."""

from datetime import UTC, datetime, timedelta

import pytest

from app import seed
from app.config import get_settings
from app.main import app
from app.models import (
    Event,
    Followup,
    Invoice,
    Lead,
    Seller,
    SellerSettings,
    UsageMonthly,
    WaTemplate,
)
from app.services import guards
from app.worker import tell_owner_of_setup
from tests.conftest import SIGNUP
from tests.test_dashboard import act, add_leads, only_lead
from tests.test_intake import change, push, rows
from tests.test_invoices import add, answer, on_invoice, the_invoice, today
from tests.test_quotes import quote_for_lead
from tests.test_whatsapp import (  # noqa: F401  fixtures
    ACCOUNT,
    connected,
    ctx,
    receive_lead,
    reply,
    run_jobs,
    wa,
)


async def page(client, query=""):
    r = await client.get(f"/today{query}")
    assert r.status_code == 200, r.text
    return r.json()


async def kinds(client) -> list[str]:
    return [task["kind"] for task in (await page(client))["tasks"]]


async def log(type, **payload):
    lead = await only_lead()
    async with app.state.sessionmaker() as db:
        db.add(Event(seller_id=lead.seller_id, lead_id=lead.id, type=type, payload=payload))
        await db.commit()


@pytest.fixture
async def lead(connected, ctx):
    """One lead that has received the first reply."""
    await receive_lead(connected, ctx)
    return connected


# --- Buyers who wait for the seller


async def test_nothing_to_do_while_leadlocker_waits_for_the_buyer(lead):
    assert await page(lead) == {"tasks": [], "total": 0, "problem": None}


async def test_every_answer_is_a_task_until_it_is_done(lead):
    await reply(lead, "Is delivery included?")
    [task] = (await page(lead))["tasks"]
    assert (task["kind"], task["said"]) == ("reply", "Is delivery included?")
    assert task["lead"]["buyer_phone"] and task["invoice"] is None
    await act(lead, "contacted", {"via": "call"})
    assert await kinds(lead) == []
    await reply(lead, "One more question", id="wamid.in2")
    [task] = (await page(lead))["tasks"]
    assert task["said"] == "One more question"
    await act(lead, "contacted", {"via": "other"})
    assert await kinds(lead) == []


async def test_undo_brings_the_answer_back(lead):
    await reply(lead, "Is delivery included?")
    before = await only_lead()
    await act(lead, "contacted", {"via": "other"})
    assert await kinds(lead) == []
    await act(lead, "not-done")
    [task] = (await page(lead))["tasks"]
    assert (task["kind"], task["said"]) == ("reply", "Is delivery included?")
    after = await only_lead()
    assert (after.status, after.first_contacted_at) == (before.status, before.first_contacted_at)
    await act(lead, "not-done", status=409)  # a second tap
    await act(lead, "contacted", {"via": "other"})
    assert await kinds(lead) == []


@pytest.mark.parametrize("score, status", [(60, "scored"), (None, "new")])
async def test_undo_makes_a_new_lead_untouched_again(connected, score, status):
    await add_leads({"score": score, "status": status})
    assert await kinds(connected) == ["new_lead"]
    await act(connected, "contacted", {"via": "other"})
    assert (await connected.get("/dashboard")).json()["untouched"] == 0
    await act(connected, "not-done")
    assert await kinds(connected) == ["new_lead"]
    assert (await connected.get("/dashboard")).json()["untouched"] == 1
    assert (await only_lead()).status == status
    assert [e.type for e in await rows(Event)][-1] == "seller_contact_undone"


async def test_undo_is_only_for_done(connected):
    await add_leads({})
    await act(connected, "not-done", status=409)
    await act(connected, "contacted", {"via": "call"})
    await act(connected, "not-done", status=409)  # the call did happen
    assert await kinds(connected) == []


async def test_undo_keeps_a_call_made_after_done(connected):
    await add_leads({})
    await act(connected, "contacted", {"via": "other"})
    done = (await only_lead()).first_contacted_at
    await act(connected, "contacted", {"via": "call"})
    await act(connected, "not-done")
    assert await kinds(connected) == []
    after = await only_lead()
    assert after.status == "first_sent" and after.first_contacted_at > done


async def test_undo_only_shortly_after(connected):
    await add_leads({})
    await act(connected, "contacted", {"via": "other"})
    await change(Event, created_at=datetime.now(UTC) - timedelta(minutes=11))
    await act(connected, "not-done", status=409)


async def test_a_quote_or_closing_the_lead_also_counts_as_done(lead):
    await reply(lead)
    await quote_for_lead(lead)
    assert await kinds(lead) == []
    await reply(lead, "Too costly", id="wamid.in2")
    assert await kinds(lead) == ["reply"]
    await act(lead, "lost", {"reason": "price"})
    assert await kinds(lead) == []


async def test_stop_is_not_a_task(lead):
    await reply(lead, "Hello")
    await reply(lead, "STOP", id="wamid.in2")
    assert await kinds(lead) == []


async def test_old_answers_disappear(lead):
    await reply(lead)
    await change(Event, created_at=datetime.now(UTC) - timedelta(days=31))
    assert await kinds(lead) == []


async def test_answered_call_comes_first(lead):
    await reply(lead)
    await log("call_ended", tell=True, stop=False)
    assert await kinds(lead) == ["call_back"]
    await act(lead, "contacted", {"via": "call"})
    assert await kinds(lead) == []
    await log("call_ended", tell=False, stop=False)
    assert await kinds(lead) == []


# --- Leads nobody has contacted


async def test_untouched_leads_best_first(connected):
    now = datetime.now(UTC)
    ids = await add_leads(
        {"score": 60, "tier": "warm", "created_at": now - timedelta(hours=1)},
        {"score": 90, "tier": "hot", "created_at": now - timedelta(days=2)},
        {"score": 20, "tier": "spam", "status": "spam"},
        {"score": 60, "tier": "warm", "created_at": now - timedelta(days=31)},
    )
    tasks = (await page(connected))["tasks"]
    assert [task["lead"]["id"] for task in tasks] == [ids[1], ids[0]]
    assert {task["kind"] for task in tasks} == {"new_lead"}
    r = await connected.post(f"/leads/{ids[1]}/contacted", json={"via": "other"})
    assert r.status_code == 204
    assert [t["lead"]["id"] for t in (await page(connected))["tasks"]] == [ids[0]]


async def test_short_list_with_the_rest_on_request(connected):
    await add_leads(*[{"score": 50, "tier": "warm"}] * 20)
    short = await page(connected)
    assert (len(short["tasks"]), short["total"]) == (8, 20)
    assert len((await page(connected, "?everything=true"))["tasks"]) == 20


# --- Money


@pytest.fixture
async def invoiced(lead):
    await add(lead)
    return lead


async def test_paid_asks_for_a_look_at_the_bank(invoiced, ctx):
    await answer(invoiced, ctx, "Payment done")
    [task] = (await page(invoiced))["tasks"]
    assert (task["kind"], task["said"]) == ("check_payment", "Payment done")
    assert task["invoice"]["amount"] == 24780
    # A phone call does not show whether the money arrived
    await act(invoiced, "contacted", {"via": "call"})
    assert await kinds(invoiced) == ["check_payment"]
    await on_invoice(invoiced, "paid")
    assert await kinds(invoiced) == []
    assert (await the_invoice()).status == "paid"


async def test_money_did_not_arrive(invoiced, ctx):
    await answer(invoiced, ctx, "Payment done")
    await on_invoice(invoiced, "unpaid")
    assert await kinds(invoiced) == []
    assert (await the_invoice()).status == "unpaid"


async def test_a_promise_needs_nothing(invoiced, ctx):
    await answer(invoiced, ctx, "will pay in 5 days")
    assert await kinds(invoiced) == []


async def test_a_promise_does_not_hide_an_earlier_question(invoiced, ctx):
    await answer(invoiced, ctx, "Can you send the test report?")
    await answer(invoiced, ctx, "will pay in 5 days", id="wamid.pay2")
    assert await kinds(invoiced) == ["reply"]


async def test_dispute_comes_back_until_it_is_settled(invoiced, ctx):
    await answer(invoiced, ctx, "goods were damaged")
    assert await kinds(invoiced) == ["dispute"]
    await act(invoiced, "contacted", {"via": "call"})
    assert await kinds(invoiced) == []
    await change(Event, created_at=datetime.now(UTC) - timedelta(days=4))
    assert await kinds(invoiced) == ["dispute"]
    await on_invoice(invoiced, "unpaid")
    assert await kinds(invoiced) == []


async def test_late_invoice_without_reminders(invoiced):
    await change(Invoice, due_date=today() - timedelta(days=30))
    await change(Event, created_at=datetime.now(UTC) - timedelta(days=4))
    assert await kinds(invoiced) == []  # a reminder is still planned
    await change(Followup, status="sent")
    assert await kinds(invoiced) == ["overdue"]
    await act(invoiced, "contacted", {"via": "call"})
    assert await kinds(invoiced) == []


async def test_two_invoices_are_checked_one_by_one(invoiced, ctx):
    await add(invoiced, invoice_number="INV-18")
    await answer(invoiced, ctx, "INV-17 paid")
    await answer(invoiced, ctx, "INV-18 paid", id="wamid.pay2")
    for _ in range(2):
        [task] = (await page(invoiced))["tasks"]
        r = await invoiced.post(f"/invoices/{task['invoice']['id']}/paid")
        assert r.status_code == 204
    assert await kinds(invoiced) == []


# --- Is everything working?


async def test_new_seller_is_led_through_the_set_up(seller, ctx):
    assert (await page(seller))["problem"] == "indiamart"
    await add_leads({"status": "won"})
    assert (await page(seller))["problem"] == "whatsapp"
    await seller.post("/onboarding/wa", json={"wa_number": "9825012345"})
    assert (await page(seller))["problem"] == "whatsapp_setup"
    await seller.post("/onboarding/wa/connect", json=ACCOUNT)
    assert (await page(seller))["problem"] == "whatsapp_waiting"
    await run_jobs(ctx)
    await change(WaTemplate, status="APPROVED")
    assert (await page(seller))["problem"] is None
    await change(WaTemplate, status="REJECTED")
    assert (await page(seller))["problem"] == "rejected"


async def test_problems_that_come_later(lead):
    seller = (await rows(Seller))[0]
    await change(Lead, created_at=datetime.now(UTC) - timedelta(days=4))
    assert (await page(lead))["problem"] == "indiamart_quiet"
    async with app.state.sessionmaker() as db:
        spent = {"kind": "whatsapp", "month": guards.this_month(), "cost_rupees": 500}
        await db.merge(UsageMonthly(seller_id=seller.id, **spent))
        await db.commit()
    assert (await page(lead))["problem"] == "budget"
    await change(SellerSettings, paused=True)
    assert (await page(lead))["problem"] == "paused"
    await app.state.redis.set(f"alerting:expired:{seller.id}", 1)
    assert (await page(lead))["problem"] == "whatsapp_expired"


async def test_raw_lead_on_its_way_means_indiamart_is_connected(seller):
    url = (await seller.get("/me")).json()["indiamart_url"]
    await seller.post(url.replace("https://app.example.com", ""), json=push())
    assert (await page(seller))["problem"] == "whatsapp"


# --- WhatsApp is connected by LeadLocker


async def setup_jobs():
    jobs = await app.state.redis.queued_jobs()
    return [job.args for job in jobs if job.function == "tell_owner_of_setup"]


async def test_owner_is_told_once_who_needs_whatsapp(seller, ctx, monkeypatch):
    for _ in range(2):
        await seller.post("/onboarding/wa", json={"wa_number": "9825012345"})
    [[seller_id]] = await setup_jobs()
    assert [e.type for e in await rows(Event)] == ["wa_setup_requested"]
    await tell_owner_of_setup(ctx, seller_id)
    assert ctx["email"] == []  # no address set: only a line in the log
    monkeypatch.setattr(get_settings(), "owner_email", "owner@example.com")
    await tell_owner_of_setup(ctx, seller_id)
    [(to, _, body)] = ctx["email"]
    assert to == "owner@example.com" and "+919825012345" in body


async def test_connected_seller_does_not_ask_again(connected):
    await connected.post("/onboarding/wa", json={"wa_number": "9825012399"})
    assert await setup_jobs() == []


# --- Privacy and sample data


async def test_today_shows_only_your_own(lead):
    await reply(lead)
    other = SIGNUP | {"email": "other@example.com", "phone": "9825012346"}
    assert (await lead.post("/auth/signup", json=other)).status_code == 204
    assert (await page(lead))["total"] == 0
    lead.cookies.clear()
    assert (await lead.get("/today")).status_code == 401


async def test_sample_data_shows_the_main_tasks(client):
    await seed.main()
    login = {"email": seed.EMAIL, "password": seed.PASSWORD}
    assert (await client.post("/auth/login", json=login)).status_code == 204
    result = await page(client, "?everything=true")
    assert result["problem"] is None
    assert {"reply", "check_payment", "new_lead"} <= {t["kind"] for t in result["tasks"]}
