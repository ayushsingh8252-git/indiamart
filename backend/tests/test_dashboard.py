"""The dashboard numbers, the lead list, and everything a seller can click."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app import seed
from app.main import HideWebhookSecret, app
from app.models import Event, Followup, Lead, Seller, SellerSettings, WaTemplate
from app.services import guards
from app.services.whatsapp import WhatsAppError
from tests.conftest import SIGNUP
from tests.test_followups import names, pass_time, states
from tests.test_intake import change, rows
from tests.test_whatsapp import (  # noqa: F401  fixtures
    connected,
    ctx,
    receive_lead,
    reply,
    run_jobs,
    wa,
)


async def add_leads(*leads: dict) -> list[str]:
    async with app.state.sessionmaker() as db:
        seller_id = await db.scalar(select(Seller.id))
        added = [Lead(**{"seller_id": seller_id, "im_lead_id": str(uuid4())} | x) for x in leads]
        db.add_all(added)
        await db.commit()
        return [str(lead.id) for lead in added]


async def only_lead() -> Lead:
    [lead] = await rows(Lead)
    return lead


async def act(client, action, body=None, status=204):
    lead = await only_lead()
    r = await client.post(f"/leads/{lead.id}/{action}", json=body)
    assert r.status_code == status, r.text
    return r


async def send(client):
    return (await act(client, "send", status=200)).json()["outcome"]


async def event_types():
    return [e.type for e in await rows(Event)]


# --- Numbers


async def test_numbers(seller):
    first = guards.this_month()
    start = datetime(first.year, first.month, 1, tzinfo=guards.IST)
    old = start - timedelta(seconds=1)
    five = timedelta(minutes=5)
    await add_leads(
        {"created_at": start},
        {"created_at": start, "first_contacted_at": start + five},
        {"created_at": start, "first_contacted_at": start + five + timedelta(seconds=1)},
        {"created_at": start, "status": "spam"},
        {"created_at": old, "first_contacted_at": old, "first_reply_at": start},
        {"created_at": old},
    )
    assert (await seller.get("/dashboard")).json() == {
        "total": 6,
        "received": 4,
        "touched_quickly": 1,
        "replies": 1,
        "untouched": 2,
        "calls": {"placed": 0, "qualified": 0},
        "quotes": {"sent": 0, "chased": 0, "replied": 0, "won": 0},
        "money": {
            "invoices": 0,
            "paid": 0,
            "unpaid": 0,
            "late": 0,
            "recovered": 0,
            "overdue": 0,
            "overdue_paid": 0,
        },
    }


async def test_new_account_has_only_zeros(seller):
    numbers = (await seller.get("/dashboard")).json()
    parts = [*(numbers.pop(name) for name in ("quotes", "money", "calls")), numbers]
    assert {n for part in parts for n in part.values()} == {0}
    assert (await seller.get("/leads")).json() == {"leads": [], "total": 0, "pages": 1}


# --- List


async def test_best_leads_first_and_unscored_last(seller):
    await add_leads({"score": 40}, {"score": None}, {"score": 90}, {"score": 60})
    leads = (await seller.get("/leads")).json()["leads"]
    assert [x["score"] for x in leads] == [90, 60, 40, None]


async def test_newest_first(seller):
    now = datetime.now(UTC)
    await add_leads(
        *({"score": n, "created_at": now - timedelta(days=d)} for n, d in [(90, 3), (10, 1)])
    )
    leads = (await seller.get("/leads?sort=newest")).json()["leads"]
    assert [x["score"] for x in leads] == [10, 90]


async def test_untouched_filter_matches_the_number(seller):
    now = datetime.now(UTC)
    [plain, *_] = await add_leads(
        {},
        {"first_contacted_at": now},
        {"first_reply_at": now},
        {"status": "won"},
        {"status": "lost"},
        {"status": "spam"},
    )
    result = (await seller.get("/leads?untouched=true")).json()
    assert [x["id"] for x in result["leads"]] == [plain]
    assert result["total"] == (await seller.get("/dashboard")).json()["untouched"] == 1


async def test_pages_show_every_lead_once(seller):
    await add_leads(*[{"score": 50}] * 120)
    pages = [(await seller.get(f"/leads?page={n}")).json() for n in range(1, 7)]
    assert [len(p["leads"]) for p in pages] == [25, 25, 25, 25, 20, 0]
    assert len({x["id"] for p in pages for x in p["leads"]}) == 120
    assert pages[0]["pages"] == 5


async def test_closed_leads_come_last(seller):
    await add_leads(
        {"score": 90, "status": "won"}, {"score": 40}, {"score": 80, "status": "lost"}, {}
    )
    leads = (await seller.get("/leads")).json()["leads"]
    assert [x["score"] for x in leads] == [40, None, 90, 80]


@pytest.mark.parametrize(
    "text, found",
    [
        ("zoya", ["Zoya Ansari"]),
        ("  ANSARI ", ["Zoya Ansari"]),
        ("surat", ["Zoya Ansari"]),
        ("soda", ["100% Traders"]),
        ("+91 98250 12345", ["Zoya Ansari"]),
        ("098250-12345", ["Zoya Ansari"]),
        ("2345", ["Zoya Ansari"]),
        ("12", []),  # too short to mean a number
        ("100%", ["100% Traders"]),
        ("%", ["100% Traders"]),  # not "anything"
        ("_", []),
        ("nobody", []),
        ("   ", ["100% Traders", "Zoya Ansari"]),
    ],
)
async def test_finding_a_buyer(seller, text, found):
    await add_leads(
        {"buyer_name": "Zoya Ansari", "buyer_phone": "+919825012345", "buyer_city": "Surat"},
        {"buyer_name": "100% Traders", "buyer_phone": "+917000099999", "product_asked": "Soda"},
    )
    result = (await seller.get("/leads", params={"q": text})).json()
    assert sorted(x["buyer_name"] for x in result["leads"]) == found
    assert result["total"] == len(found)


async def test_searching_finds_only_your_own_buyers(seller, client):
    await add_leads({"buyer_name": "Zoya Ansari"})
    other = SIGNUP | {"email": "other@example.com"}
    assert (await client.post("/auth/signup", json=other)).status_code == 204
    assert (await client.get("/leads?q=zoya")).json()["total"] == 0


def test_a_search_stays_out_of_the_log():
    path = "/leads?page=1&q=%2B919825012345&sort=score"
    record = logging.LogRecord("x", 20, "", 0, "%s", (path,), None)
    HideWebhookSecret().filter(record)
    assert record.getMessage() == "/leads?page=1&q=***&sort=score"


async def test_long_texts_are_cut_in_the_list_only(seller):
    [id] = await add_leads({"requirement_text": "x" * 5000})
    assert len((await seller.get("/leads")).json()["leads"][0]["requirement_text"]) == 200
    assert len((await seller.get(f"/leads/{id}")).json()["requirement_text"]) == 5000


@pytest.mark.parametrize("query", ["page=0", "page=99999", "sort=name", "q=" + "x" * 101])
async def test_bad_queries(seller, query):
    assert (await seller.get(f"/leads?{query}")).status_code == 422


# --- Privacy


ACTIONS = [
    ("contacted", {"via": "call"}),
    ("not-done", None),
    ("pause", {"paused": True}),
    ("won", None),
    ("lost", {"reason": "price"}),
    ("reopen", None),
    ("send", None),
]


async def test_other_sellers_leads_do_not_exist(connected, wa, ctx):
    await receive_lead(connected, ctx)
    before = await only_lead()
    other = SIGNUP | {"email": "other@example.com", "phone": "9825012346"}
    assert (await connected.post("/auth/signup", json=other)).status_code == 204
    assert (await connected.get("/leads")).json()["total"] == 0
    assert (await connected.get("/dashboard")).json()["total"] == 0
    assert (await connected.get(f"/leads/{before.id}")).status_code == 404
    for action, body in ACTIONS:
        await act(connected, action, body, 404)
    after = await only_lead()
    assert (after.status, after.automation_paused) == (before.status, before.automation_paused)
    assert len(wa.sent) == 1


async def test_login_is_needed(client):
    for path in ("/dashboard", "/leads", f"/leads/{uuid4()}"):
        assert (await client.get(path)).status_code == 401
    for action, body in ACTIONS:
        assert (await client.post(f"/leads/{uuid4()}/{action}", json=body)).status_code == 401


# --- One lead


async def test_lead_page_has_the_whole_story(connected, ctx):
    await receive_lead(connected, ctx)
    await reply(connected, "Yes, please call")
    lead = (await connected.get(f"/leads/{(await only_lead()).id}")).json()
    assert [(m["direction"], m["channel"]) for m in lead["messages"]] == [
        ("out", "whatsapp"),
        ("in", "whatsapp"),
    ]
    assert lead["messages"][1]["body"] == "Yes, please call"
    assert [f["kind"] for f in lead["followups"]] == [
        "first_reply", "chase_d1", "chase_d3", "chase_d7",
    ]  # fmt: skip
    assert {f["cancelled_reason"] for f in lead["followups"][1:]} == {"buyer_replied"}
    assert lead["can_send"] is False


async def test_calling_makes_a_lead_touched_once(seller):
    await add_leads({"status": "scored"})
    await act(seller, "contacted", {"via": "call"})
    lead = await only_lead()
    assert lead.status == "first_sent"
    await act(seller, "contacted", {"via": "whatsapp"})
    assert (await only_lead()).first_contacted_at == lead.first_contacted_at
    assert (await seller.get("/dashboard")).json()["untouched"] == 0


async def test_paused_lead_gets_nothing(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await act(connected, "pause", {"paused": True})
    assert await send(connected) == "lead_paused"
    await pass_time(ctx, days=8)
    assert len(wa.sent) == 1


async def test_resume(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await act(connected, "pause", {"paused": True})
    await act(connected, "pause", {"paused": False})
    await pass_time(ctx, hours=25)
    assert len(wa.sent) == 2


@pytest.mark.parametrize("action,body", [("won", None), ("lost", {"reason": "price"})])
async def test_closing_cancels_reminders(connected, wa, ctx, action, body):
    await receive_lead(connected, ctx)
    await act(connected, action, body)
    assert (await only_lead()).status == action
    await pass_time(ctx, days=8)
    assert len(wa.sent) == 1
    assert "scheduled" not in (await states()).values()
    await act(connected, "send", status=409)
    await act(connected, "reopen")
    assert (await only_lead()).status == "first_sent"


async def test_reason_for_a_lost_lead_is_kept(seller):
    await add_leads({})
    await act(seller, "lost", {"reason": "bought_elsewhere"})
    [event] = [e for e in await rows(Event) if e.type == "lead_lost"]
    assert event.payload == {"reason": "bought_elsewhere"}
    await act(seller, "lost", {"reason": "bored"}, 422)


async def test_lost_lead_comes_back_when_the_buyer_writes(connected, ctx):
    await receive_lead(connected, ctx)
    await act(connected, "lost", {"reason": "no_answer"})
    await reply(connected)
    assert (await only_lead()).status == "replied"


async def test_stop_keeps_a_lead_closed(connected, ctx):
    await receive_lead(connected, ctx)
    await act(connected, "lost", {"reason": "no_answer"})
    await reply(connected, "STOP")
    assert (await only_lead()).status == "lost"


async def test_wrong_spam_can_be_undone(connected, wa, ctx):
    await add_leads({"status": "spam", "tier": "spam", "score": 10, "buyer_phone": "+919999999999"})
    await act(connected, "send", status=409)
    await act(connected, "reopen")
    lead = await only_lead()
    assert (lead.status, lead.tier) == ("scored", "warm")
    assert await send(connected) == "sent"


# --- Send now


async def test_send_now_sends_the_next_reminder_early(connected, wa, ctx):
    await receive_lead(connected, ctx)
    assert await send(connected) == "too_soon"
    assert (await states())["chase_d1"] == "scheduled"
    await pass_time(ctx, hours=2)
    assert await send(connected) == "sent"
    assert names(wa.sent) == ["first_reply", "followup_1"]
    assert (await states())["chase_d1"] == "sent"
    assert "seller_sent_now" in await event_types()


async def test_double_tap_sends_once(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await pass_time(ctx, hours=2)
    outcomes = await asyncio.gather(send(connected), send(connected))
    assert outcomes.count("sent") == 1
    assert len(wa.sent) == 2


async def test_double_tap_on_an_untouched_lead_sends_once(connected, wa, ctx):
    await add_leads({"buyer_phone": "+919999999999", "status": "scored"})
    id = (await only_lead()).id
    results = await asyncio.gather(*[connected.post(f"/leads/{id}/send") for _ in range(3)])
    assert [r.json().get("outcome") for r in results].count("sent") == 1
    assert names(wa.sent) == ["first_reply"]
    assert (await states())["chase_d1"] == "scheduled"


async def test_reply_blocks_send_now(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await reply(connected)
    await act(connected, "send", status=409)
    assert len(wa.sent) == 1


async def test_nothing_left_to_send(connected, wa, ctx):
    await receive_lead(connected, ctx)
    for _ in range(3):
        await pass_time(ctx, hours=2)
        assert await send(connected) == "sent"
    await pass_time(ctx, hours=2)
    await act(connected, "send", status=409)
    lead = (await connected.get(f"/leads/{(await only_lead()).id}")).json()
    assert lead["can_send"] is False


async def test_catalogue_views_get_no_message(connected, wa, ctx):
    await receive_lead(connected, ctx, QUERY_TYPE="BIZ")
    await act(connected, "send", status=409)
    assert wa.sent == []


async def test_refused_click_changes_nothing(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await pass_time(ctx, hours=2)
    before = [(f.kind, f.due_at, f.status) for f in await rows(Followup)]
    await change(WaTemplate, status="PENDING")
    assert await send(connected) == "template_not_approved"
    await change(WaTemplate, status="APPROVED")
    await change(SellerSettings, paused=True)
    assert await send(connected) == "seller_paused"
    assert sorted((f.kind, f.due_at, f.status) for f in await rows(Followup)) == sorted(before)


async def test_whatsapp_refuses(connected, wa, ctx):
    await receive_lead(connected, ctx)
    await pass_time(ctx, hours=2)
    wa.error = WhatsAppError(131026)
    assert await send(connected) == "failed"


# --- Quiet hours


@pytest.mark.parametrize("hour,sent", [(2, 1), (8, 1), (9, 2), (19, 2), (20, 1), (23, 1)])
async def test_reminders_only_between_9_and_20(connected, wa, ctx, noon, hour, sent):
    await receive_lead(connected, ctx)
    noon["hour"] = hour
    await pass_time(ctx, hours=25)
    assert len(wa.sent) == sent


async def test_reminder_from_the_night_goes_out_at_9(connected, wa, ctx, noon):
    await receive_lead(connected, ctx)
    noon["hour"] = 2
    await pass_time(ctx, hours=25)
    [chase] = [f for f in await rows(Followup) if f.kind == "chase_d1"]
    wait = chase.due_at - datetime.now(UTC)
    assert timedelta(hours=6, minutes=58) < wait <= timedelta(hours=7)
    noon["hour"] = 9
    await pass_time(ctx, hours=7)
    assert len(wa.sent) == 2


async def test_first_reply_goes_out_at_night(connected, wa, ctx, noon):
    noon["hour"] = 2
    await receive_lead(connected, ctx)
    assert names(wa.sent) == ["first_reply"]


async def test_seller_can_send_at_night(connected, wa, ctx, noon):
    await receive_lead(connected, ctx)
    await pass_time(ctx, hours=2)
    noon["hour"] = 23
    assert await send(connected) == "sent"


# --- Sample data


async def test_seed_can_run_twice(client, capsys):
    await seed.main()
    await seed.main()
    login = {"email": seed.EMAIL, "password": seed.PASSWORD}
    assert (await client.post("/auth/login", json=login)).status_code == 204
    numbers = (await client.get("/dashboard")).json()
    assert (numbers["total"], numbers["untouched"]) == (40, 17)
    assert numbers["received"] == 40
    if guards.this_month().replace(day=10) > datetime.now(guards.IST).date():
        del numbers["quotes"]["chased"]  # early in a month, no quote is old enough for a reminder
    assert all(numbers["quotes"].values()) and all(numbers["money"].values())
    leads = (await client.get("/leads")).json()["leads"]
    assert {"hot", "warm"} <= {x["tier"] for x in leads}
    assert all(x["buyer_phone"].startswith("+9155501") for x in leads)
