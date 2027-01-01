import asyncio
import json
import logging
import time
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from app.db import make_engine, make_sessionmaker
from app.main import HideWebhookSecret, app
from app.models import Event, Lead, Message, WebhookInbox
from app.services.guards import IST
from app.services.llm import Llm
from app.worker import (
    delete_old_raw_leads,
    process_lead,
    process_missed_leads,
    warn_silent_feeds,
)
from tests.conftest import SIGNUP

LEAD = {
    "UNIQUE_QUERY_ID": "621654886",
    "QUERY_TYPE": "W",
    "QUERY_TIME": (datetime.now(IST) - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S"),
    "SENDER_NAME": "Prabhat",
    "SENDER_MOBILE": "+91-9999999999",
    "SENDER_EMAIL": "prabhat@example.com",
    "SUBJECT": "Requirement for Caustic Soda",
    "SENDER_CITY": "Noida",
    "SENDER_STATE": "Uttar Pradesh",
    "SENDER_COUNTRY_ISO": "IN",
    "QUERY_PRODUCT_NAME": "Caustic Soda Flakes",
    "QUERY_MESSAGE": "Need 500 kg caustic soda.\nDelivery in Noida. तुरंत चाहिए",
}


def push(**changes) -> dict:
    return {"CODE": 200, "STATUS": "SUCCESS", "RESPONSE": LEAD | changes}


class Outbox(list):
    async def send(self, to, subject, body):
        self.append(to)


@pytest.fixture
def ctx(client):
    return {
        "sessionmaker": app.state.sessionmaker,
        "email": Outbox(),
        "whatsapp": app.state.whatsapp,
        "llm": Llm([], Decimal(95)),
        "redis": app.state.redis,
    }


async def address(client) -> str:
    return "/webhooks/indiamart/" + (await client.get("/me")).json()["indiamart_url"].split("/")[-1]


@pytest.fixture
async def url(seller):
    return await address(seller)


async def rows(model):
    """Oldest first. Without an order the database may return updated rows in any order."""
    times = ("received_at", "sent_at" if model is Message else "created_at")
    oldest = [getattr(model, name) for name in times if hasattr(model, name)]
    async with app.state.sessionmaker() as db:
        return (
            await db.scalars(select(model).order_by(*([model.id] if model is Event else oldest)))
        ).all()


async def run_jobs(ctx):
    """Do what the worker would do with everything in the queue."""
    for job in await app.state.redis.queued_jobs():
        assert job.function == "process_lead"
        await process_lead(ctx, *job.args)


async def change(model, **values):
    async with app.state.sessionmaker() as db:
        await db.execute(update(model).values(**values))
        await db.commit()


async def test_push_becomes_a_lead(seller, url, ctx):
    assert (await seller.post(url, json=push())).status_code == 200
    await run_jobs(ctx)

    [lead] = await rows(Lead)
    assert lead.im_lead_id == "621654886"
    assert lead.buyer_name == "Prabhat"
    assert lead.buyer_phone == "+919999999999"
    assert lead.buyer_email == "prabhat@example.com"
    assert lead.buyer_city == "Noida"
    assert lead.product_asked == "Caustic Soda Flakes"
    assert lead.requirement_text == LEAD["QUERY_MESSAGE"]
    assert lead.quantity_text == "500 kg"
    assert (lead.query_type, lead.buyer_state) == ("W", "Uttar Pradesh")
    assert (lead.status, lead.tier) == ("scored", "hot")

    [event] = [e for e in await rows(Event) if e.type == "lead_received"]
    assert (event.type, event.lead_id) == ("lead_received", lead.id)
    logged = json.dumps(event.payload)
    for private in ("Prabhat", "9999999999", "prabhat@example.com", "caustic"):
        assert private not in logged
    assert (await seller.get("/dashboard")).json()["received"] == 1


async def test_same_lead_is_stored_once(seller, url, ctx):
    replies = await asyncio.gather(*(seller.post(url, json=push()) for _ in range(5)))
    assert {r.status_code for r in replies} == {200}
    jobs = await app.state.redis.queued_jobs()
    assert len(jobs) == 5
    await asyncio.gather(*(process_lead(ctx, *j.args) for j in jobs + jobs))
    assert len(await rows(Lead)) == 1
    assert [e.type for e in await rows(Event)].count("lead_received") == 1
    assert all(i.processed_at and not i.error for i in await rows(WebhookInbox))


async def test_two_sellers_can_get_the_same_lead(seller, url, ctx):
    await seller.post("/auth/signup", json=SIGNUP | {"email": "b@example.com"})
    await seller.post(url, json=push())
    await seller.post(await address(seller), json=push())
    await run_jobs(ctx)
    leads = await rows(Lead)
    assert len({lead.seller_id for lead in leads}) == len(leads) == 2


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"", "not_json"),
        (b"not json", "not_json"),
        (b"\xff\xfe\x00", "not_json"),
        (b"[" * 100_000, "not_json"),
        (b"[]", "no_lead"),
        (b"null", "no_lead"),
        (b'{"CODE": 200, "RESPONSE": []}', "no_lead"),
        (b'{"RESPONSE": {"SENDER_NAME": "X"}}', "no_lead_id"),
        (b'{"RESPONSE": {"UNIQUE_QUERY_ID": {"a": 1}}}', "no_lead_id"),
    ],
)
async def test_bad_payload_gets_200_and_is_logged(seller, url, ctx, body, reason):
    assert (await seller.post(url, content=body)).status_code == 200
    await run_jobs(ctx)
    assert await rows(Lead) == []
    [event] = await rows(Event)
    assert (event.type, event.payload["reason"]) == ("webhook_error", reason)
    [inbox] = await rows(WebhookInbox)
    assert inbox.processed_at and inbox.error == reason


async def test_huge_body_gets_200_and_is_not_stored(seller, url):
    assert (await seller.post(url, content=b"x" * 300_000)).status_code == 200
    assert await rows(WebhookInbox) == []
    [event] = await rows(Event)
    assert event.payload == {"reason": "too_big"}


async def test_odd_but_usable_values(seller, url, ctx):
    lead = push(
        UNIQUE_QUERY_ID=12345,
        SENDER_MOBILE="",
        SENDER_MOBILE_ALT="+1-415-555-0100",
        SENDER_NAME="A\x00B \ud800",
        QUERY_MESSAGE=None,
        SENDER_CITY="  ",
    )
    # Raw line break inside a string: invalid JSON that senders produce anyway
    body = json.dumps(lead).replace("Caustic Soda Flakes", "Caustic\nSoda")
    assert (await seller.post(url, content=body.encode())).status_code == 200
    await run_jobs(ctx)
    [saved] = await rows(Lead)
    assert saved.im_lead_id == "12345"
    assert saved.buyer_phone == "+14155550100"
    assert saved.buyer_name == "AB ?"
    assert saved.requirement_text == "Requirement for Caustic Soda"
    assert saved.product_asked == "Caustic\nSoda"
    assert saved.buyer_city is None


async def test_unknown_address(client):
    assert (await client.post("/webhooks/indiamart/wrong", json=push())).status_code == 404


async def test_queue_down_still_answers_in_time_and_sweep_recovers(seller, url, ctx, monkeypatch):
    async def hang(*args):
        await asyncio.sleep(30)

    monkeypatch.setattr(app.state.redis, "enqueue_job", hang)
    started = time.monotonic()
    assert (await seller.post(url, json=push())).status_code == 200
    assert time.monotonic() - started < 2

    await process_missed_leads(ctx)
    assert await rows(Lead) == []  # too fresh: its own job may still be running
    await change(WebhookInbox, received_at=func.now() - timedelta(minutes=1))
    await process_missed_leads(ctx)
    assert len(await rows(Lead)) == 1


async def test_database_down_asks_indiamart_to_retry(seller, url):
    original = app.state.sessionmaker
    broken = make_engine("postgresql+asyncpg://x:x@127.0.0.1:1/x")
    app.state.sessionmaker = make_sessionmaker(broken)
    try:
        assert (await seller.post(url, json=push())).status_code == 503
    finally:
        app.state.sessionmaker = original
        await broken.dispose()


async def test_connection_status(seller, url):
    async def connected():
        return (await seller.get("/onboarding/im/status")).json()["connected"]

    assert await connected() is False
    await seller.post(url, content=b"IndiaMART test")
    assert await connected() is True
    await change(WebhookInbox, received_at=func.now() - timedelta(minutes=9))
    assert await connected() is True  # time to find the way back from IndiaMART
    await change(WebhookInbox, received_at=func.now() - timedelta(minutes=11))
    assert await connected() is False
    seller.cookies.clear()
    assert (await seller.get("/onboarding/im/status")).status_code == 401


@pytest.mark.parametrize(
    ("ages_in_hours", "warned"), [([], False), ([1], False), ([30], True), ([30, 1], False),
                                  ([24 * 9], False)]
)  # fmt: skip
async def test_silent_feed_warning(seller, url, ctx, ages_in_hours, warned):
    for i, _ in enumerate(ages_in_hours):
        await seller.post(url, json=push(UNIQUE_QUERY_ID=str(i)))
    await run_jobs(ctx)
    async with app.state.sessionmaker() as db:
        for i, hours in enumerate(ages_in_hours):
            await db.execute(
                update(Lead)
                .where(Lead.im_lead_id == str(i))
                .values(created_at=func.now() - timedelta(hours=hours))
            )
        await db.commit()
    await warn_silent_feeds(ctx)
    assert ctx["email"] == (["asha@example.com"] if warned else [])


async def test_only_old_finished_raw_leads_are_deleted(seller, url, ctx):
    await seller.post(url, json=push())
    await change(WebhookInbox, received_at=func.now() - timedelta(days=40))
    await delete_old_raw_leads(ctx)
    assert len(await rows(WebhookInbox)) == 1  # never processed, so never lost
    await run_jobs(ctx)
    await change(WebhookInbox, processed_at=func.now() - timedelta(days=31))
    await delete_old_raw_leads(ctx)
    assert await rows(WebhookInbox) == []
    assert len(await rows(Lead)) == 1


def test_secret_address_is_not_logged():
    args = ("1.2.3.4:5", "POST", "/webhooks/indiamart/s3cret?x=1", "1.1", 200)
    record = logging.LogRecord("a", 20, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)
    assert HideWebhookSecret().filter(record)
    assert "s3cret" not in record.getMessage()
    assert "/webhooks/indiamart/***?x=1" in record.getMessage()
